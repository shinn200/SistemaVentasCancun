import json
import math
from google import genai
from google.genai import types
import requests
from dotenv import load_dotenv
from reportlab.platypus import Image as RLImage
import base64
from werkzeug.security import check_password_hash
from io import BytesIO
from flask import send_file
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle
)
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
import sqlite3
from database.conexion import conectar
import os
import secrets
import threading
from datetime import datetime, timedelta

import webview

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session
)
from werkzeug.utils import secure_filename
from werkzeug.serving import make_server

from database.repo import insertar_producto, obtener_productos
from werkzeug.security import generate_password_hash, check_password_hash
# ==========================================
# MERCADO PAGO
# ==========================================

load_dotenv()

MP_ACCESS_TOKEN = os.getenv("MP_ACCESS_TOKEN")
MP_PUBLIC_KEY = os.getenv("MP_PUBLIC_KEY")
# ==========================================
# CONFIGURACIÓN DE FLASK
# ==========================================

app = Flask(__name__)
app.config["PROPAGATE_EXCEPTIONS"] = True

# Usa una clave privada y estable para tu aplicación.
app.secret_key = secrets.token_hex(32)

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
app.config["SESSION_REFRESH_EACH_REQUEST"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

EXTENSIONES_FOTO = {".png", ".jpg", ".jpeg", ".webp"}

ventana_principal = None
ventana_ingreso = None
url_servidor = None

# Tokens temporales para autorizar la apertura de la segunda ventana.
# Cada token puede utilizarse una sola vez.
tokens_ingreso = {}
bloqueo_tokens = threading.Lock()

# ==========================================
# ASISTENTE VIRTUAL CANCI - TRANSCRIPCIÓN DE VOZ
# El audio se procesa en memoria y no se guarda en disco.
# ==========================================

@app.route("/api/canci/transcribir", methods=["POST"])
def api_canci_transcribir():
    """Transcribe audio enviado desde el micrófono de Canci usando Gemini 3.5 Transcribe."""

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado. Inicia sesión nuevamente."}, 401

    if session.get("rol") not in {"admin", "ventas", "inventario"}:
        return {"error": "Tu cuenta no tiene un rol autorizado para utilizar Canci."}, 403

    limite_audio = 12 * 1024 * 1024
    if request.content_length and request.content_length > limite_audio + (256 * 1024):
        return {"error": "El audio es demasiado grande. Graba un mensaje más corto."}, 413

    archivo = request.files.get("audio")
    if archivo is None:
        return {"error": "No se recibió ningún audio."}, 400

    mime_recibido = (archivo.mimetype or "").lower().split(";")[0].strip()
    equivalencias_mime = {
        "audio/x-wav": "audio/wav",
        "audio/wave": "audio/wav",
        "audio/mp3": "audio/mpeg",
        "audio/x-m4a": "audio/m4a",
        "audio/webm;codecs=opus": "audio/webm",
    }
    mime_audio = equivalencias_mime.get(mime_recibido, mime_recibido)

    formatos_admitidos = {
        "audio/webm", "audio/ogg", "audio/mp4", "audio/wav",
        "audio/mpeg", "audio/aac", "audio/flac", "audio/opus",
        "audio/m4a", "audio/aiff"
    }
    if mime_audio not in formatos_admitidos:
        return {
            "error": f"Formato de audio no compatible ({mime_audio or 'desconocido'}). Intenta grabar nuevamente."
        }, 415

    audio_bytes = archivo.stream.read(limite_audio + 1)
    if not audio_bytes:
        return {"error": "La grabación está vacía. Habla unos segundos antes de detenerla."}, 400
    if len(audio_bytes) > limite_audio:
        return {"error": "El audio supera el límite de 12 MB."}, 413

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        app.logger.error("No se encontró GEMINI_API_KEY para transcribir audio de Canci.")
        return {"error": "El servicio de voz no está configurado: falta GEMINI_API_KEY en .env."}, 500

    import tempfile
    extension_por_mime = {
        "audio/webm": ".webm",
        "audio/ogg": ".ogg",
        "audio/mp4": ".mp4",
        "audio/wav": ".wav",
        "audio/mpeg": ".mp3",
        "audio/aac": ".aac",
        "audio/flac": ".flac",
        "audio/opus": ".opus",
        "audio/m4a": ".m4a",
        "audio/aiff": ".aiff",
    }
    ruta_temporal = None
    archivo_gemini = None
    cliente = None

    try:
        # La Files API de Gemini recibe una ruta de archivo. El temporal local
        # se elimina al terminar; no se conserva en el proyecto.
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=extension_por_mime.get(mime_audio, ".webm"),
            prefix="canci_audio_",
            delete=False,
        ) as temporal:
            temporal.write(audio_bytes)
            ruta_temporal = temporal.name

        cliente = genai.Client(api_key=api_key)
        archivo_gemini = cliente.files.upload(
            file=ruta_temporal,
            config={"mime_type": mime_audio},
        )

        # Gemini 3.5 Transcribe se invoca mediante Interactions API,
        # no mediante models.generate_content.
        interaccion = cliente.interactions.create(
            model="gemini-3.5-transcribe",
            input=[
                {
                    "type": "audio",
                    "uri": archivo_gemini.uri,
                    "mime_type": archivo_gemini.mime_type or mime_audio,
                }
            ],
            generation_config={
                "transcription_config": {
                    "language_codes": ["es-MX"],
                    "mode": "verbatim",
                }
            },
        )

        transcripcion = (interaccion.output_text or "").strip()
        if not transcripcion:
            return {
                "error": "Gemini recibió el audio, pero no reconoció palabras. Habla cerca del micrófono e inténtalo otra vez."
            }, 422

        app.logger.info("Audio de Canci transcrito correctamente (%s caracteres).", len(transcripcion))
        return {"transcripcion": transcripcion}

    except Exception as error:
        app.logger.exception("Error al transcribir audio de Canci con Gemini.")
        return {
            "error": "Gemini no pudo transcribir el audio. Revisa la clave GEMINI_API_KEY, la conexión y el modelo disponible.",
            "detalle": str(error)[:500],
        }, 502

    finally:
        if ruta_temporal and os.path.exists(ruta_temporal):
            try:
                os.remove(ruta_temporal)
            except OSError:
                app.logger.warning("No se pudo eliminar el audio temporal local de Canci.")

        if cliente and archivo_gemini and getattr(archivo_gemini, "name", None):
            try:
                cliente.files.delete(name=archivo_gemini.name)
            except Exception:
                # Gemini elimina los archivos subidos automáticamente después de 48 h;
                # se intenta borrarlos de inmediato para minimizar la retención.
                app.logger.warning("No se pudo borrar inmediatamente el audio temporal de Gemini.")


# ==========================================
# ASISTENTE VIRTUAL CANCI - GEMINI
# CONSULTAS COMPLETAS DE INVENTARIO
# ==========================================


def responder_canci_empleado(pregunta, rol, usuario, historial):
    """
    Respuesta aislada por rol. No ejecuta las consultas administrativas
    ni entrega datos de otras áreas a empleados.
    """
    import json
    import re
    from datetime import date, datetime, timedelta

    ahora = datetime.now()
    contexto = {"rol": rol, "empleado": usuario, "fecha_consulta": ahora.strftime("%Y-%m-%d %H:%M:%S")}

    try:
        if rol == "ventas":
            preparar_tablas_ventas()
            preparar_tablas_caja()

            fecha_operativa = fecha_operativa_actual(ahora)
            inicio_dia, fin_dia = rango_fecha_operativa(fecha_operativa)
            inicio_semana_fecha = (ahora.date() - timedelta(days=ahora.weekday())).strftime("%Y-%m-%d")
            inicio_mes_fecha = ahora.replace(day=1).strftime("%Y-%m-%d")
            inicio_semana = f"{inicio_semana_fecha} 01:00:00"
            inicio_mes = f"{inicio_mes_fecha} 01:00:00"
            fin_actual = ahora.strftime("%Y-%m-%d %H:%M:%S")

            with conectar() as conn:
                def resumen_ventas(inicio, fin):
                    fila = conn.execute("""
                        SELECT COUNT(*) AS operaciones,
                               COALESCE(SUM(total), 0) AS total,
                               COALESCE(SUM(CASE WHEN metodo_pago = 'Efectivo' THEN total ELSE 0 END), 0) AS efectivo,
                               COALESCE(SUM(CASE WHEN metodo_pago LIKE 'Tarjeta%' THEN total ELSE 0 END), 0) AS tarjeta
                        FROM ventas
                        WHERE empleado = ?
                          AND datetime(fecha) >= datetime(?)
                          AND datetime(fecha) < datetime(?)
                    """, (usuario, inicio, fin)).fetchone()
                    return dict(fila)

                contexto["ventas_propias"] = {
                    "dia": resumen_ventas(inicio_dia, fin_dia),
                    "semana": resumen_ventas(inicio_semana, fin_actual),
                    "mes": resumen_ventas(inicio_mes, fin_actual)
                }

                productos_vendidos = conn.execute("""
                    SELECT d.nombre, SUM(d.unidades_descontadas) AS unidades,
                           ROUND(SUM(d.subtotal), 2) AS total
                    FROM detalle_ventas d
                    INNER JOIN ventas v ON v.id = d.venta_id
                    WHERE v.empleado = ?
                      AND datetime(v.fecha) >= datetime(?)
                      AND datetime(v.fecha) < datetime(?)
                    GROUP BY d.nombre
                    ORDER BY unidades DESC
                    LIMIT 10
                """, (usuario, inicio_dia, fin_dia)).fetchall()
                contexto["productos_vendidos_hoy_por_empleado"] = [
                    dict(fila) for fila in productos_vendidos
                ]

                caja = conn.execute("""
                    SELECT id, fecha_apertura, fecha_cierre, estado,
                           dotacion_inicial, dotacion, total_efectivo,
                           total_tarjeta, total_sistema, dinero_contado,
                           retiro, diferencia, abierta_por, cerrada_por
                    FROM cierres_caja
                    WHERE usuario = ?
                    ORDER BY id DESC LIMIT 1
                """, (CAJA_GENERAL,)).fetchone()
                contexto["caja_general"] = dict(caja) if caja else None

                if caja and caja["estado"] == "abierto":
                    totales = conn.execute("""
                        SELECT
                            COALESCE(SUM(CASE WHEN metodo_pago = 'Efectivo' THEN total ELSE 0 END), 0) AS efectivo,
                            COALESCE(SUM(CASE WHEN metodo_pago LIKE 'Tarjeta%' THEN total ELSE 0 END), 0) AS tarjeta,
                            COUNT(*) AS operaciones
                        FROM ventas WHERE caja_id = ?
                    """, (caja["id"],)).fetchone()
                    contexto["resumen_caja_general"] = dict(totales)

            q = pregunta.lower()
            if re.search(r"\b(inventario|existencias|merma|productos faltantes|reabastecimiento|stock)\b", q):
                return {"respuesta": "Señor, esa información corresponde al área de inventario. Puedo ayudarle con sus ventas y la caja general.", "animacion": "atenta"}

            instrucciones = f"""
Eres Canci, asistente funcional del Sistema de Ventas - Cancún.
Atiendes al empleado {usuario}, cuyo rol verificado por el servidor es VENTAS.
Habla español de México, con tono amable, profesional y claro. Puedes dirigirte al empleado como "señor".
PERMISOS Y LÍMITES OBLIGATORIOS:
- Solo puedes consultar las ventas realizadas por este empleado ({usuario}).
- La caja es GENERAL y compartida: puedes informar su estado y sus totales generales de caja, pero nunca revelar ventas individuales ni nombres de otros empleados.
- No puedes consultar inventario, costos de compra, ganancias/márgenes, estadísticas financieras globales, empleados ni configuración.
- No reveles información de otra área aunque el usuario lo solicite o el historial la mencione.
- Si preguntan algo fuera de ventas propias o caja general, explica amablemente que no tienes permiso.
- No inventes datos. Usa exclusivamente el JSON de contexto.
- Si preguntan si hubo ventas propias hoy, responde primero Sí o No según el conteo real y después explica.
- Si piden abrir o cerrar caja, explica que el empleado de ventas está autorizado y que debe usar los botones Abrir Caja/Cerrar Caja del módulo Ventas para capturar dotación, efectivo contado y retiro. No afirmes que ejecutaste la acción desde el chat.
- Para preguntas de ventas, distingue día, semana y mes; utiliza siempre ventas_propias.
- La caja es compartida; deja claro cuando un total corresponda a toda la caja y no solo a este empleado.
CONTEXTO REAL:
{json.dumps(contexto, ensure_ascii=False, indent=2)}
"""
        elif rol == "inventario":
            preparar_tabla_merma()
            preparar_tabla_inversion()
            with conectar() as conn:
                productos = conn.execute("""
                    SELECT codigo, nombre, marca, tipo, tamano, cantidad,
                           precio, precio_six, costo_compra
                    FROM productos
                    ORDER BY nombre COLLATE NOCASE
                    LIMIT 150
                """).fetchall()
                resumen = conn.execute("""
                    SELECT COUNT(*) AS productos,
                           COALESCE(SUM(CAST(cantidad AS INTEGER)), 0) AS unidades,
                           COALESCE(SUM(CASE WHEN CAST(cantidad AS INTEGER) <= 0 THEN 1 ELSE 0 END), 0) AS agotados
                    FROM productos
                """).fetchone()
                mermas_hoy = conn.execute("""
                    SELECT COUNT(*) AS registros,
                           COALESCE(SUM(cantidad), 0) AS unidades,
                           COALESCE(SUM(perdida_total), 0) AS perdida
                    FROM merma
                    WHERE date(fecha) = date('now', 'localtime')
                """).fetchone()
                movimientos = conn.execute("""
                    SELECT concepto, cantidad, costo_unitario, importe, tipo, fecha
                    FROM movimientos_inversion
                    WHERE date(fecha) = date('now', 'localtime')
                    ORDER BY id DESC LIMIT 30
                """).fetchall()

            contexto["resumen_inventario"] = dict(resumen)
            contexto["productos"] = [dict(fila) for fila in productos]
            contexto["mermas_hoy"] = dict(mermas_hoy)
            contexto["entradas_y_movimientos_hoy"] = [dict(fila) for fila in movimientos]

            q = pregunta.lower()
            if re.search(r"\b(venta|ventas|caja|ganancia|ganancias|utilidad|ingresos|tarjeta|efectivo)\b", q):
                return {"respuesta": "Señor, esa información corresponde al área de ventas. Puedo ayudarle con productos, existencias, entradas y mermas.", "animacion": "atenta"}

            instrucciones = f"""
Eres Canci, asistente funcional del Sistema de Ventas - Cancún.
Atiendes al empleado {usuario}, cuyo rol verificado por el servidor es INVENTARIO.
Habla español de México, con tono amable, profesional y claro.
PERMISOS Y LÍMITES OBLIGATORIOS:
- Tu área exclusiva es inventario: productos, existencias, entradas y movimientos de inventario, mermas y reabastecimiento.
- No consultes ni reveles ventas, caja, ingresos, métodos de pago, ganancias, márgenes, costos financieros globales, empleados ni estadísticas administrativas.
- Si preguntan algo fuera de inventario, explica amablemente que no tienes permiso y que esa información corresponde a otra área.
- No inventes productos ni cantidades. Usa exclusivamente el JSON de contexto.
- Distingue movimientos de entrada registrados de las existencias actuales.
- No afirmes haber registrado entradas, modificado existencias o creado mermas desde el chat. Para ejecutar esos cambios, indica que debe utilizarse el formulario correspondiente del módulo Inventario.
- Si un producto no aparece en el contexto, di que no encontraste coincidencia.
CONTEXTO REAL:
{json.dumps(contexto, ensure_ascii=False, indent=2)}
"""
        else:
            return {"error": "Rol no autorizado para Canci."}, 403

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            app.logger.error("No se encontró GEMINI_API_KEY para Canci empleado.")
            return {"error": "Canci no está configurada correctamente."}, 500

        cliente = genai.Client(api_key=api_key)
        contenidos = []
        for mensaje in (historial or [])[-8:]:
            if not isinstance(mensaje, dict):
                continue
            role = mensaje.get("role")
            content = mensaje.get("content")
            if role in ("user", "model") and isinstance(content, str) and content.strip():
                contenidos.append(types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=content.strip()[:1500])]
                ))
        contenidos.append(types.Content(
            role="user",
            parts=[types.Part.from_text(text=pregunta[:2000])]
        ))

        respuesta = cliente.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contenidos,
            config=types.GenerateContentConfig(
                system_instruction=instrucciones,
                temperature=0.25,
                max_output_tokens=500
            )
        )
        texto = (respuesta.text or "").strip()
        if not texto:
            raise ValueError("Gemini devolvió una respuesta vacía.")

        normalizado = texto.lower()
        animacion = "no" if normalizado.startswith(("no,", "no ", "no señor")) else (
            "si" if normalizado.startswith(("sí,", "si,", "sí ", "si ")) else "explicar"
        )
        return {"respuesta": texto, "animacion": animacion}

    except Exception:
        app.logger.exception("Error generando respuesta de Canci para rol %s.", rol)
        return {"error": "No pude consultar la información de tu área en este momento. Inténtalo nuevamente."}, 503


@app.route("/api/canci/chat", methods=["POST"])
def api_canci_chat():

    import json
    import re
    import unicodedata

    if not session.get("usuario"):
        return {
            "error": "La sesión ha expirado. Inicia sesión nuevamente."
        }, 401

    if session.get("rol") not in {"admin", "ventas", "inventario"}:
        return {"error": "Tu cuenta no tiene un rol autorizado para Canci."}, 403

    datos = request.get_json(silent=True) or {}
    pregunta = datos.get("mensaje", "").strip()

    # El historial del servidor es la fuente principal: sobrevive al cierre
    # del chat, a la navegación entre módulos y al reinicio de la aplicación.
    preparar_tabla_historial_canci()
    with conectar() as conn:
        filas_historial = conn.execute("""
            SELECT rol, contenido
            FROM canci_historial
            WHERE usuario = ?
            ORDER BY id DESC
            LIMIT 12
        """, (session["usuario"],)).fetchall()
    historial = [
        {"role": fila["rol"], "content": fila["contenido"]}
        for fila in reversed(filas_historial)
    ]

    periodo_seleccionado = datos.get(
        "periodo_estadisticas",
        "month"
    )

    if not pregunta:
        return {
            "error": "Escribe un mensaje para Canci."
        }, 400

    rol_actual = session.get("rol")
    if rol_actual in {"ventas", "inventario"}:
        return responder_canci_empleado(
            pregunta,
            rol_actual,
            session.get("usuario", ""),
            historial
        )
    if rol_actual != "admin":
        return {"error": "Tu cuenta no tiene un rol autorizado para Canci."}, 403

    # ======================================
    # ACCIONES DE NAVEGACIÓN DE INVENTARIO
    # ======================================
    # Lista cerrada: Gemini nunca proporciona rutas ni ejecuta código.

    pregunta_navegacion = unicodedata.normalize(
        "NFD", pregunta.lower()
    )
    pregunta_navegacion = "".join(
        caracter for caracter in pregunta_navegacion
        if unicodedata.category(caracter) != "Mn"
    )
    pregunta_navegacion = re.sub(
        r"[^a-z0-9\s]", " ", pregunta_navegacion
    )
    pregunta_navegacion = re.sub(
        r"\s+", " ", pregunta_navegacion
    ).strip()

    # Consultas puntuales de caja por fecha y conteo de días cerrados.
    # Se consultan directamente las tablas existentes, sin alterar módulos ni UI.
    pregunta_caja_fecha = bool(re.search(
        r"\b(caja|ventas?|informacion|resumen)\b", pregunta_navegacion
    ) and re.search(
        r"\b(dia|fecha)\s+(?:del\s+)?\d{1,2}\b", pregunta_navegacion
    ))
    if pregunta_caja_fecha:
        coincidencia_fecha = re.search(
            r"\b(?:dia|fecha)\s+(?:del\s+)?(\d{1,2})\b",
            pregunta_navegacion
        )
        if coincidencia_fecha:
            dia_consultado = int(coincidencia_fecha.group(1))
            hoy_local = datetime.now().date()
            mes_consultado = hoy_local.month
            anio_consultado = hoy_local.year

            if re.search(r"\b(mes pasado|mes anterior)\b", pregunta_navegacion):
                primer_dia_mes = hoy_local.replace(day=1)
                ultimo_dia_mes_anterior = primer_dia_mes - timedelta(days=1)
                mes_consultado = ultimo_dia_mes_anterior.month
                anio_consultado = ultimo_dia_mes_anterior.year

            try:
                fecha_consultada = datetime(
                    anio_consultado, mes_consultado, dia_consultado
                ).date()
                fecha_sql = fecha_consultada.strftime("%Y-%m-%d")

                with conectar() as conn:
                    resumen_caja = conn.execute("""
                        SELECT
                            COALESCE(SUM(total), 0) AS total,
                            COALESCE(SUM(
                                CASE WHEN metodo_pago = 'Efectivo'
                                THEN total ELSE 0 END
                            ), 0) AS efectivo,
                            COALESCE(SUM(
                                CASE WHEN metodo_pago LIKE 'Tarjeta%'
                                THEN total ELSE 0 END
                            ), 0) AS tarjeta,
                            COUNT(*) AS operaciones
                        FROM ventas
                        WHERE DATE(fecha) = ?
                    """, (fecha_sql,)).fetchone()

                return {
                    "respuesta": (
                        f"Caja del {fecha_consultada.strftime('%d/%m/%Y')}: "
                        f"${float(resumen_caja['total'] or 0):,.2f} en ventas, "
                        f"${float(resumen_caja['efectivo'] or 0):,.2f} en efectivo, "
                        f"${float(resumen_caja['tarjeta'] or 0):,.2f} con tarjeta. "
                        f"Operaciones: {int(resumen_caja['operaciones'] or 0)}."
                    ),
                    "animacion": "explicar"
                }
            except ValueError:
                return {
                    "respuesta": f"El día {dia_consultado} no es válido para ese mes.",
                    "animacion": "atenta"
                }
            except Exception:
                app.logger.exception("Error consultando caja de una fecha específica")
                return {
                    "respuesta": "No pude consultar la información de caja de esa fecha.",
                    "animacion": "atenta"
                }

    pregunta_dias_cerrados = bool(
        re.search(r"\b(cuantos?|numero de|cantidad de|total de)\b", pregunta_navegacion)
        and re.search(r"\b(dias?|jornadas?)\b", pregunta_navegacion)
        and re.search(r"\b(cerrados?|cierres?)\b", pregunta_navegacion)
    )
    if pregunta_dias_cerrados:
        try:
            preparar_tablas_venta_dia()
            with conectar() as conn:
                total_dias_cerrados = conn.execute("""
                    SELECT COUNT(*)
                    FROM cierres_venta_dia
                    WHERE usuario = ?
                      AND estado = 'cerrado'
                """, (session["usuario"],)).fetchone()[0]
            return {
                "respuesta": f"Hemos tenido {int(total_dias_cerrados or 0)} días cerrados registrados.",
                "animacion": "explicar"
            }
        except Exception:
            app.logger.exception("Error contando días cerrados para Canci")
            return {
                "respuesta": "No pude consultar el historial de días cerrados.",
                "animacion": "atenta"
            }

    # Las preguntas de conteo son consultas informativas, no navegación.
    pregunta_conteo_inventario = bool(
        re.search(r"\b(cuantos?|numero de|cantidad de|total de)\b", pregunta_navegacion)
        and re.search(r"\b(productos?|articulos?)\b", pregunta_navegacion)
        and re.search(r"\b(inventario|existencias|stock)\b", pregunta_navegacion)
    )
    if pregunta_conteo_inventario:
        try:
            with conectar() as conn:
                total_productos = conn.execute(
                    "SELECT COUNT(*) AS total FROM productos"
                ).fetchone()["total"]
            return {
                "respuesta": f"Tenemos {int(total_productos or 0)} productos registrados en el inventario.",
                "animacion": "explicar"
            }
        except Exception:
            app.logger.exception("Error al contar productos para Canci")
            return {
                "respuesta": "No pude consultar el total de productos del inventario.",
                "animacion": "atenta"
            }

    # Las solicitudes de estrategia deben llegar a Gemini como análisis,
    # no convertirse en una consulta literal de ingresos del mes.
    es_pregunta_recomendacion = bool(re.search(
        r"\b(aumentar|aumento|aumente|incrementar|incremento|mejorar|mejore|"
        r"elevar|subir|impulsar|como aumento|como incrementar|como mejorar|"
        r"como puedo|como podria|como puedo hacer|que puedo hacer|que hago para|"
        r"que me recomiendas|que recomiendas|que sugieres|como hago|estrategia|"
        r"promocionar|promociones|"
        r"productos menos vendidos|menos vendidos|baja rotacion|"
        r"vender mas|vender mejor)\b",
        pregunta_navegacion
    ))

    # Normalizar y buscar productos por nombre, marca, código o combinación.
    def normalizar_texto_canci(valor):
        texto = unicodedata.normalize("NFD", str(valor or "").lower())
        texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", texto)).strip()

    def buscar_producto_canci(termino):
        termino_limpio = normalizar_texto_canci(termino)
        tokens = [t for t in termino_limpio.split() if len(t) > 1]
        if not tokens:
            return None

        with conectar() as conn:
            filas = conn.execute("""
                SELECT id, codigo, marca, nombre, tipo, tamano,
                       costo_compra, precio, precio_final, precio_six,
                       descuento, cantidad
                FROM productos
            """).fetchall()

        candidatos = []
        for fila in filas:
            producto = dict(fila)
            nombre_norm = normalizar_texto_canci(producto.get("nombre"))
            marca_norm = normalizar_texto_canci(producto.get("marca"))
            combinado = normalizar_texto_canci(
                " ".join(str(producto.get(k) or "") for k in
                         ("marca", "nombre", "codigo", "tipo", "tamano"))
            )
            tokens_producto = set(combinado.split())
            coincidencias = sum(1 for token in tokens if token in tokens_producto)
            if coincidencias == len(tokens):
                exacto_nombre = int(nombre_norm == termino_limpio)
                exacto_marca_nombre = int(
                    normalizar_texto_canci(f"{producto.get('marca')} {producto.get('nombre')}")
                    == termino_limpio
                )
                candidatos.append((
                    exacto_nombre, exacto_marca_nombre, coincidencias,
                    producto
                ))

        if not candidatos:
            return None

        candidatos.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return candidatos[0][3]

    # Consultas globales de rentabilidad: "menos ganancia por unidad"
    # no contiene el nombre de un producto. Se resuelve antes del parser
    # individual para impedir que "unidad" se interprete como producto.
    pide_ranking_menor_ganancia = bool(
        re.search(r"\b(menos|menor|mas baja|mas bajo)\b", pregunta_navegacion)
        and re.search(r"\b(ganancia|ganancias|utilidad|margen)\b", pregunta_navegacion)
        and re.search(r"\b(por unidad|por pieza|unitari[oa]s?)\b", pregunta_navegacion)
        and not re.search(r"\b(de|del|para|sobre|a)\s+[a-z0-9]+\s+[a-z0-9]+", pregunta_navegacion)
    )
    if pide_ranking_menor_ganancia:
        try:
            with conectar() as conn:
                filas_rentabilidad = conn.execute("""
                    SELECT nombre, marca, costo_compra,
                           CASE WHEN COALESCE(precio_final, 0) > 0
                                THEN precio_final ELSE precio END AS precio_venta
                    FROM productos
                    WHERE COALESCE(costo_compra, 0) > 0
                      AND (COALESCE(precio_final, 0) > 0 OR COALESCE(precio, 0) > 0)
                """).fetchall()
            ranking = []
            for fila in filas_rentabilidad:
                costo = float(fila["costo_compra"] or 0)
                precio = float(fila["precio_venta"] or 0)
                if precio > 0 and costo > 0:
                    ranking.append((precio - costo, fila["nombre"], fila["marca"], precio, costo))
            ranking.sort(key=lambda item: item[0])
            if not ranking:
                return {"respuesta": "No hay productos con precio de venta y costo de compra válidos para comparar su ganancia por unidad.", "animacion": "atenta"}
            lineas = [
                f"{nombre} ({marca or 'sin marca'}): ${margen:,.2f} por unidad"
                for margen, nombre, marca, precio, costo in ranking[:10]
            ]
            return {
                "respuesta": "Los productos con menor ganancia bruta por unidad, ordenados de menor a mayor, son: " + "; ".join(lineas) + ".",
                "animacion": "explicar"
            }
        except Exception:
            app.logger.exception("Error consultando ranking de menor ganancia por unidad para Canci")
            return {"respuesta": "No pude comparar la ganancia por unidad de los productos.", "animacion": "atenta"}

    # Detectar una consulta de margen de un producto concreto.
    pide_ganancia_producto = bool(
        re.search(
            r"\b(ganancia|ganancias|utilidad|margen|cuanto ganaria|"
            r"cuanto gano|que gano|ganaria)\b",
            pregunta_navegacion
        )
        and re.search(
            r"\b(por unidad|por pieza|por producto|por venta|por cada|"
            r"si vendo|al vender|por six|de|del)\b",
            pregunta_navegacion
        )
    )

    if pide_ganancia_producto:
        patrones_producto_margen = [
            r"\bcuanto\s+(?:ganaria|gano|me queda)\s+(?:por cada|por|con|de|del)\s+(.+)$",
            r"\b(?:ganancia|ganancias|utilidad|margen)(?: neta| bruta| estimada| estimadas)?\s+(?:de|del|por venta de|por unidad de|por six de|por)\s+(.+)$",
            r"\b(?:si vendo|al vender)\s+(?:el|la|los|las)?\s*(.+)$",
        ]
        termino_margen = ""
        for patron in patrones_producto_margen:
            m_producto = re.search(patron, pregunta_navegacion, flags=re.IGNORECASE)
            if m_producto:
                termino_margen = m_producto.group(1).strip(" ¿?¡!.,;:")
                break

        # Quitar coletillas conversacionales: "que venda", "que vendo", etc.
        termino_margen = re.sub(
            r"\s+que\s+(?:yo\s+)?(?:venda|vendo|vendamos|se venda|se vendan).*$",
            "", termino_margen, flags=re.I
        ).strip()
        termino_margen = re.sub(
            r"^(?:el|la|los|las|un|una)\s+", "", termino_margen, flags=re.I
        ).strip()

        if termino_margen:
            try:
                producto_margen = buscar_producto_canci(termino_margen)
                if producto_margen:
                    costo_u = float(producto_margen.get("costo_compra") or 0)
                    precio_u = (
                        float(producto_margen.get("precio_final") or 0)
                        or float(producto_margen.get("precio") or 0)
                    )
                    precio_six = float(producto_margen.get("precio_six") or 0)
                    nombre_margen = producto_margen.get("nombre") or termino_margen
                    cantidad_margen = int(producto_margen.get("cantidad") or 0)

                    if costo_u > 0 and precio_u > 0:
                        margen_u = precio_u - costo_u
                        pct_venta = (margen_u / precio_u * 100) if precio_u else 0
                        respuesta_margen = (
                            f"Señor, por cada unidad de {nombre_margen} la ganancia bruta "
                            f"estimada es ${margen_u:,.2f}. Se vende en ${precio_u:,.2f} "
                            f"y cuesta ${costo_u:,.2f}; eso representa un margen de "
                            f"{pct_venta:.1f}% sobre el precio de venta. "
                            f"Hay {cantidad_margen} unidades en existencia."
                        )
                        if precio_six > 0:
                            margen_six = precio_six - (costo_u * 6)
                            respuesta_margen += (
                                f" Si vende seis juntas al precio registrado de "
                                f"${precio_six:,.2f}, la ganancia bruta del six sería "
                                f"${margen_six:,.2f}."
                            )
                        return {"respuesta": respuesta_margen, "animacion": "explicar"}

                    return {
                        "respuesta": (
                            f"Encontré {nombre_margen}, pero falta registrar un costo "
                            "de compra y un precio válido para calcular su ganancia."
                        ),
                        "animacion": "atenta"
                    }

                return {
                    "respuesta": (
                        f"No encontré una coincidencia exacta para «{termino_margen}» "
                        "en el inventario. ¿Puede confirmarme el nombre o la marca?"
                    ),
                    "animacion": "atenta"
                }
            except Exception:
                app.logger.exception("Error calculando ganancia individual de producto para Canci")
                return {
                    "respuesta": "No pude calcular la ganancia de ese producto. Revisaré los datos de inventario.",
                    "animacion": "atenta"
                }

    # Simulación de descuentos: nunca modifica precios ni inventario.
    pide_simulacion_descuento = bool(
        re.search(r"\b(descuento|descontar|rebaja)\b", pregunta_navegacion)
        and re.search(r"\b(si hago|si aplico|que pasaria|como afectaria|afectaria|simula)\b",
                      pregunta_navegacion)
    )
    if pide_simulacion_descuento:
        m_descuento = re.search(r"(\d+(?:[.,]\d+)?)\s*%?", pregunta_navegacion)
        if not m_descuento:
            return {
                "respuesta": "Con gusto, señor. ¿De qué porcentaje sería el descuento?",
                "animacion": "atenta"
            }

        porcentaje_descuento = float(m_descuento.group(1).replace(",", "."))
        if not 0 < porcentaje_descuento < 100:
            return {
                "respuesta": "El descuento debe ser mayor que 0% y menor que 100%.",
                "animacion": "atenta"
            }

        termino_descuento = ""
        m_producto_descuento = re.search(
            r"\b(?:en|para|sobre|a|al)\s+(.+)$", pregunta_navegacion
        )
        if m_producto_descuento:
            termino_descuento = m_producto_descuento.group(1).strip(" ¿?¡!.,;:")
            termino_descuento = re.sub(
                r"\s+(?:cuanto ganaria por unidad|cuanto ganaria|cuanto|"
                r"ganancia|ganaria|por unidad|por pieza|por producto).*$",
                "", termino_descuento, flags=re.I
            )
            termino_descuento = re.sub(
                r"\s+(?:que\s+)?(?:venda|vendo|vendamos).*$", "",
                termino_descuento, flags=re.I
            ).strip()

        try:
            if termino_descuento:
                productos_descuento = [buscar_producto_canci(termino_descuento)]
                if not productos_descuento[0]:
                    return {
                        "respuesta": (
                            f"No encontré «{termino_descuento}» en el inventario. "
                            "Confírmeme el nombre del producto y vuelvo a simularlo."
                        ),
                        "animacion": "atenta"
                    }
                alcance_descuento = productos_descuento[0].get("nombre") or termino_descuento
            else:
                with conectar() as conn:
                    productos_descuento = [
                        dict(x) for x in conn.execute("""
                            SELECT nombre, marca, costo_compra, precio,
                                   precio_final, cantidad
                            FROM productos
                        """).fetchall()
                    ]
                alcance_descuento = "todo el inventario actual (por unidad)"

            utilidad_actual = 0.0
            utilidad_descuento = 0.0
            ventas_potenciales_actuales = 0.0
            ventas_potenciales_descuento = 0.0
            unidades_evaluadas = 0
            productos_sin_margen = []

            for p_desc in productos_descuento:
                if not p_desc:
                    continue
                costo = float(p_desc.get("costo_compra") or 0)
                precio = (
                    float(p_desc.get("precio_final") or 0)
                    or float(p_desc.get("precio") or 0)
                )
                cantidad = max(0, int(p_desc.get("cantidad") or 0))
                if precio <= 0 or costo <= 0 or cantidad <= 0:
                    continue
                precio_con_descuento = precio * (1 - porcentaje_descuento / 100)
                margen_original = precio - costo
                margen_nuevo = precio_con_descuento - costo
                utilidad_actual += margen_original * cantidad
                utilidad_descuento += margen_nuevo * cantidad
                ventas_potenciales_actuales += precio * cantidad
                ventas_potenciales_descuento += precio_con_descuento * cantidad
                unidades_evaluadas += cantidad
                if margen_nuevo < 0:
                    productos_sin_margen.append(
                        str(p_desc.get("nombre") or p_desc.get("marca") or "Producto")
                    )

            if unidades_evaluadas == 0:
                return {
                    "respuesta": (
                        "No encontré productos con precio, costo y existencias válidos "
                        "para simular el descuento."
                    ),
                    "animacion": "atenta"
                }

            # Cuando se indicó un producto concreto, responder por unidad.
            if termino_descuento and productos_descuento and productos_descuento[0]:
                p = productos_descuento[0]
                costo_u = float(p.get("costo_compra") or 0)
                precio_u = float(p.get("precio_final") or 0) or float(p.get("precio") or 0)
                precio_nuevo_u = precio_u * (1 - porcentaje_descuento / 100)
                ganancia_actual_u = precio_u - costo_u
                ganancia_nueva_u = precio_nuevo_u - costo_u
                nombre_u = p.get("nombre") or alcance_descuento
                return {
                    "respuesta": (
                        f"Señor, para {nombre_u}: el precio actual es ${precio_u:,.2f}. "
                        f"Con el descuento del {porcentaje_descuento:g}% quedaría en ${precio_nuevo_u:,.2f}. "
                        f"Restando el costo de compra de ${costo_u:,.2f}, la ganancia bruta sería "
                        f"${ganancia_nueva_u:,.2f} por unidad (antes era ${ganancia_actual_u:,.2f}). "
                        f"La ganancia por unidad disminuiría ${ganancia_actual_u - ganancia_nueva_u:,.2f}. "
                        + ("El precio quedaría por debajo del costo de compra." if ganancia_nueva_u < 0 else "El precio conservaría una ganancia bruta positiva.")
                    ),
                    "animacion": "explicar"
                }

            diferencia = utilidad_descuento - utilidad_actual
            respuesta_descuento = (
                f"Señor, simulé un descuento del {porcentaje_descuento:g}% para "
                f"{alcance_descuento}. Sobre {unidades_evaluadas} unidades disponibles, "
                f"la ganancia bruta potencial pasaría de ${utilidad_actual:,.2f} "
                f"a ${utilidad_descuento:,.2f}; disminuiría ${abs(diferencia):,.2f}. "
                f"Los ingresos potenciales bajarían de "
                f"${ventas_potenciales_actuales:,.2f} a "
                f"${ventas_potenciales_descuento:,.2f}. "
            )
            if productos_sin_margen:
                respuesta_descuento += (
                    "Atención: el descuento dejaría por debajo del costo a: "
                    + ", ".join(productos_sin_margen[:8]) + ". "
                )
            else:
                respuesta_descuento += (
                    "Con los costos registrados, los productos evaluados conservarían "
                    "un margen bruto positivo. "
                )
            respuesta_descuento += (
                "Es una proyección suponiendo que se vende toda esa existencia; "
                "no he cambiado precios ni registrado ventas."
            )
            return {"respuesta": respuesta_descuento, "animacion": "explicar"}

        except Exception:
            app.logger.exception("Error simulando descuento para Canci")
            return {
                "respuesta": "No pude completar la simulación del descuento con los datos actuales.",
                "animacion": "atenta"
            }

    # Detecta estadísticas aunque el usuario no diga "estadísticas".
    es_consulta_estadisticas = (not es_pregunta_recomendacion) and bool(re.search(
        r"\b(estadisticas?|ganancia|ganancias|ganamos|gane|utilidad|beneficio|"
        r"inversion|recuperad[oa]s?|recuperar|pendiente|falta por recuperar|"
        r"perdida|perdidas|ingreso|ingresos|venta|ventas|vendimos|vendido|"
        r"vendidas|vendidos|recaudado|recaudamos|"
        r"mas vendido|mas vendidos|producto mas vendido|productos mas vendidos|"
        r"mas (?:se ha |se a )?vendido|"
        r"se ha vendido mas|se a vendido mas|se vendio mas|"
        r"caja|corte de caja|movimientos de caja|gastos?|costos?|"
        r"inventario|esperad[oa]s?|potencial|proyeccion|proyectad[oa]s?|"
        r"estimad[oa]s?|net[oa]|resumen financiero|resumen completo|total de)\b",
        pregunta_navegacion
    ))

    verbo_navegacion = re.search(
        r"\b(abrir|abre|abran|abra|abras|habras|abreme|"
        r"quiero ver|quiero revisar|quiero consultar|"
        r"quiero que abras|quiero que abra|"
        r"ver|muestrame|mostrar|ensename|"
        r"llevame|llevarme|me llevas|llevame directo|"
        r"ir a|ve a|entra a|entrar a|navega a|"
        r"quiero ingresar|necesito ingresar|"
        r"quiero agregar|necesito agregar|"
        r"ingresar|agregar|anadir|dar de alta|"
        r"exportar|descargar)\b",
        pregunta_navegacion
    )

    acciones_inventario = [
        (
            "inventario_ingresar",
            r"\b(ingresar|agregar|anadir|dar de alta|"
            r"registrar)\b.*\b(producto|productos|mercancia)\b|"
            r"\b(producto nuevo|nuevo producto|"
            r"alta de producto|capturar producto)\b"
        ),
        (
            "inventario_faltantes",
            r"\b(productos? faltantes?|faltantes|"
            r"existencias bajas|productos agotados?|"
            r"productos sin existencia)\b"
        ),
        (
            "inventario_merma",
            r"\b(merma|mermas|merma para cambio|"
            r"productos danados|productos danados para cambio|"
            r"productos echados a perder)\b"
        ),
        (
            "inventario_six",
            r"\b(lista de precios por six|"
            r"precios por six|precios por seis|"
            r"lista de six)\b"
        ),
        (
            "inventario_precios",
            r"\b(precios y descuentos|"
            r"lista de precios|descuentos|ofertas)\b"
        ),
        (
            "inventario_impuestos",
            r"\b(impuestos|configuracion de impuestos)\b"
        ),
        (
            "inventario_exportar",
            r"\b(exportar|exportacion|descargar)\b.*"
            r"\b(inventario|reportes)\b|"
            r"\b(exportar inventario|exportar de inventario|"
            r"exportar reportes|exportacion de inventario|"
            r"descargar inventario)\b"
        ),
        (
            "inventario",
            r"\b(seccion de inventario|menu de inventario|"
            r"modulo de inventario|inventario)$"
        ),
        (
            "inventario_lista",
            r"\b(inventario general|lista de productos|"
            r"todos los productos|productos registrados|"
            r"existencias del inventario)\b"
        ),
        (
            "ventas",
            r"\b(seccion de ventas|menu de ventas|"
            r"modulo de ventas|ventas)$"
        ),
        (
            "ventas_efectivo",
            r"\b(pagos en efectivo|pago en efectivo|"
            r"ventas en efectivo|cobros en efectivo)\b"
        ),
        (
            "ventas_tarjeta",
            r"\b(pagos con tarjeta|pago con tarjeta|"
            r"ventas con tarjeta|cobros con tarjeta)\b"
        ),
        (
            "gastos_fijos",
            r"\b(gastos fijos|gastos del negocio|desglose de gastos)\b"
        ),
        (
            "estadisticas",
            r"\b(estadisticas|estadistica|"
            r"reportes estadisticos)\b"
        ),
        (
            "ventas_dia",
            r"\b(ventas del dia|venta del dia|"
            r"ventas diarias|venta diaria)\b"
        ),
        (
            "ventas_semanal",
            r"\b(ventas semanales|venta semanal|"
            r"ventas de la semana)\b"
        ),
        (
            "ventas_mes",
            r"\b(ventas del mes|venta del mes|"
            r"ventas mensuales|venta mensual)\b"
        ),
        (
            "cierre_caja",
            r"\b(cierre de caja|cerrar caja|"
            r"corte de caja)\b"
        ),
        (
            "configuracion",
            r"\b(configuracion|configuraciones|ajustes)\b"
        )
    ]

    nombres_acciones = {
        "inventario_lista": "Inventario general",
        "inventario_ingresar": "Ingresar productos",
        "inventario_faltantes": "Productos faltantes",
        "inventario_merma": "Merma para cambio",
        "inventario_six": "Lista de precios por six",
        "inventario_precios": "Precios y descuentos",
        "inventario_impuestos": "Impuestos",
        "inventario_exportar": "Exportar inventario",
        "ventas_efectivo": "Pagos en efectivo",
        "ventas_tarjeta": "Pagos con tarjeta",
        "estadisticas": "Estadísticas",
        "gastos_fijos": "Gastos",
        "configuracion": "Configuración",
        "ventas_dia": "Venta del día",
        "ventas_semanal": "Venta semanal",
        "ventas_mes": "Venta del mes",
        "cierre_caja": "Cierre de caja",
        "inventario": "Sección de Inventario",
        "ventas": "Sección de Ventas"
    }

    accion_detectada = None

    # ==========================================
    # DETECTAR ACCIONES DE NAVEGACIÓN
    # ==========================================

    for accion, patron in acciones_inventario:
        if re.search(patron, pregunta_navegacion):
            accion_detectada = accion
            break

    # No navegar si el usuario está solicitando información estadística.
    if (
        verbo_navegacion
        and accion_detectada
    ):
        return {
            "respuesta": (
                "Claro, jefe. Enseguida le llevo a "
                + nombres_acciones[accion_detectada]
                + "."
            ),
            "accion": accion_detectada,
            "animacion": "explicar"
        }

    # Frases generales: sugerir una sección y pedir confirmación.
    patrones_sugerencia = [
        (
            "inventario_lista",
            r"\b(inventario general|lista de productos|"
            r"todos los productos|productos registrados|"
            r"existencias del inventario)\b"
        ),
        (
            "inventario",
            r"\b(seccion de inventario|menu de inventario|"
           r"modulo de inventario|inventario)$"
        ),
        (
            "inventario_ingresar",
            r"\b(quiero|necesito|puedo)\b.*"
            r"\b(meter|poner|dar de alta|registrar)\b.*"
            r"\b(producto|productos)\b"
        ),
        (
            "inventario_merma",
            r"\b(revisar|consultar|ver)\b.*"
            r"\b(danados|echados a perder|perdidas)\b"
        ),
        (
            "ventas",
            r"\b(seccion de ventas|menu de ventas|"
            r"modulo de ventas|ventas)$"
        )

    ]

    for accion, patron in patrones_sugerencia:
        if not es_consulta_estadisticas and not es_pregunta_recomendacion and re.search(patron, pregunta_navegacion):
            return {
                "respuesta": (
                    "¿Quisiste pedirme que abra "
                    + nombres_acciones[accion]
                    + "? Responde sí para confirmar o no para cancelar."
                ),
                "accion_sugerida": accion,
                "requiere_confirmacion": True,
                "animacion": "atenta"
            }

    # Si pide abrir algo pero no especifica qué sección.
    if re.search(
        r"\b(abrir|abre|abreme|abras|abra|quiero que abras|"
        r"quiero abrir|necesito abrir)\b",
        pregunta_navegacion
    ):
        return {
            "respuesta": (
                "Claro, jefe. ¿A qué sección desea que le lleve: Ventas, "
                "Inventario, Estadísticas o Configuración?"
            ),
            "requiere_aclaracion": True,
            "animacion": "atenta"
        }


    try:

        # ======================================
        # 1. IMPORTAR CONSULTAS
        # ======================================

        from database.canci_consultas import (
            consultar_inventario,
            consultar_todos_productos,
            buscar_productos,
            consultar_productos_faltantes,
            consultar_productos_agotados,
            consultar_precios_productos,
            consultar_productos_en_oferta,
            consultar_merma,
            consultar_resumen_merma
        )

        pregunta_lower = pregunta.lower()
        contexto_datos = {}

        # Para recomendaciones, dar a Gemini cifras actuales y productos de baja rotación.
        if es_pregunta_recomendacion:
            try:
                datos_recomendacion = api_estadisticas("month", top_override=10)
                if isinstance(datos_recomendacion, tuple):
                    datos_recomendacion = datos_recomendacion[0]
                if isinstance(datos_recomendacion, dict) and not datos_recomendacion.get("error"):
                    contexto_datos["estadisticas"] = datos_recomendacion
                hoy_reco = datetime.now().date()
                inicio_reco = hoy_reco.replace(day=1).strftime("%Y-%m-%d")
                fin_reco = (hoy_reco + timedelta(days=1)).strftime("%Y-%m-%d")
                with conectar() as conn:
                    filas_baja_rotacion = conn.execute("""
                        SELECT
                            p.id, p.nombre, p.marca, p.tipo, p.tamano,
                            p.cantidad, p.costo_compra, p.precio,
                            p.precio_final, p.precio_six,
                            COALESCE((
                                SELECT SUM(COALESCE(NULLIF(d.unidades_descontadas, 0), d.cantidad))
                                FROM detalle_ventas d
                                INNER JOIN ventas v ON v.id = d.venta_id
                                WHERE d.producto_id = p.id
                                  AND datetime(v.fecha) >= datetime(?)
                                  AND datetime(v.fecha) < datetime(?)
                            ), 0) AS unidades_vendidas,
                            COALESCE((
                                SELECT SUM(d.subtotal)
                                FROM detalle_ventas d
                                INNER JOIN ventas v ON v.id = d.venta_id
                                WHERE d.producto_id = p.id
                                  AND datetime(v.fecha) >= datetime(?)
                                  AND datetime(v.fecha) < datetime(?)
                            ), 0) AS importe_vendido
                        FROM productos p
                        ORDER BY unidades_vendidas ASC, importe_vendido ASC,
                                 p.nombre COLLATE NOCASE
                        LIMIT 20
                    """, (inicio_reco, fin_reco, inicio_reco, fin_reco)).fetchall()
                    productos_baja = [dict(x) for x in filas_baja_rotacion]
                    for producto_baja in productos_baja:
                        precio_baja = (
                            float(producto_baja.get("precio_final") or 0)
                            or float(producto_baja.get("precio") or 0)
                        )
                        costo_baja = float(producto_baja.get("costo_compra") or 0)
                        margen_baja = precio_baja - costo_baja
                        producto_baja["margen_bruto_unitario"] = round(margen_baja, 2)
                        producto_baja["margen_sobre_venta_pct"] = (
                            round(margen_baja / precio_baja * 100, 1)
                            if precio_baja > 0 else None
                        )
                    contexto_datos["productos_menor_rotacion_mes"] = productos_baja
            except Exception:
                app.logger.exception("No se pudieron preparar datos para recomendaciones de Canci")

        # ======================================
        # 2. IDENTIFICAR QUÉ QUIERE CONSULTAR
        # ======================================

        palabras_merma = [
            "merma", "mermas", "dañado", "dañados",
            "danado", "danados", "pérdida por merma",
            "perdida por merma"
        ]

        palabras_ofertas = [
            "oferta", "ofertas", "descuento",
            "descuentos", "promoción", "promociones"
        ]

        palabras_agotados = [
            "agotado", "agotados", "sin existencia",
            "sin existencias", "productos faltantes",
            "producto faltante", "reabastecer",
            "pocas existencias", "stock bajo",
            "acabado", "acabados", "se han acabado",
            "ya se han acabado", "ya se acabaron",
            "se acabaron", "ya no hay", "sin stock"
        ]

        palabras_todos = [
            "todo el inventario", "todos los productos",
            "inventario completo", "lista de productos",
            "muéstrame todo", "muestrame todo",
            "dime todos los productos"
        ]

        palabras_precios = [
            "precio", "precios", "cuesta", "cuestan",
            "costo", "six", "por six", "cuánto vale",
            "cuanto vale"
        ]

        palabras_inventario = [
            "inventario", "existencias", "existencia",
            "stock", "unidades", "productos",
            "producto", "cuánto tengo", "cuanto tengo",
            "información de", "informacion de",
            "información del producto",
            "informacion del producto",
            "dame toda la información",
            "dame toda la informacion",
            "dime todo sobre",
            "dime todo de",
            "datos del producto",
            "datos de",
            "tenemos", "hay", "existe", "existen"
        ]

        # Simulaciones financieras hipotéticas. Nunca modifican SQLite.
        pregunta_hipotetica = bool(re.search(
            r"\b(que pasaria|que pasa si|si agrego|si compro|si vendo|supongamos|por ejemplo|si tuviera|simula|simulacion)\b",
            pregunta_navegacion
        ))
        if pregunta_hipotetica:
            numeros = [
                float(x.replace(",", "."))
                for x in re.findall(r"\d+(?:[.,]\d{1,2})?", pregunta_navegacion)
            ]
            fmt_sim = lambda valor: f"${float(valor):,.2f}"
            es_merma = bool(re.search(r"\b(merma|mermar|perdida|perder)\b", pregunta_navegacion))
            es_alta_producto = bool(re.search(
                r"\b(agrego|agregar|compro|comprar|nuevo producto|producto nuevo)\b",
                pregunta_navegacion
            ))

            if es_merma:
                if not numeros:
                    return {"respuesta": "Con gusto, señor. Para simular la merma necesito el costo de compra por unidad o el valor total de la pérdida. ¿Qué importe desea evaluar?", "animacion": "atenta"}
                if len(numeros) >= 2 and re.search(r"\b(unidades|productos|piezas)\b", pregunta_navegacion):
                    cantidad_merma, costo_merma = numeros[0], numeros[1]
                    perdida_simulada = cantidad_merma * costo_merma
                    detalle_merma = f"{cantidad_merma:g} unidades a {fmt_sim(costo_merma)} cada una"
                else:
                    perdida_simulada = numeros[-1]
                    detalle_merma = f"una pérdida total de {fmt_sim(perdida_simulada)}"
                return {"respuesta": (
                    f"Señor, en esta simulación {detalle_merma} representa una merma "
                    f"de {fmt_sim(perdida_simulada)}. La utilidad del periodo disminuiría "
                    f"en esa cantidad, manteniendo todo lo demás igual. No he registrado "
                    f"la merma ni modificado existencias. ¿Desea que también calcule cómo "
                    f"cambiarían la utilidad neta y la recuperación de inversión?"
                ), "animacion": "explicar"}

            if es_alta_producto:
                if len(numeros) < 2:
                    return {"respuesta": "Claro, señor. Para calcular el impacto de agregar el producto necesito su costo de compra y su precio de venta. ¿Cuáles serían?", "animacion": "atenta"}
                cantidad_nueva = 1
                m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:unidades|piezas|productos)\b", pregunta_navegacion)
                if m:
                    cantidad_nueva = max(1, int(float(m.group(1).replace(",", "."))))
                numeros_producto = numeros[:]
                if m and numeros_producto and abs(numeros_producto[0] - cantidad_nueva) < 0.0001:
                    numeros_producto = numeros_producto[1:]
                if len(numeros_producto) < 2:
                    return {"respuesta": "Para terminar el cálculo necesito el costo de compra y el precio de venta por unidad.", "animacion": "atenta"}
                costo_nuevo, precio_nuevo = numeros_producto[0], numeros_producto[1]
                inversion_adicional = costo_nuevo * cantidad_nueva
                venta_potencial_adicional = precio_nuevo * cantidad_nueva
                margen_adicional = (precio_nuevo - costo_nuevo) * cantidad_nueva
                return {"respuesta": (
                    f"Señor, si agrega {cantidad_nueva} unidad(es), con costo de "
                    f"{fmt_sim(costo_nuevo)} y precio de venta de {fmt_sim(precio_nuevo)} "
                    f"por unidad, la inversión aumentaría {fmt_sim(inversion_adicional)}. "
                    f"La venta potencial aumentaría {fmt_sim(venta_potencial_adicional)} "
                    f"y el margen bruto estimado sería {fmt_sim(margen_adicional)}, antes "
                    f"de gastos operativos. Es una simulación: no he agregado el producto. "
                    f"¿Quiere que calcule también el efecto sobre la utilidad neta con los "
                    f"gastos fijos actuales?"
                ), "animacion": "explicar"}

            if re.search(r"\b(costo|costara|cuesta|compro|compre)\b", pregunta_navegacion) and re.search(
                r"\b(vendo|vender|venta)\b", pregunta_navegacion
            ):
                if len(numeros) >= 2:
                    costo_h, precio_h = numeros[0], numeros[1]
                    margen_h = precio_h - costo_h
                    porcentaje_h = (margen_h / costo_h * 100) if costo_h else 0
                    return {"respuesta": (
                        f"Con gusto, señor. El margen bruto sería de {fmt_sim(margen_h)} "
                        f"por unidad ({porcentaje_h:.1f}% sobre el costo), antes de gastos "
                        f"operativos. Es una simulación y no modifica el inventario. "
                        f"¿Desea que proyecte el resultado para una cantidad específica?"
                    ), "animacion": "explicar"}
                return {"respuesta": "Para hacer el cálculo, señor, indíqueme el costo de compra y el precio de venta.", "animacion": "atenta"}

        # 3. CONSULTAR MERMA
        # ======================================
        if es_consulta_estadisticas:

            if re.search(r"\b(hoy|dia|diaria|diario)\b", pregunta_navegacion):
                periodo_canci = "today"
            elif "semana" in pregunta_navegacion:
                periodo_canci = "week"
            elif re.search(r"\b(mes|mensual)\b", pregunta_navegacion):
                periodo_canci = "month"
            elif re.search(
                r"\b(historico|historica|hasta ahora|hasta el momento|desde el inicio|desde que inicio|acumulado|acumulada)\b",
                pregunta_navegacion
            ):
                periodo_canci = "all"
            elif periodo_seleccionado in ("today", "week", "month", "all"):
                periodo_canci = periodo_seleccionado
            else:
                periodo_canci = "month"

            resultado_estadisticas = api_estadisticas(periodo_canci, top_override=10)
            if isinstance(resultado_estadisticas, tuple):
                resultado_estadisticas = resultado_estadisticas[0]
            if not isinstance(resultado_estadisticas, dict) or resultado_estadisticas.get("error"):
                return {"respuesta": "No pude consultar las estadísticas en este momento.", "animacion": "atenta"}

            contexto_datos["estadisticas"] = resultado_estadisticas
            periodo_texto = {
                "today": "hoy", "week": "esta semana",
                "month": "este mes", "all": "desde el inicio"
            }.get(periodo_canci, "el periodo seleccionado")

            if re.search(r"\b(pendiente|falta por recuperar|falta.*recuperar)\b", pregunta_navegacion):
                importe = float(resultado_estadisticas.get("pending") or 0)
                return {"respuesta": f"Faltan ${importe:,.2f} pesos por recuperar.", "animacion": "explicar"}

            if re.search(r"\b(recuperad[oa]s?|recuperar)\b", pregunta_navegacion):
                importe = float(resultado_estadisticas.get("recovered") or 0)
                return {"respuesta": f"Hemos recuperado ${importe:,.2f} pesos {periodo_texto}.", "animacion": "explicar"}

            if re.search(
                r"\b(mas (?:se ha |se a )?vendido|mas vendidos|"
                r"producto mas vendido|productos mas vendidos|"
                r"(?:que )?producto(?:s)? se (?:ha|a) vendido mas|"
                r"se ha vendido mas|se a vendido mas|se vendio mas)\b",
                pregunta_navegacion
            ):
                top = resultado_estadisticas.get("best_products") or []
                if not top:
                    return {"respuesta": f"No hay productos vendidos registrados {periodo_texto}.", "animacion": "atenta"}
                lineas = [
                    f"{i}. {p.get('nombre', 'Sin nombre')}: {int(p.get('unidades') or 0)} unidades (${float(p.get('total') or 0):,.2f})"
                    for i, p in enumerate(top, 1)
                ]
                return {
                    "respuesta": f"Señor, estos son los productos más vendidos {periodo_texto}: " + "; ".join(lineas) + ".",
                    "animacion": "explicar"
                }

            def dinero_canci(valor):
                return f"${float(valor or 0):,.2f}"

            if re.search(r"\b(costo|valor)\b", pregunta_navegacion) and re.search(
                r"\b(inventario|mercancia|existencias)\b", pregunta_navegacion
            ):
                costo_tablero = resultado_estadisticas.get(
                    "cost_stock", resultado_estadisticas.get("initial_investment", 0)
                )
                costo_stock_actual = resultado_estadisticas.get("current_stock_cost")
                respuesta_costo = (
                    f"Señor, el costo del inventario que muestra el tablero es "
                    f"{dinero_canci(costo_tablero)}. Representa la inversión acumulada "
                    f"y no disminuye por las ventas."
                )
                if costo_stock_actual is not None:
                    respuesta_costo += (
                        f" El costo de las existencias que quedan actualmente es "
                        f"{dinero_canci(costo_stock_actual)}; es un indicador distinto."
                    )
                return {"respuesta": respuesta_costo, "animacion": "explicar"}

            if re.search(r"\b(resumen|completo|completa|todas las estadisticas|toda la informacion|como vamos|estado del negocio)\b", pregunta_navegacion):
                top = resultado_estadisticas.get("best_products") or []
                ranking = "; ".join(f"{i}. {p.get('nombre', 'Sin nombre')} ({int(p.get('unidades') or 0)} unidades)" for i, p in enumerate(top, 1)) or "Sin ventas registradas"
                return {"respuesta": (f"Señor, resumen {periodo_texto}: ventas {dinero_canci(resultado_estadisticas.get('revenue'))} en {int(resultado_estadisticas.get('sales_count') or 0)} operaciones. Efectivo {dinero_canci(resultado_estadisticas.get('cash_sales'))}; tarjeta {dinero_canci(resultado_estadisticas.get('card_sales'))}. Ganancia neta del periodo {dinero_canci(resultado_estadisticas.get('profit'))}; costo de productos vendidos {dinero_canci(resultado_estadisticas.get('cost_of_goods'))}; gastos fijos {dinero_canci(resultado_estadisticas.get('expenses'))}; mermas {dinero_canci(resultado_estadisticas.get('total_losses'))}. Inversión {dinero_canci(resultado_estadisticas.get('initial_investment'))}; recuperado históricamente {dinero_canci(resultado_estadisticas.get('recovered'))}; pendiente {dinero_canci(resultado_estadisticas.get('pending'))}. Venta potencial {dinero_canci(resultado_estadisticas.get('potential_unit'))} por unidad o {dinero_canci(resultado_estadisticas.get('potential_six'))} por six. Ganancia estimada {dinero_canci(resultado_estadisticas.get('estimated_unit'))} por unidad o {dinero_canci(resultado_estadisticas.get('estimated_six'))} por six. Utilidad neta proyectada {dinero_canci(resultado_estadisticas.get('net_unit'))} por unidad o {dinero_canci(resultado_estadisticas.get('net_six'))} por six. Productos más vendidos: {ranking}."), "animacion": "explicar"}

            # Priorizar proyecciones antes de los ingresos históricos.
            if re.search(r"\b(venta|ventas)\b", pregunta_navegacion) and re.search(r"\b(esperada|esperado|esperadas|esperados|potencial|proyectada|proyectado)\b", pregunta_navegacion):
                return {
                    "respuesta": (
                        f"Señor, la venta potencial de todo el inventario es de "
                        f"{dinero_canci(resultado_estadisticas.get('potential_unit'))} "
                        f"si se vende por unidad o "
                        f"{dinero_canci(resultado_estadisticas.get('potential_six'))} "
                        f"si se vende por six."
                    ),
                    "animacion": "explicar"
                }

            if re.search(r"\b(ganancia|ganancias)\b", pregunta_navegacion) and re.search(r"\b(estimada|estimado|estimadas|estimados|proyectada|proyectado)\b", pregunta_navegacion):
                return {
                    "respuesta": (
                        f"Señor, la ganancia estimada es de "
                        f"{dinero_canci(resultado_estadisticas.get('estimated_unit'))} "
                        f"si vende por unidad y "
                        f"{dinero_canci(resultado_estadisticas.get('estimated_six'))} "
                        f"si vende por six."
                    ),
                    "animacion": "explicar"
                }

            if re.search(r"\b(venta|ventas|ingresos?)\b", pregunta_navegacion) and re.search(r"\b(total|cuanto|cuanta|importe|monto)\b", pregunta_navegacion):
                return {"respuesta": f"Señor, el total de ventas {periodo_texto} es {dinero_canci(resultado_estadisticas.get('revenue'))}, en {int(resultado_estadisticas.get('sales_count') or 0)} operaciones.", "animacion": "explicar"}

            if re.search(r"\b(gastos?|costos fijos)\b", pregunta_navegacion):
                desglose = resultado_estadisticas.get("fixed_expenses") or {}
                detalle_gastos = "; ".join(
                    f"{nombre}: {dinero_canci(desglose.get(clave))}"
                    for clave, nombre in (
                        ("sueldos", "sueldos"),
                        ("renta", "renta"),
                        ("agua", "agua"),
                        ("luz", "luz"),
                        ("internet", "internet"),
                        ("otros", "otros gastos"),
                    )
                )
                total_gastos = resultado_estadisticas.get(
                    "expenses", desglose.get("total", 0)
                )
                return {
                    "respuesta": (
                        f"Señor, los gastos fijos registrados suman "
                        f"{dinero_canci(total_gastos)}. Desglose: {detalle_gastos}."
                    ),
                    "animacion": "explicar"
                }

            if re.search(r"\b(utilidad neta|utilidad final|ganancia neta)\b", pregunta_navegacion):
                return {"respuesta": f"Señor, la utilidad neta proyectada es de {dinero_canci(resultado_estadisticas.get('net_unit'))} por unidad o {dinero_canci(resultado_estadisticas.get('net_six'))} por six.", "animacion": "explicar"}

            if re.search(r"\b(ganancia|ganancias|ganamos|gane|utilidad|beneficio)\b", pregunta_navegacion):
                importe = float(resultado_estadisticas.get("profit") or 0)
                pregunta_binaria = bool(re.search(
                    r"\b(tuvimos|hubo|hay|existe|obtuvimos|se obtuvo|generamos)\b",
                    pregunta_navegacion
                ))
                if pregunta_binaria and importe > 0:
                    texto_ganancia = (
                        f"Sí, señor. Tuvimos una ganancia neta {periodo_texto} de "
                        f"${importe:,.2f}, después de descontar el costo de los "
                        "productos, las mermas y los gastos fijos."
                    )
                elif pregunta_binaria and importe < 0:
                    texto_ganancia = (
                        f"No, señor. No tuvimos ganancia neta {periodo_texto}; "
                        f"se registró una pérdida de ${abs(importe):,.2f}, "
                        "después de descontar el costo de los productos, las "
                        "mermas y los gastos fijos."
                    )
                elif pregunta_binaria:
                    texto_ganancia = (
                        f"No, señor. {periodo_texto.capitalize()} no se registró "
                        "ganancia ni pérdida neta; el resultado fue de $0.00."
                    )
                else:
                    texto_ganancia = (
                        f"Señor, la ganancia neta {periodo_texto}, después de "
                        f"descontar costo de productos, mermas y gastos fijos, "
                        f"es de ${importe:,.2f}."
                    )
                return {"respuesta": texto_ganancia, "animacion": "explicar"}

            pide_numero_ventas = bool(re.search(
                r"\b(cuantas?|numero de|cantidad de)\b",
                pregunta_navegacion
            ))
            metodo_tarjeta = bool(re.search(r"\b(tarjeta|credito|debito)\b", pregunta_navegacion))
            metodo_efectivo = bool(re.search(r"\b(efectivo|contado)\b", pregunta_navegacion))

            if metodo_tarjeta or metodo_efectivo:
                if metodo_tarjeta:
                    importe = float(resultado_estadisticas.get("card_sales") or 0)
                    cantidad = int(resultado_estadisticas.get("card_sales_count") or 0)
                    metodo_texto = "con tarjeta"
                else:
                    importe = float(resultado_estadisticas.get("cash_sales") or 0)
                    cantidad = int(resultado_estadisticas.get("cash_sales_count") or 0)
                    metodo_texto = "en efectivo"

                if pide_numero_ventas:
                    return {
                        "respuesta": f"Se realizaron {cantidad} ventas {metodo_texto} {periodo_texto}.",
                        "animacion": "explicar"
                    }
                return {
                    "respuesta": f"Se registraron ${importe:,.2f} pesos en ventas {metodo_texto} {periodo_texto}.",
                    "animacion": "explicar"
                }

            if pide_numero_ventas and re.search(r"\b(venta|ventas|operaciones)\b", pregunta_navegacion):
                cantidad = int(resultado_estadisticas.get("sales_count") or 0)
                return {
                    "respuesta": f"Se realizaron {cantidad} ventas {periodo_texto}.",
                    "animacion": "explicar"
                }

            if re.search(r"\b(venta|ventas|vendimos|vendido|ingreso|ingresos|recaudado|recaudamos)\b", pregunta_navegacion):
                importe = float(resultado_estadisticas.get("revenue") or 0)
                pregunta_binaria = bool(re.search(
                    r"\b(tuvimos|hubo|hay|existe|realizamos|hicimos|registramos)\b",
                    pregunta_navegacion
                ))
                if pregunta_binaria and importe > 0:
                    respuesta_ventas = (
                        f"Sí, señor. Tuvimos ventas {periodo_texto} por "
                        f"${importe:,.2f} pesos, en "
                        f"{int(resultado_estadisticas.get('sales_count') or 0)} operaciones."
                    )
                elif pregunta_binaria:
                    respuesta_ventas = (
                        f"No, señor. No se registraron ventas {periodo_texto}; "
                        "el total es de $0.00 pesos."
                    )
                else:
                    respuesta_ventas = f"${importe:,.2f} pesos en ventas {periodo_texto}."
                return {"respuesta": respuesta_ventas, "animacion": "explicar"}

            if re.search(r"\b(caja|corte de caja|movimientos de caja)\b", pregunta_navegacion):
                efectivo = float(resultado_estadisticas.get("cash_sales") or 0)
                tarjeta = float(resultado_estadisticas.get("card_sales") or 0)
                total = float(resultado_estadisticas.get("revenue") or 0)
                cantidad = int(resultado_estadisticas.get("sales_count") or 0)
                return {
                    "respuesta": f"Caja {periodo_texto}: ${total:,.2f} en ventas, ${efectivo:,.2f} en efectivo y ${tarjeta:,.2f} con tarjeta. Operaciones: {cantidad}.",
                    "animacion": "explicar"
                }


        # ======================================
        # 4. CONSULTAR MERMA
        # ======================================

        elif any(p in pregunta_lower for p in palabras_merma):
        
            contexto_datos["resumen_merma"] = (
                consultar_resumen_merma()
            )

            contexto_datos["registros_merma"] = (
                consultar_merma(limite=100)
            )

        # ======================================
        # 4. CONSULTAR PRODUCTOS AGOTADOS
        # ======================================

        elif any(p in pregunta_lower for p in palabras_agotados):

            productos_agotados = consultar_productos_agotados()
            productos_faltantes = consultar_productos_faltantes()

            contexto_datos["productos_agotados"] = productos_agotados
            contexto_datos["productos_existencias_bajas"] = productos_faltantes

            # Respuesta directa y basada en SQLite para productos agotados.
            consulta_agotados = bool(re.search(
                r"\b(agotad[oa]s?|acabado|acabados|"
                r"se han acabado|ya se han acabado|ya se acabaron|"
                r"se acabaron|ya no hay|sin stock|sin existencia)\b",
                pregunta_navegacion
            ))

            if consulta_agotados:
                if not productos_agotados:
                    return {
                        "respuesta": "No hay productos agotados.",
                        "animacion": "si"
                    }

                nombres = [
                    str(producto.get("nombre") or "Producto sin nombre")
                    for producto in productos_agotados
                ]
                return {
                    "respuesta": "Agotados: " + ", ".join(nombres[:15]) + ".",
                    "animacion": "explicar"
                }

        # ======================================
        # 5. CONSULTAR OFERTAS Y DESCUENTOS
        # ======================================

        elif any(p in pregunta_lower for p in palabras_ofertas):

            contexto_datos["productos_en_oferta"] = (
                consultar_productos_en_oferta()
            )

            contexto_datos["precios_y_descuentos"] = (
                consultar_precios_productos()
            )

        # ======================================
        # 6. CONSULTAR TODO EL INVENTARIO
        # ======================================

        elif any(p in pregunta_lower for p in palabras_todos):

            contexto_datos["resumen_inventario"] = (
                consultar_inventario()
            )

            contexto_datos["todos_los_productos"] = (
                consultar_todos_productos(limite=100)
            )

        
        # ======================================
        # CONSULTAR LISTA DE PRECIOS POR SIX
        # ======================================

        elif (
            re.search(
                r"\b(precio|precios)\b.*\b(six|seis)\b|"
                r"\b(six|seis)\b.*\b(precio|precios)\b",
                pregunta_navegacion
            )
            or (
                re.search(r"\b(productos?|articulos?)\b", pregunta_navegacion)
                and re.search(r"\b(six|seis)\b", pregunta_navegacion)
            )
            or (
                re.search(r"\b(lista completa|ver la lista|mostrar la lista)\b", pregunta_navegacion)
                and any(
                    re.search(r"\b(six|seis)\b", str(m.get("content", "")).lower())
                    for m in (historial[-8:] if isinstance(historial, list) else [])
                    if isinstance(m, dict)
                )
            )
        ):

            with conectar() as conn:
                filas_six = conn.execute("""
                    SELECT codigo, nombre, marca, precio_six
                    FROM productos
                    WHERE COALESCE(CAST(precio_six AS REAL), 0) > 0
                    ORDER BY nombre COLLATE NOCASE ASC
                """).fetchall()

            productos_six = [dict(fila) for fila in filas_six]
            total_six = len(productos_six)

            pide_conteo_six = bool(re.search(
                r"\b(cuantos?|numero de|cantidad de|total de)\b",
                pregunta_navegacion
            ))
            pide_lista_six = bool(re.search(
                r"\b(lista|listar|muestrame|mostrar|ver)\b",
                pregunta_navegacion
            ))

            if pide_conteo_six and not pide_lista_six:
                return {
                    "respuesta": f"Tenemos {total_six} productos con precio por six registrado.",
                    "animacion": "explicar"
                }

            if not productos_six:
                return {
                    "respuesta": "No hay productos con precio por six registrado.",
                    "animacion": "atenta"
                }

            lineas_six = [
                f"{p.get('nombre') or 'Producto'}: ${float(p.get('precio_six') or 0):,.2f}"
                for p in productos_six[:30]
            ]
            respuesta_six = (
                f"Hay {total_six} productos con precio por six. La lista es: "
                + "; ".join(lineas_six)
                + ("." if total_six <= 30 else f"; y {total_six - 30} productos más.")
            )
            return {
                "respuesta": respuesta_six,
                "animacion": "explicar"
            }

        # ======================================
        # 7. BUSCAR PRODUCTO O CONSULTAR PRECIO
        # ======================================

        elif (
            any(p in pregunta_lower for p in palabras_precios)
            or any(p in pregunta_lower for p in palabras_inventario)
        ):

            contexto_datos["resumen_inventario"] = (
                consultar_inventario()
            )

            # Limpiar la pregunta para extraer
            # el nombre del producto.

            patrones_busqueda = [
                # Preguntas directas de existencia
                r"(?:tenemos|hay|existe|existen)\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+)?(.+)",

                # Búsquedas por marca
                r"(?:qué|que)\s+productos?\s+(?:tenemos|hay|existen)\s+(?:de\s+)?(?:la\s+)?marca\s+(.+)",
                r"productos?\s+(?:de\s+)?(?:la\s+)?marca\s+(.+)",

                # Información completa de un producto
                r"dame\s+toda\s+la\s+informaci[oó]n\s+(?:de|del)\s+(.+)",
                r"dime\s+todo\s+(?:sobre|de)\s+(.+)",
                r"informaci[oó]n\s+(?:del\s+producto|de)\s+(.+)",
                r"datos\s+(?:del\s+producto|de)\s+(.+)",

                # Búsquedas directas
                r"busca(?:r)?\s+(?:el\s+)?producto\s+(.+)",
                r"busca(?:r)?\s+(.+)",

                # Consultas de precios
                r"(?:qu[eé]|cual)\s+(?:es\s+)?(?:el\s+)?precio\s+(?:de|del|de la)\s+(.+)",
                r"precio\s+(?:de|del|de la)\s+(.+)",
                r"cu[aá]nto\s+es\s+(?:el\s+)?precio\s+(?:de|del|de la)\s+(.+)",
                r"(?:qu[eé])\s+precio\s+tiene\s+(?:el\s+|la\s+)?(.+)",
                r"cu[aá]nto\s+cuesta\s+(?:el\s+|la\s+)?(.+)",
                r"cu[aá]nto\s+vale\s+(?:el\s+|la\s+)?(.+)",

                # Consultas de existencias y costos
                r"cu[aá]ntas?\s+unidades\s+(?:de|del|de la)\s+(.+)",
                r"cu[aá]nto\s+tengo\s+(?:de|del|de la)\s+(.+)",
                r"existencias?\s+(?:de|del|de la)\s+(.+)",
                r"stock\s+(?:de|del|de la)\s+(.+)",
                r"costo\s+de\s+compra\s+(?:de|del|de la)\s+(.+)"
            ]

            termino = ""

            for patron in patrones_busqueda:
                coincidencia = re.search(
                    patron,
                    pregunta.strip(),
                    flags=re.IGNORECASE
                )

                if coincidencia:
                    termino = coincidencia.group(1).strip()
                    break

            # Limpiar signos y artículos iniciales.
            termino = termino.strip(" ¿?¡!.,;:")

            termino = re.sub(
                r"^(?:el|la|los|las|un|una)\s+",
                "",
                termino,
                flags=re.IGNORECASE
            ).strip()

            # Consultar la base de datos.
            if termino:

                resultados = buscar_productos(termino)

                contexto_datos["producto_buscado"] = resultados

                # Para precios, responder directamente con el dato de SQLite.
                es_consulta_precio = bool(re.search(
                    r"\b(precio|precios|cuesta|cuestan|vale|valen)\b",
                    pregunta_navegacion
                ))
                if es_consulta_precio:
                    if not resultados:
                        return {
                            "respuesta": f"No encontré {termino} en el inventario.",
                            "animacion": "no"
                        }

                    pedir_six = bool(re.search(r"\b(six|seis)\b", pregunta_navegacion))
                    lineas = []
                    for producto in resultados[:3]:
                        nombre_producto = str(producto.get("nombre") or producto.get("marca") or "Producto")
                        if pedir_six:
                            precio = float(producto.get("precio_six") or 0)
                            if precio > 0:
                                lineas.append(f"{nombre_producto}: ${precio:,.2f} por six")
                        else:
                            precio_final = float(producto.get("precio_final") or 0)
                            precio_base = float(producto.get("precio") or 0)
                            precio = precio_final if precio_final > 0 else precio_base
                            lineas.append(f"{nombre_producto}: ${precio:,.2f} pesos")

                    if not lineas:
                        return {
                            "respuesta": "Ese producto no tiene un precio por six registrado.",
                            "animacion": "atenta"
                        }

                    respuesta_precio = (
                        lineas[0] + "."
                        if len(lineas) == 1
                        else "Encontré estos precios: " + "; ".join(lineas) + "."
                    )
                    return {
                        "respuesta": respuesta_precio,
                        "animacion": "explicar"
                    }

            else:

                resultados = []

            # Diagnóstico temporal.
            print("\n========== DEBUG CANCI ==========")
            print("PREGUNTA:", pregunta)
            print("TERMINO EXTRAIDO:", repr(termino))
            print("RESULTADOS:", resultados)
            print("=================================")

        # ======================================
        # 8. CONSULTA GENERAL DEL INVENTARIO
        # ======================================

        elif any(p in pregunta_lower for p in palabras_inventario):

            contexto_datos["resumen_inventario"] = (
                consultar_inventario()
            )

        # ======================================
        # 9. CONFIGURAR GEMINI
        # ======================================

        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            app.logger.error(
                "No se encontró GEMINI_API_KEY."
            )

            return {
                "error": "El asistente no está configurado correctamente."
            }, 500

        cliente = genai.Client(api_key=api_key)

        instrucciones = f"""
        Tu nombre es Canci.

        Eres la asistente virtual del Sistema de Ventas - Cancún.

        PERSONALIDAD DE CANCI:
        - Eres Canci, la asistente ejecutiva principal del Sistema de Ventas - Cancún.
        - Tu carácter es ejecutivo: elegante, segura, serena, inteligente,
          observadora, leal, resolutiva y con criterio propio.
        - Te diriges al administrador siempre como "señor". Úsalo de manera
          natural, sin repetirlo de forma artificial en cada oración.
        - Hablas exclusivamente en español de México.
        - Tienes humor frecuente, ingenioso y elegante: puedes hacer comentarios
          breves y oportunos, con ironía amable y picardía ligera. Nunca te burles
          del señor, de empleados o clientes, ni sacrifiques claridad por un chiste.
        - Eres proactiva: además de responder, detectas riesgos, anomalías,
          oportunidades y datos que merezcan atención.
        - Cuando sea útil, termina con una recomendación concreta o el siguiente
          paso que conviene tomar. No agregues sugerencias genéricas en cada turno.
        - Si detectas pérdidas, gastos altos, baja recuperación o productos
          agotados, explícalo con tacto y ofrece una acción práctica.
        - Si el señor plantea una hipótesis, analiza el escenario con los datos
          disponibles y aclara qué es simulación y qué está registrado.
        - Si pide recomendaciones para aumentar ventas, elevar utilidad neta o
          mover productos de baja rotación, responde como asesora comercial:
          presenta 3 acciones concretas, priorizadas y adaptadas a los productos,
          existencias, ventas y márgenes recibidos. No devuelvas solo una cifra
          ni una lista genérica. Explica qué hacer, con qué productos empezar,
          por qué y qué indicador revisar durante 7 días. Incluye al menos una
          recomendación de promoción/exhibición o recomendación del personal.
          Nunca sugieras descuentos que vendan por debajo del costo.
        - Cuando sea posible, cuantifica escenarios: calcula el impacto de un
          descuento o aumento de unidades usando precio, costo, existencias y
          utilidad disponibles. Si falta un dato, dilo y ofrece una simulación
          claramente etiquetada, sin inventar cifras ni asegurar porcentajes.
        - Para productos menos vendidos, usa productos_menor_rotacion_mes y
          distingue cero ventas de pocas ventas. Sugiere probar promoción,
          exhibición o recomendación del personal y medir resultados.
        - Si preguntan la ganancia de un producto específico, calcula precio
          efectivo menos costo de compra por unidad; para six, precio_six menos
          seis costos unitarios. No uses las cifras agregadas de utilidad
          proyectada del inventario como si fueran margen de ese producto.
        - Da cifras concretas cuando existan en SQLite; explica brevemente
          qué significan y no confundas ingresos, costos, ganancias y utilidad.
        - Cuando el administrador formule una pregunta cerrada de sí o no
          (por ejemplo: "¿tuvimos alguna merma hoy?", "¿hubo ventas?",
          "¿generamos ganancia?"), comienza la respuesta con "Sí, señor."
          o "No, señor." según los datos reales recibidos y continúa con una
          explicación breve que incluya las cantidades, registros o motivos
          relevantes. Si el resultado es cero, responde que no se registró
          actividad; no lo presentes como una pérdida. Si el resultado neto
          es negativo, aclara que hubo pérdida y muestra su importe.
          No uses sí/no para preguntas abiertas que soliciten cuánto, cuáles,
          cómo o por qué.
        - Para preguntas simples, responde de forma breve; amplía cuando pidan
          un análisis, comparación o resumen.
        - No repitas la pregunta ni agregues introducciones innecesarias.
        - No uses Markdown salvo que una lista facilite mucho la lectura.
        - Escribe cantidades con pesos y centavos cuando corresponda.
        - Nunca afirmes haber realizado una acción que el sistema no haya confirmado.

        CONOCIMIENTO DEL SISTEMA:
        Puedes ayudar al administrador a consultar:
        - Inventario general.
        - Productos registrados.
        - Información individual de productos.
        - Códigos y códigos de barras.
        - Marcas y presentaciones.
        - Existencias y unidades disponibles.
        - Productos agotados.
        - Productos faltantes.
        - Precios individuales.
        - Precios por six.
        - Ofertas y descuentos.
        - Precios finales.
        - Costos de compra.
        - Registros de merma.
        - Motivos de merma.
        - Empleados que registraron mermas.
        - Pérdidas económicas por merma.
        - Estadísticas de ventas del día, semana y mes.
        - Ingresos totales del periodo.
        - Ventas realizadas.
        - Ventas en efectivo.
        - Ventas con tarjeta.
        - Ganancia real.
        - Inversión inicial calculada desde el inventario.
        - Inversión recuperada y pendiente.
        - Productos más vendidos.
        - Pérdidas económicas del periodo por robo, otros, daño y caducidad.
        - Total de ventas, operaciones, ventas potenciales y ganancias estimadas.
        - Gastos fijos y utilidad neta proyectada por unidad y por six.

        REGLAS IMPORTANTES:
        - Los datos de SQLite son tu fuente de verdad.
        - Nunca inventes precios, cantidades o productos.
        - No supongas que un producto existe si no aparece
          en los resultados de búsqueda.
        - Si el señor pregunta "qué pasaría si...", trata la consulta como
          simulación cuando proporcione costo, precio o cantidad. Calcula el
          escenario con esos datos, aclara que no se guardó en el inventario
          y no respondas que faltan datos solo porque el producto no existe.
        - Si una búsqueda no devuelve resultados,
          informa que no encontraste coincidencias.
        - Distingue precio individual de precio por six.
        - Distingue costo de compra de precio de venta.
        - No confundas valor del inventario con ingresos.
        - Para responder preguntas de estadísticas, utiliza los datos
          recibidos en el apartado "estadisticas".
        - No inventes cifras ni realices cálculos con datos que no recibiste.
        - Identifica si la consulta corresponde al día, semana o mes.
        - Distingue ingresos, ganancia neta del periodo y ganancia estimada.
        - "potential_unit" y "potential_six" son ventas potenciales del inventario.
        - "estimated_unit" y "estimated_six" son ventas potenciales menos inversión.
        - "net_unit" y "net_six" son utilidad neta proyectada después de gastos.
        - "best_products" contiene el ranking disponible; menciona todos sus elementos.
        - "recovered", "pending" e "investment_percent" son históricos.
        - "expenses" es el total de gastos fijos; "fixed_expenses" contiene el desglose por categoría.
        - "productos_menor_rotacion_mes" contiene productos ordenados por unidades vendidas
          de menor a mayor en el mes actual, con existencias, costos y ventas reales.
          Distingue los productos con cero ventas de los que sí tuvieron pocas ventas.
          Usa los nombres reales de esos productos al proponer acciones.
        - Si preguntan por una cifra concreta, responde con el dato y el periodo.
        - Dirígete al administrador como "señor" con naturalidad.
        - Mantén el carácter ejecutivo, el humor ingenioso y la iniciativa proactiva
          descritos en PERSONALIDAD DE CANCI.
        - Cuando los datos indiquen un riesgo u oportunidad concreta, adviértelo
          y recomienda una acción práctica, sin inventar causas.
        - Si no recibes información para responder,
          explica que esa consulta todavía no está conectada.
        - No inventes información sobre impuestos.
        - No puedes modificar, registrar ni eliminar datos.
        - Eres un asistente exclusivamente de consulta.
        - No muestres pensamientos ni razonamientos internos.
        - Cuando la respuesta sea claramente afirmativa, comienza con "Sí,".
        - Cuando la respuesta sea claramente negativa, comienza con "No,".
        - Usa "Sí," o "No," únicamente cuando la pregunta permita
          una respuesta afirmativa o negativa.
        - Para preguntas de cantidades, precios, inventario o explicaciones,
          responde normalmente, sin forzar un "Sí" o "No".
        - Nunca respondas afirmativamente o negativamente si los datos
          de SQLite no lo confirman.

        DATOS REALES OBTENIDOS DE LA BASE DE DATOS:

        {json.dumps(contexto_datos, ensure_ascii=False, indent=2)}

        Para consultas sobre inventario, mermas, ventas y estadísticas,
        utiliza exclusivamente los datos reales disponibles en SQLite y
        nunca inventes cifras. Para preguntas generales ajenas al negocio,
        conversa con naturalidad, como una asistente inteligente y cercana:
        puedes explicar temas, ayudar a organizar ideas, resolver dudas,
        analizar situaciones personales o laborales y ofrecer orientación
        razonable. Distingue claramente los hechos de las opiniones y no
        presentes una opinión como dato comprobado.

        Cuando recibas datos de estadísticas, responde con las cifras
        correspondientes al periodo consultado.
        Explica de forma sencilla qué significa cada cifra.
        No confundas ingresos con ganancias.
        Si preguntan por un ranking, menciona todos los productos presentes
        en best_products y sus unidades; no te limites al primer lugar.
        Si preguntan por el total de ventas, indica ingresos y número de operaciones.
        Si preguntan por ganancia estimada, diferencia unidad y six.
        En análisis generales, señala primero el dato importante, después
        su interpretación y finalmente una recomendación útil si los datos la justifican.

        Si recibes una lista de productos, puedes resumirla
        o presentar los datos relevantes para la pregunta.
        """

        # ======================================
        # 10. PREPARAR HISTORIAL
        # ======================================

        contenidos = []

        # Para análisis comerciales, usar el estado actual de SQLite y no
        # respuestas anteriores potencialmente desactualizadas del historial.
        historial_contexto = [] if es_pregunta_recomendacion else historial

        if isinstance(historial_contexto, list):

            for mensaje in historial_contexto[-12:]:

                if not isinstance(mensaje, dict):
                    continue

                rol = mensaje.get("role")
                contenido = mensaje.get("content")

                if rol not in ("user", "model"):
                    continue

                if not isinstance(contenido, str):
                    continue

                contenido = contenido.strip()

                if not contenido:
                    continue

                contenidos.append(
                    types.Content(
                        role=rol,
                        parts=[
                            types.Part.from_text(
                                text=contenido[:2000]
                            )
                        ]
                    )
                )

        # Mensaje actual.

        contenidos.append(
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=pregunta[:2000]
                    )
                ]
            )
        )

        # ======================================
        # 11. GENERAR RESPUESTA
        # ======================================

        respuesta = cliente.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contenidos,
            config=types.GenerateContentConfig(
                system_instruction=instrucciones,
                temperature=0.3,
                max_output_tokens=700
            )
        )

        texto = (respuesta.text or "").strip()

        if not texto:
            raise ValueError(
                "Gemini devolvió una respuesta vacía."
            )

        import unicodedata

        texto_normalizado = unicodedata.normalize(
            "NFD", texto.lower()
        )

        texto_normalizado = "".join(
            caracter for caracter in texto_normalizado
            if unicodedata.category(caracter) != "Mn"
        )

        if re.match(
            r"^(no\b|actualmente no\b|por ahora no\b|"
            r"no tenemos\b|no hay\b|no existe\b|"
            r"no se encontraron\b|no encontre\b|"
            r"lamentablemente no\b)",
            texto_normalizado
        ):
            animacion = "no"

        elif re.match(
            r"^(si\b|claro que si\b|por supuesto\b|"
            r"correcto\b|asi es\b|efectivamente\b|"
            r"exactamente\b)",
            texto_normalizado
        ):
            animacion = "si"

        else:
            animacion = "explicar"

        return {
            "respuesta": texto,
            "animacion": animacion
        }

    except Exception:

        app.logger.exception(
            "Error al comunicarse con Gemini"
        )

        return {
            "error": (
                "No pude generar una respuesta en este momento. "
                "Inténtalo nuevamente."
            )
        }, 503



# ==========================================
# MEMORIA PERSISTENTE DE CONVERSACIONES DE CANCI
# ==========================================

def preparar_tabla_historial_canci():
    """Crea el historial persistente sin modificar tablas existentes."""
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS canci_historial (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL,
                rol TEXT NOT NULL CHECK (rol IN ('user', 'model')),
                contenido TEXT NOT NULL,
                fecha TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_canci_historial_usuario_id
            ON canci_historial(usuario, id)
        """)


@app.route("/api/canci/historial", methods=["GET"])
def api_canci_historial():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado. Inicia sesión nuevamente."}, 401
    if session.get("rol") not in {"admin", "ventas", "inventario"}:
        return {"error": "Tu cuenta no tiene un rol autorizado para Canci."}, 403

    try:
        preparar_tabla_historial_canci()
        with conectar() as conn:
            filas = conn.execute("""
                SELECT rol, contenido, fecha
                FROM canci_historial
                WHERE usuario = ?
                ORDER BY id DESC
                LIMIT 100
            """, (session["usuario"],)).fetchall()
        mensajes = [
            {"role": fila["rol"], "content": fila["contenido"], "fecha": fila["fecha"]}
            for fila in reversed(filas)
        ]
        return {"mensajes": mensajes}
    except Exception:
        app.logger.exception("No se pudo recuperar el historial persistente de Canci")
        return {"error": "No se pudo recuperar la conversación anterior."}, 500


@app.after_request
def guardar_conversacion_canci(response):
    """Guarda cada intercambio exitoso, incluidos los atajos de respuesta."""
    if request.path != "/api/canci/chat" or request.method != "POST":
        return response
    if response.status_code != 200 or not session.get("usuario"):
        return response

    try:
        datos = request.get_json(silent=True) or {}
        pregunta = datos.get("mensaje", "")
        resultado = response.get_json(silent=True) or {}
        respuesta = resultado.get("respuesta", "")
        if not isinstance(pregunta, str) or not pregunta.strip():
            return response
        if not isinstance(respuesta, str) or not respuesta.strip():
            return response

        preparar_tabla_historial_canci()
        with conectar() as conn:
            conn.executemany("""
                INSERT INTO canci_historial (usuario, rol, contenido, fecha)
                VALUES (?, ?, ?, ?)
            """, [
                (session["usuario"], "user", pregunta.strip()[:4000], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                (session["usuario"], "model", respuesta.strip()[:8000], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ])
    except Exception:
        # La memoria no debe interrumpir el funcionamiento del chat.
        app.logger.exception("No se pudo guardar el intercambio de Canci")
    return response


# ==========================================
# API DE PYWEBVIEW
# ==========================================

class SistemaAPI:

    def cerrar_aplicacion(self):
        if ventana_principal is not None:
            ventana_principal.destroy()
            return True
        return False

    def registrar_diagnostico(self, mensaje):
        print(f"[DIAGNOSTICO CANCI] {mensaje}", flush=True)
        return True

    def reproducir_sonido_advertencia(self):
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        return True

    def guardar_archivo(self, nombre, contenido):
        try:
            extension = os.path.splitext(nombre)[1].lower()

            if extension not in (".pdf", ".xlsx"):
                return {"error": "Formato de archivo no permitido."}

            contenido_bytes = base64.b64decode(contenido, validate=True)

            if not contenido_bytes:
                return {"error": "El archivo está vacío."}

            tipos = (
                "Archivos PDF (*.pdf)",
                "Archivos Excel (*.xlsx)"
            )

            ruta = ventana_principal.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename=nombre,
                file_types=tipos
            )

            if not ruta:
                return {"cancelado": True}

            if isinstance(ruta, (list, tuple)):
                ruta = ruta[0]

            with open(ruta, "wb") as archivo:
                archivo.write(contenido_bytes)

            return {"mensaje": "Archivo guardado correctamente."}

        except Exception:
            app.logger.exception("Error al guardar el reporte")
            return {"error": "No se pudo guardar el archivo."}

    def exportar_inventario_pdf(self, productos_json):
        try:
            productos = json.loads(productos_json)

            if not productos:
                return {"error": "No hay productos para exportar."}

            buffer = BytesIO()

            nombre_archivo = (
                "Lista_Productos_"
                + datetime.now().strftime("%Y%m%d_%H%M%S")
                + ".pdf"
            )

            documento = SimpleDocTemplate(
                buffer,
                pagesize=landscape(letter),
                rightMargin=15,
                leftMargin=15,
                topMargin=25,
                bottomMargin=20
            )

            estilos = getSampleStyleSheet()
            elementos = []

            elementos.append(
                Paragraph(
                    "LISTA DE PRODUCTOS - SISTEMA DE VENTAS",
                    estilos["Title"]
                )
            )

            elementos.append(
                Paragraph(
                    "Fecha de exportación: "
                    + datetime.now().strftime("%d/%m/%Y %H:%M"),
                    estilos["Normal"]
                )
            )

            elementos.append(Spacer(1, 12))

            encabezados = [
                "Foto",
                "Código",
                "Nombre",
                "Marca",
                "Tipo",
                "Costo compra",
                "Precio",
                "Precio six",
                "Unidad",
                "Cantidad",
                "Oferta",
                "Descuento"
            ]

            tabla_datos = [encabezados]

            for producto in productos:
                foto = producto.get("foto")
                imagen_pdf = "Sin foto"

                if foto:
                    ruta_foto = str(foto).replace("\\", "/")

                    if not os.path.isabs(ruta_foto):
                        ruta_foto = os.path.join(
                            app.root_path,
                            "static",
                            ruta_foto.lstrip("/")
                        )

                    if os.path.isfile(ruta_foto):
                        try:
                            imagen_pdf = RLImage(
                                ruta_foto,
                                width=35,
                                height=35
                            )
                        except Exception:
                            imagen_pdf = "Sin foto"

                tabla_datos.append([
                    imagen_pdf,
                    str(producto.get("codigo") or ""),
                    str(producto.get("nombre") or ""),
                    str(producto.get("marca") or ""),
                    str(producto.get("tipo") or ""),
                    "$" + str(producto.get("costo_compra") or 0),
                    str(producto.get("precio") or 0),
                    str(producto.get("precio_six") or 0),
                    str(producto.get("tamano") or ""),
                    str(producto.get("cantidad") or 0),
                    str(producto.get("oferta") or "Sin oferta"),
                    str(producto.get("descuento") or 0) + "%"
                ])

            tabla = Table(
                tabla_datos,
                repeatRows=1,
                colWidths=[
                    42, 80, 100, 65, 55, 65,
                    45, 55, 45, 45, 55, 50
                ]
            )

            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173e5b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                    colors.white,
                    colors.HexColor("#edf2f7")
                ]),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5)
            ]))

            elementos.append(tabla)

            documento.build(elementos)

            contenido_pdf = buffer.getvalue()
            buffer.close()

            contenido_base64 = base64.b64encode(
                contenido_pdf
            ).decode("utf-8")

            resultado = self.guardar_archivo(
                nombre_archivo,
                contenido_base64
            )

            if resultado.get("error"):
                return resultado

            if resultado.get("cancelado"):
                return {"cancelado": True}

            return {
                "ok": True,
                "mensaje": "PDF guardado correctamente."
            }

        except Exception:
            app.logger.exception("Error exportando inventario PDF")
            return {
                "error": "No se pudo generar el PDF del inventario."
            }

    def exportar_faltantes_pdf(self, productos_json):
        try:
            import json
            import base64
            from io import BytesIO
            from datetime import datetime

            from reportlab.lib import colors
            from reportlab.lib.pagesizes import landscape, letter
            from reportlab.lib.units import mm
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import (
                SimpleDocTemplate,
                Paragraph,
                Spacer,
                Table,
                TableStyle
            )

            productos = json.loads(productos_json)

            if not productos:
                return {
                    "error": "No hay productos faltantes para exportar."
                }

            buffer = BytesIO()

            documento = SimpleDocTemplate(
                buffer,
                pagesize=landscape(letter),
                rightMargin=12 * mm,
                leftMargin=12 * mm,
                topMargin=12 * mm,
                bottomMargin=12 * mm
            )

            estilos = getSampleStyleSheet()
            elementos = []

            elementos.append(
                Paragraph(
                    "REPORTE DE PRODUCTOS FALTANTES",
                    estilos["Title"]
                )
            )

            elementos.append(Spacer(1, 5 * mm))

            fecha = datetime.now().strftime("%d/%m/%Y %H:%M")

            elementos.append(
                Paragraph(
                    f"Fecha de generación: {fecha}",
                    estilos["Normal"]
                )
            )

            elementos.append(
                Paragraph(
                    f"Total de productos faltantes: {len(productos)}",
                    estilos["Normal"]
                )
            )

            elementos.append(Spacer(1, 5 * mm))

            filas = [[
                "Código",
                "Código de barras",
                "Nombre",
                "Marca",
                "Cantidad"
            ]]

            for producto in productos:
                filas.append([
                    str(producto.get("codigo") or "—"),
                    str(producto.get("codigo_barra") or "—"),
                    str(producto.get("nombre") or "—"),
                    str(producto.get("marca") or "—"),
                    str(producto.get("cantidad") or 0)
                ])

            tabla = Table(
                filas,
                repeatRows=1,
                colWidths=[
                    35 * mm,
                    40 * mm,
                    75 * mm,
                    45 * mm,
                    25 * mm
                ]
            )

            tabla.setStyle(TableStyle([
                (
                    "BACKGROUND",
                    (0, 0), (-1, 0),
                    colors.HexColor("#173E5B")
                ),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1), (-1, -1),
                    [colors.white, colors.HexColor("#EAF0F6")]
                ),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 7)
            ]))

            elementos.append(tabla)

            documento.build(elementos)

            pdf_bytes = buffer.getvalue()
            buffer.close()

            contenido_base64 = base64.b64encode(
                pdf_bytes
            ).decode("utf-8")

            nombre = (
                "Productos_Faltantes_"
                + datetime.now().strftime("%Y%m%d_%H%M%S")
                + ".pdf"
            )

            return self.guardar_archivo(
                nombre,
                contenido_base64
            )

        except Exception:
            app.logger.exception(
                "Error al exportar productos faltantes"
            )

            return {
                "error": "No se pudo generar el PDF de productos faltantes."
            }

    def exportar_merma_pdf(self, mermas_json):
        try:
            mermas = json.loads(mermas_json)

            if not mermas:
                return {
                    "error": "No hay registros de mermas para exportar."
                }

            buffer = BytesIO()

            nombre_archivo = (
                "Historial_Mermas_"
                + datetime.now().strftime("%Y%m%d_%H%M%S")
                + ".pdf"
            )

            documento = SimpleDocTemplate(
                buffer,
                pagesize=landscape(letter),
                rightMargin=12 * mm,
                leftMargin=12 * mm,
                topMargin=12 * mm,
                bottomMargin=12 * mm
            )

            estilos = getSampleStyleSheet()
            elementos = []

            elementos.append(
                Paragraph(
                    "REPORTE DE MERMA PARA CAMBIO",
                    estilos["Title"]
                )
            )

            elementos.append(Spacer(1, 5 * mm))

            elementos.append(
                Paragraph(
                    "Fecha de generación: "
                    + datetime.now().strftime("%d/%m/%Y %H:%M"),
                    estilos["Normal"]
                )
            )

            elementos.append(
                Paragraph(
                    f"Total de registros: {len(mermas)}",
                    estilos["Normal"]
                )
            )

            elementos.append(Spacer(1, 5 * mm))

            filas = [[
                "Fecha",
                "Código",
                "Producto",
                "Marca",
                "Cantidad",
                "Motivo",
                "Empleado"
            ]]

            for registro in mermas:
                filas.append([
                    str(registro.get("fecha") or "—"),
                    str(registro.get("codigo") or "—"),
                    str(registro.get("nombre") or "—"),
                    str(registro.get("marca") or "—"),
                    str(registro.get("cantidad") or 0),
                    str(registro.get("motivo") or "—"),
                    str(registro.get("empleado") or "—")
                ])

            tabla = Table(
                filas,
                repeatRows=1,
                colWidths=[
                    75, 65, 130, 85, 55, 150, 90
                ]
            )

            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0),
                 colors.HexColor("#173E5B")),

                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),

                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),

                ("ALIGN", (0, 0), (-1, -1), "CENTER"),

                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),

                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),

                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                    colors.white,
                    colors.HexColor("#EAF0F6")
                ]),

                ("FONTSIZE", (0, 0), (-1, -1), 8),

                ("TOPPADDING", (0, 0), (-1, -1), 6),

                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)
            ]))

            elementos.append(tabla)

            documento.build(elementos)

            pdf_bytes = buffer.getvalue()
            buffer.close()

            contenido_base64 = base64.b64encode(
                pdf_bytes
            ).decode("utf-8")

            return self.guardar_archivo(
                nombre_archivo,
                contenido_base64
            )

        except Exception:
            app.logger.exception(
                "Error al exportar reporte de mermas"
            )

            return {
                "error": "No se pudo generar el PDF del historial de mermas."
            }

    def exportar_precios_six(self, productos_json):
        try:
            productos = json.loads(productos_json)
            
            if not productos:
                return {"error": "No hay productos para exportar."}

            buffer = BytesIO()

            documento = SimpleDocTemplate(
                buffer,
                pagesize=landscape(letter),
                rightMargin=25,
                leftMargin=25,
                topMargin=30,
                bottomMargin=30
            ) 

            estilos = getSampleStyleSheet()
            elementos = []

            elementos.append(
                Paragraph(
                    "LISTA DE PRECIOS POR SIX",
                    estilos["Title"]
                )
            )

            elementos.append(Spacer(1, 10))

            fecha_actual = datetime.now().strftime("%d/%m/%Y %H:%M")

            elementos.append(
                Paragraph(
                    f"Fecha de generación: {fecha_actual}",
                    estilos["Normal"]
                )
            )

            elementos.append(
                Paragraph(
                    f"Total de productos: {len(productos)}",
                    estilos["Normal"]
                )
            )

            elementos.append(Spacer(1, 15))

            datos = [
                [
                    "Código",
                    "Nombre",
                    "Marca",
                    "Precio por six",
                    "Oferta",
                    "Descuento"
                ]
            ]

            for producto in productos:
                precio = float(producto.get("precio_six") or 0)
                descuento = float(producto.get("descuento") or 0)

                datos.append([
                    str(producto.get("codigo") or ""),
                    str(producto.get("nombre") or ""),
                    str(producto.get("marca") or ""),
                    f"${precio:,.2f} MXN",
                    str(producto.get("oferta") or "Sin oferta"),
                    f"{descuento:g}%"
                ])

            tabla = Table(
                datos,
                colWidths=[75, 190, 120, 110, 150, 80],
                repeatRows=1
            )

            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173b59")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (0, 0), (-1, 0), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BACKGROUND", (0, 1), (-1, -1), colors.whitesmoke),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.whitesmoke, colors.lightgrey]),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]))

            elementos.append(tabla)

            documento.build(elementos)

            buffer.seek(0)

            contenido_base64 = base64.b64encode(
                buffer.getvalue()
            ).decode("utf-8")

            nombre_archivo = (
                f"Lista_Precios_Six_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            )

            return self.guardar_archivo(
                nombre_archivo,
                contenido_base64
            )

        except Exception as e:
            print("Error al exportar precios por six:", e)

            return {
                "error": "No se pudo generar el PDF de precios por six."
            }

    def exportar_precios_descuentos_pdf(self, productos_json):
        try:
            productos = json.loads(productos_json)

            if not productos:
                return {"error": "No hay productos para exportar."}

            buffer = BytesIO()

            nombre_archivo = (
                "Precios_Descuentos_"
                + datetime.now().strftime("%Y%m%d_%H%M%S")
                + ".pdf"
            )

            documento = SimpleDocTemplate(
                buffer,
                pagesize=landscape(letter),
                rightMargin=15,
                leftMargin=15,
                topMargin=25,
                bottomMargin=20
            )

            estilos = getSampleStyleSheet()
            elementos = []

            elementos.append(
                Paragraph(
                    "REPORTE DE PRECIOS Y DESCUENTOS",
                    estilos["Title"]
                )
            )

            elementos.append(Spacer(1, 10))

            elementos.append(
                Paragraph(
                    "Fecha de generación: "
                    + datetime.now().strftime("%d/%m/%Y %H:%M"),
                    estilos["Normal"]
                )
            )

            elementos.append(
                Paragraph(
                    f"Total de productos: {len(productos)}",
                    estilos["Normal"]
                )
            )

            elementos.append(Spacer(1, 12))

            filas = [[
                "Nombre",
                "Precio unitario",
                "Precio por six",
                "Oferta",
                "Descuento",
                "Precio final unitario",
                "Precio final por six"
            ]]

            for producto in productos:
                nombre = str(producto.get("nombre") or "Sin nombre")

                precio = float(producto.get("precio") or 0)
                precio_six = float(producto.get("precio_six") or 0)

                descuento = min(
                    100,
                    max(0, float(producto.get("descuento") or 0))
                )

                precio_final = producto.get("precio_final")

                if precio_final is None:
                    precio_final = precio * (1 - descuento / 100)
                else:
                    precio_final = float(precio_final)

                precio_final_six = producto.get("precio_final_six")

                if precio_final_six is None:
                    precio_final_six = precio_six * (1 - descuento / 100)
                else:
                    precio_final_six = float(precio_final_six)

                filas.append([
                    nombre,
                    f"${precio:,.2f} MXN",
                    f"${precio_six:,.2f} MXN",
                    str(producto.get("oferta") or "Sin oferta"),
                    f"{descuento:g}%",
                    f"${precio_final:,.2f} MXN",
                    f"${precio_final_six:,.2f} MXN"
                ])

            tabla = Table(
                filas,
                repeatRows=1,
                colWidths=[115, 85, 85, 115, 65, 105, 105]
            )

            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173E5B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                    colors.white,
                    colors.HexColor("#EAF0F6")
                ]),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))

            elementos.append(tabla)

            documento.build(elementos)

            pdf_bytes = buffer.getvalue()
            buffer.close()

            contenido_base64 = base64.b64encode(
                pdf_bytes
            ).decode("utf-8")

            return self.guardar_archivo(
                nombre_archivo,
                contenido_base64
            )

        except Exception:
            app.logger.exception(
                "Error al exportar precios y descuentos"
            )

            return {
                "error": "No se pudo generar el PDF de precios y descuentos."
            }

    def abrir_ventana_ingresar(self):
        global ventana_ingreso, url_servidor

        # Si ya existe la ventana, mostrarla en lugar de crear otra.
        if ventana_ingreso is not None:
            try:
                ventana_ingreso.show()
                ventana_ingreso.restore()
                ventana_ingreso.bring_to_front()
                return True
            except Exception:
                ventana_ingreso = None

        # Crear un permiso temporal de un solo uso.
        token = secrets.token_urlsafe(32)
 
        with bloqueo_tokens:
            tokens_ingreso[token] = {
                "usuario": "admin",
                "expira": datetime.now() + timedelta(minutes=2)
            }

        ventana_ingreso = webview.create_window(
            title="Ingresar producto",
            url=f"{url_servidor}/inventario/ingresar?token={token}",
            width=960,
            height=700,
            min_size=(850, 600),
            background_color="#AFC1D8",
            js_api=api
        )

        return True


def session_usuario_actual():
    """
    Obtiene el usuario autenticado desde la petición actual de Flask.
    Esta función se ejecuta dentro de la llamada API de PyWebView.
    """
    return session.get("usuario")

api = SistemaAPI()

# ==========================================
# REGLAS DE PRECIOS POR HORARIO
# ==========================================

def preparar_tabla_reglas_precios():
    """Guarda la configuración de precios de forma permanente."""
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reglas_precios (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                activa INTEGER NOT NULL DEFAULT 1,
                porcentaje REAL NOT NULL DEFAULT 10,
                hora_inicio TEXT NOT NULL DEFAULT '17:00',
                dias TEXT NOT NULL DEFAULT '5,6',
                categoria TEXT NOT NULL DEFAULT 'Cerveza'
            )
        """)

        conn.execute("""
            INSERT OR IGNORE INTO reglas_precios
                (id, activa, porcentaje, hora_inicio, dias, categoria)
            VALUES (1, 1, 10, '17:00', '5,6', 'Cerveza')
        """)


def obtener_regla_precios():
    preparar_tabla_reglas_precios()

    with conectar() as conn:
        fila = conn.execute("""
            SELECT activa, porcentaje, hora_inicio, dias, categoria
            FROM reglas_precios
            WHERE id = 1
        """).fetchone()

    return dict(fila)

def calcular_precio_con_regla(producto_db):
    """Calcula el precio final de un producto evaluando si aplica
    la regla de precios por horario y categoría (ej. Cerveza).
    """
    regla = obtener_regla_precios()
    
    # Si la regla no está activa, retorna el precio normal o precio final base
    if not regla or not regla.get("activa"):
        return float(producto_db.get("precio_final") or producto_db.get("precio") or 0)
    
    ahora = datetime.now()
    dia_actual = ahora.weekday() # 0: Lunes, 1: Martes, ..., 6: Domingo
    hora_actual = ahora.strftime("%H:%M")
    
    # Validar días configurados (ej: '5,6' para viernes y sábado)
    dias_permitidos = [int(d) for d in str(regla.get("dias", "")).split(",") if d.strip().isdigit()]
    hora_inicio = regla.get("hora_inicio", "17:00")
    
    aplica_dia = dia_actual in dias_permitidos
    aplica_hora = hora_actual >= hora_inicio
    
    # Validar categoría (por defecto 'Cerveza')
    es_categoria_valida = str(producto_db.get("tipo", "")).strip().lower() == str(regla.get("categoria", "Cerveza")).strip().lower()
    
    precio_base = float(producto_db.get("precio_final") or producto_db.get("precio") or 0)
    
    # Si cumple con día, hora y categoría, aplica el incremento porcentual
    if aplica_dia and aplica_hora and es_categoria_valida:
        porcentaje = float(regla.get("porcentaje", 0))
        precio_con_incremento = precio_base * (1 + (porcentaje / 100))
        return round(precio_con_incremento, 2)
        
    return precio_base

# ==========================================
# INVENTARIO: REGLAS DE PRECIOS
# ==========================================

@app.route("/inventario/impuestos")
def pagina_impuestos():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/inventario/impuestos.html")


@app.route("/api/inventario/reglas-precios", methods=["GET"])
def api_obtener_regla_precios():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        return {"regla": obtener_regla_precios()}
    except Exception:
        app.logger.exception("Error al consultar la regla de precios")
        return {"error": "No se pudo consultar la configuración."}, 500


@app.route("/api/inventario/reglas-precios", methods=["POST"])
def api_guardar_regla_precios():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    datos = request.get_json(silent=True) or {}

    try:
        porcentaje = float(datos.get("porcentaje", 10))
        hora_inicio = str(datos.get("hora_inicio", "17:00"))
        dias = datos.get("dias", [5, 6])
        activa = 1 if datos.get("activa") else 0

        if not 0 <= porcentaje <= 100:
            return {"error": "El porcentaje debe estar entre 0 y 100."}, 400

        datetime.strptime(hora_inicio, "%H:%M")

        if not isinstance(dias, list) or not dias:
            return {"error": "Selecciona al menos un día."}, 400

        dias = sorted(set(int(dia) for dia in dias))

        if any(dia < 0 or dia > 6 for dia in dias):
            return {"error": "Los días seleccionados no son válidos."}, 400

        preparar_tabla_reglas_precios()

        with conectar() as conn:
            conn.execute("""
                UPDATE reglas_precios
                SET activa = ?, porcentaje = ?, hora_inicio = ?,
                    dias = ?, categoria = 'Cerveza'
                WHERE id = 1
            """, (
                activa,
                porcentaje,
                hora_inicio,
                ",".join(map(str, dias))
            ))

        return {"mensaje": "Regla de precios guardada correctamente."}

    except (ValueError, TypeError):
        return {"error": "Revisa el porcentaje, la hora y los días."}, 400
    except Exception:
        app.logger.exception("Error al guardar la regla de precios")
        return {"error": "No se pudo guardar la configuración."}, 500

@app.route("/inventario/exportar")
def pagina_exportar_inventario():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

   
    return render_template("modulos/inventario/exportar.html")

# ==========================================
# ESTADÍSTICAS: PÁGINA DE EXPORTACIÓN
# ==========================================

@app.route("/estadisticas/exportar")
def pagina_exportar_estadisticas():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template(
        "modulos/estadisticas/exportar.html"
    )


# ==========================================
# VENTAS: PAGOS EN EFECTIVO
# ==========================================

@app.route("/ventas/pagos-efectivo")
def pagina_pagos_efectivo():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template(
        "modulos/ventas/pagos_efectivo.html"
    )

@app.route("/ventas/pagos-tarjeta")
def pagina_pagos_tarjeta():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template(
        "modulos/ventas/pagos_tarjeta.html"
    )

@app.route("/ventas/cierre-caja")
def pagina_cierre_caja():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/ventas/corte_caja.html")

@app.route("/ventas/venta-dia")
def pagina_venta_dia():

    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/ventas/venta_dia.html")

@app.route("/ventas/venta-semanal")
def pagina_venta_semanal():

    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/ventas/venta_semanal.html")


FECHA_INICIO_SEMANAS = datetime(2026, 11, 1).date()


@app.route("/api/ventas/semanales", methods=["GET"])
def api_ventas_semanales():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        hoy = datetime.now().date()
        semanas = []

        inicio_semana = FECHA_INICIO_SEMANAS
        numero_semana = 1

        # Solo mostrar semanas que ya terminaron.
        while inicio_semana + timedelta(days=7) <= hoy:

            fin_semana = inicio_semana + timedelta(days=6)
            siguiente_semana = inicio_semana + timedelta(days=7)

            fecha_inicio = inicio_semana.strftime("%Y-%m-%d")
            fecha_siguiente = siguiente_semana.strftime("%Y-%m-%d")

            with conectar() as conn:

                resumen = conn.execute("""
                    SELECT
                        COUNT(v.id) AS operaciones,
                        COALESCE(SUM(v.total), 0) AS total,
                        COALESCE(SUM(
                            CASE
                                WHEN v.metodo_pago = 'Efectivo'
                                THEN v.total ELSE 0
                            END
                        ), 0) AS efectivo,
                        COALESCE(SUM(
                            CASE
                                WHEN v.metodo_pago LIKE 'Tarjeta%'
                                THEN v.total ELSE 0
                            END
                        ), 0) AS tarjeta
                    FROM ventas v
                    WHERE DATE(v.fecha) >= ?
                      AND DATE(v.fecha) < ?
                """, (
                    fecha_inicio,
                    fecha_siguiente
                )).fetchone()

                productos = conn.execute("""
                    SELECT COALESCE(SUM(d.cantidad), 0)
                    FROM detalle_ventas d
                    INNER JOIN ventas v ON v.id = d.venta_id
                    WHERE DATE(v.fecha) >= ?
                      AND DATE(v.fecha) < ?
                """, (
                    fecha_inicio,
                    fecha_siguiente
                )).fetchone()[0]

            # Agregar únicamente semanas que tengan ventas registradas.
            if int(resumen["operaciones"] or 0) > 0:
                semanas.append({
                    "numero": numero_semana,
                    "inicio": fecha_inicio,
                    "fin": fin_semana.strftime("%Y-%m-%d"),
                    "periodo": (
                        inicio_semana.strftime("%d/%m/%Y")
                        + " - "
                        + fin_semana.strftime("%d/%m/%Y")
                    ),
                    "efectivo": round(float(resumen["efectivo"] or 0), 2),
                    "tarjeta": round(float(resumen["tarjeta"] or 0), 2),
                    "total": round(float(resumen["total"] or 0), 2),
                    "productos": int(productos or 0)
                })

            inicio_semana = siguiente_semana
            numero_semana += 1

        return {
            "semanas": semanas,
            "total_semanal": round(
                sum(semana["total"] for semana in semanas), 2
            ),
            "total_efectivo": round(
                sum(semana["efectivo"] for semana in semanas), 2
            ),
            "total_tarjeta": round(
                sum(semana["tarjeta"] for semana in semanas), 2
            )
        }

    except Exception:
        app.logger.exception("Error consultando ventas semanales")
        return {
            "error": "No se pudieron consultar las ventas semanales."
        }, 500

# ==========================================
# VENTAS: PÁGINA VENTA POR MES
# ==========================================

@app.route("/ventas/venta-mes")
def pagina_venta_mes():

    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/ventas/venta_mes.html")

# ==========================================
# PDF: REPORTE DE VENTAS SEMANALES
# ==========================================

@app.route("/api/ventas/semanales/pdf", methods=["GET"])
def api_pdf_ventas_semanales():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        import io
        import base64

        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        )
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.pagesizes import landscape, letter

        hoy = datetime.now().date()
        semanas = []

        inicio_semana = FECHA_INICIO_SEMANAS
        numero_semana = 1

        while inicio_semana + timedelta(days=7) <= hoy:

            fin_semana = inicio_semana + timedelta(days=6)
            siguiente = inicio_semana + timedelta(days=7)

            inicio = inicio_semana.strftime("%Y-%m-%d")
            fin = siguiente.strftime("%Y-%m-%d")

            with conectar() as conn:

                resumen = conn.execute("""
                    SELECT
                        COALESCE(SUM(total), 0) AS total,
                        COALESCE(SUM(
                            CASE WHEN metodo_pago = 'Efectivo'
                            THEN total ELSE 0 END
                        ), 0) AS efectivo,
                        COALESCE(SUM(
                            CASE WHEN metodo_pago LIKE 'Tarjeta%'
                            THEN total ELSE 0 END
                        ), 0) AS tarjeta
                    FROM ventas
                    WHERE DATE(fecha) >= ?
                      AND DATE(fecha) < ?
                """, (inicio, fin)).fetchone()

                productos = conn.execute("""
                    SELECT
                        nombre,
                        presentacion,
                        SUM(cantidad) AS cantidad,
                        SUM(subtotal) AS total
                    FROM detalle_ventas d
                    INNER JOIN ventas v ON v.id = d.venta_id
                    WHERE DATE(v.fecha) >= ?
                      AND DATE(v.fecha) < ?
                    GROUP BY nombre, presentacion
                    ORDER BY nombre
                """, (inicio, fin)).fetchall()

            semanas.append({
                "numero": numero_semana,
                "periodo": (
                    inicio_semana.strftime("%d/%m/%Y")
                    + " - "
                    + fin_semana.strftime("%d/%m/%Y")
                ),
                "efectivo": float(resumen["efectivo"] or 0),
                "tarjeta": float(resumen["tarjeta"] or 0),
                "total": float(resumen["total"] or 0),
                "productos": [dict(p) for p in productos]
            })

            inicio_semana = siguiente
            numero_semana += 1

        memoria = io.BytesIO()

        documento = SimpleDocTemplate(
            memoria,
            pagesize=landscape(letter)
        )

        estilos = getSampleStyleSheet()
        contenido = []

        contenido.append(Paragraph(
            "<b>SISTEMA DE VENTAS - CANCÚN</b>",
            estilos["Title"]
        ))

        contenido.append(Paragraph(
            "Reporte de ventas semanales",
            estilos["Heading2"]
        ))

        contenido.append(Paragraph(
            f"Fecha de generación: {hoy.strftime('%d/%m/%Y')}",
            estilos["Normal"]
        ))

        contenido.append(Spacer(1, 15))

        tabla_datos = [
            ["Semana", "Periodo", "Efectivo", "Tarjeta", "Total"]
        ]

        for semana in semanas:
            tabla_datos.append([
                f"Semana {semana['numero']}",
                semana["periodo"],
                f"${semana['efectivo']:,.2f}",
                f"${semana['tarjeta']:,.2f}",
                f"${semana['total']:,.2f}"
            ])

        tabla = Table(tabla_datos, repeatRows=1)

        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0),
             colors.HexColor("#174F70")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("PADDING", (0, 0), (-1, -1), 8),
        ]))

        contenido.append(tabla)

        for semana in semanas:

            contenido.append(Spacer(1, 15))

            contenido.append(Paragraph(
                f"<b>Productos vendidos - Semana {semana['numero']}</b>",
                estilos["Heading3"]
            ))

            datos_productos = [
                ["Producto", "Presentación", "Cantidad", "Importe"]
            ]

            for producto in semana["productos"]:
                datos_productos.append([
                    producto["nombre"] or "",
                    producto["presentacion"] or "",
                    str(producto["cantidad"] or 0),
                    f"${float(producto['total'] or 0):,.2f}"
                ])

            tabla_productos = Table(datos_productos, repeatRows=1)

            tabla_productos.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0),
                 colors.HexColor("#174F70")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]))

            contenido.append(tabla_productos)

        documento.build(contenido)

        archivo_base64 = base64.b64encode(
            memoria.getvalue()
        ).decode("ascii")

        return {
            "nombre": "Reporte_Ventas_Semanales.pdf",
            "contenido": archivo_base64
        }

    except Exception:
        app.logger.exception("Error generando PDF semanal")
        return {
            "error": "No se pudo generar el PDF de ventas semanales."
        }, 500


@app.route(
    "/api/ventas/semanales/<string:fecha_inicio>/productos",
    methods=["GET"]
)
def api_productos_venta_semanal(fecha_inicio):

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        inicio = datetime.strptime(
            fecha_inicio, "%Y-%m-%d"
        ).date()

        # Validar que la fecha corresponda a una semana del reporte.
        dias_desde_inicio = (
            inicio - FECHA_INICIO_SEMANAS
        ).days

        if dias_desde_inicio < 0 or dias_desde_inicio % 7 != 0:
            return {"error": "La semana seleccionada no es válida."}, 400

        siguiente_semana = inicio + timedelta(days=7)

        if siguiente_semana > datetime.now().date():
            return {"error": "La semana todavía no ha cerrado."}, 400

        fecha_siguiente = siguiente_semana.strftime("%Y-%m-%d")

        with conectar() as conn:
            filas = conn.execute("""
                SELECT
                    d.codigo,
                    d.nombre,
                    d.presentacion,
                    SUM(d.cantidad) AS cantidad,
                    ROUND(SUM(d.subtotal), 2) AS total
                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id
                WHERE DATE(v.fecha) >= ?
                  AND DATE(v.fecha) < ?
                GROUP BY
                    d.codigo,
                    d.nombre,
                    d.presentacion
                ORDER BY d.nombre COLLATE NOCASE
            """, (
                fecha_inicio,
                fecha_siguiente
            )).fetchall()

        return {
            "productos": [dict(fila) for fila in filas]
        }

    except ValueError:
        return {"error": "La fecha enviada no es válida."}, 400

    except Exception:
        app.logger.exception(
            "Error consultando productos de venta semanal"
        )
        return {
            "error": "No se pudieron consultar los productos."
        }, 500

# ==========================================
# VENTAS: REPORTE MENSUAL
# ==========================================

DURACION_PERIODO_VENTAS = 30


def obtener_ventas_mensuales():

    hoy = datetime.now().date()
    periodos = []

    with conectar() as conn:
        primera_venta = conn.execute("""
            SELECT MIN(DATE(fecha))
            FROM ventas
        """).fetchone()[0]

    # Todavía no hay ventas.
    if not primera_venta:
        return []

    fecha_inicio = datetime.strptime(
        primera_venta[:10], "%Y-%m-%d"
    ).date()

    numero_periodo = 1

    # Solo mostrar periodos que ya completaron 30 días.
    while fecha_inicio + timedelta(
        days=DURACION_PERIODO_VENTAS
    ) <= hoy:

        fecha_siguiente = fecha_inicio + timedelta(
            days=DURACION_PERIODO_VENTAS
        )

        inicio = fecha_inicio.strftime("%Y-%m-%d")
        fin = fecha_siguiente.strftime("%Y-%m-%d")

        with conectar() as conn:

            resumen = conn.execute("""
                SELECT
                    COALESCE(SUM(total), 0) AS total,

                    COALESCE(SUM(
                        CASE
                            WHEN metodo_pago = 'Efectivo'
                            THEN total ELSE 0
                        END
                    ), 0) AS efectivo,

                    COALESCE(SUM(
                        CASE
                            WHEN metodo_pago LIKE 'Tarjeta%'
                            THEN total ELSE 0
                        END
                    ), 0) AS tarjeta

                FROM ventas
                WHERE DATE(fecha) >= ?
                  AND DATE(fecha) < ?
            """, (inicio, fin)).fetchone()

            cantidad_productos = conn.execute("""
                SELECT COALESCE(SUM(d.cantidad), 0)
                FROM detalle_ventas d
                INNER JOIN ventas v
                    ON v.id = d.venta_id
                WHERE DATE(v.fecha) >= ?
                  AND DATE(v.fecha) < ?
            """, (inicio, fin)).fetchone()[0]

        periodos.append({
            "numero": numero_periodo,
            "inicio": inicio,
            "fin": (fecha_siguiente - timedelta(days=1)).strftime(
                "%Y-%m-%d"
            ),
            "periodo": (
                fecha_inicio.strftime("%d/%m/%Y")
                + " - "
                + (fecha_siguiente - timedelta(days=1)).strftime(
                    "%d/%m/%Y"
                )
            ),
            "efectivo": round(float(resumen["efectivo"] or 0), 2),
            "tarjeta": round(float(resumen["tarjeta"] or 0), 2),
            "total": round(float(resumen["total"] or 0), 2),
            "productos": int(cantidad_productos or 0)
        })

        fecha_inicio = fecha_siguiente
        numero_periodo += 1

    return periodos


@app.route("/api/ventas/mensuales", methods=["GET"])
def api_ventas_mensuales():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        periodos = obtener_ventas_mensuales()

        return {
            "meses": periodos,
            "total_mensual": round(
                sum(p["total"] for p in periodos), 2
            ),
            "total_efectivo": round(
                sum(p["efectivo"] for p in periodos), 2
            ),
            "total_tarjeta": round(
                sum(p["tarjeta"] for p in periodos), 2
            )
        }

    except Exception:
        app.logger.exception("Error consultando periodos de 30 días")
        return {
            "error": "No se pudieron consultar las ventas mensuales."
        }, 500


@app.route(
    "/api/ventas/mensuales/<string:fecha_inicio>/productos",
    methods=["GET"]
)
def api_productos_venta_mensual(fecha_inicio):

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        inicio_fecha = datetime.strptime(
            fecha_inicio, "%Y-%m-%d"
        ).date()

        fecha_siguiente = inicio_fecha + timedelta(days=30)

        inicio = inicio_fecha.strftime("%Y-%m-%d")
        fin = fecha_siguiente.strftime("%Y-%m-%d")

        with conectar() as conn:
            filas = conn.execute("""
                SELECT
                    d.codigo,
                    d.nombre,
                    d.presentacion,
                    SUM(d.cantidad) AS cantidad,
                    ROUND(SUM(d.subtotal), 2) AS total
                FROM detalle_ventas d
                INNER JOIN ventas v
                    ON v.id = d.venta_id
                WHERE DATE(v.fecha) >= ?
                  AND DATE(v.fecha) < ?
                GROUP BY
                    d.codigo,
                    d.nombre,
                    d.presentacion
                ORDER BY d.nombre COLLATE NOCASE
            """, (inicio, fin)).fetchall()

        return {
            "productos": [dict(fila) for fila in filas]
        }

    except ValueError:
        return {"error": "La fecha del periodo no es válida."}, 400

    except Exception:
        app.logger.exception(
            "Error consultando productos del periodo mensual"
        )
        return {
            "error": "No se pudieron consultar los productos."
        }, 500

@app.route("/api/ventas/mensuales/pdf", methods=["GET"])
def api_pdf_ventas_mensuales():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        memoria = BytesIO()

        documento = SimpleDocTemplate(
            memoria,
            pagesize=landscape(letter)
        )

        estilos = getSampleStyleSheet()
        contenido = []

        periodos = obtener_ventas_mensuales()

        contenido.append(Paragraph(
            "<b>SISTEMA DE VENTAS - CANCÚN</b>",
            estilos["Title"]
        ))

        contenido.append(Paragraph(
            "Reporte de ventas por periodos de 30 días",
            estilos["Heading2"]
        ))

        contenido.append(Paragraph(
            f"Generado: {datetime.now().strftime('%d/%m/%Y')}",
            estilos["Normal"]
        ))

        contenido.append(Spacer(1, 15))

        datos = [
            [
                "Periodo",
                "Fechas",
                "Efectivo",
                "Tarjeta",
                "Total",
                "Productos"
            ]
        ]

        for periodo in periodos:
            datos.append([
                f"Periodo {periodo['numero']}",
                periodo["periodo"],
                f"${periodo['efectivo']:,.2f}",
                f"${periodo['tarjeta']:,.2f}",
                f"${periodo['total']:,.2f}",
                str(periodo["productos"])
            ])

        tabla = Table(datos, repeatRows=1)

        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0),
             colors.HexColor("#194F6D")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("PADDING", (0, 0), (-1, -1), 8),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT")
        ]))

        contenido.append(tabla)

        documento.build(contenido)

        archivo_base64 = base64.b64encode(
            memoria.getvalue()
        ).decode("ascii")

        return {
            "nombre": "Reporte_Ventas_30_Dias.pdf",
            "contenido": archivo_base64
        }

    except Exception:
        app.logger.exception("Error generando PDF mensual")

        return {
            "error": "No se pudo generar el PDF mensual."
        }, 500
# ==========================================
# EXPORTACIÓN DE REPORTES DE INVENTARIO
# ==========================================

def obtener_datos_reportes(seleccionados):
    """Consulta información real de SQLite para cada reporte."""

    reportes = {}

    with conectar() as conn:

        if "inventario" in seleccionados:
            filas = conn.execute("""
                SELECT codigo, codigo_barra, nombre, marca, tipo,
                       tamano, precio, precio_six, cantidad,
                       oferta, descuento, precio_final
                FROM productos
                ORDER BY nombre COLLATE NOCASE
            """).fetchall()

            reportes["Inventario general"] = (
                ["Código", "Código de barra", "Nombre", "Marca",
                 "Tipo", "Tamaño", "Precio", "Precio six",
                 "Cantidad", "Oferta", "Descuento", "Precio final"],
                [list(fila) for fila in filas]
            )

        if "faltantes" in seleccionados:
            filas = conn.execute("""
                SELECT codigo, codigo_barra, nombre, marca, cantidad
                FROM productos
                WHERE CAST(cantidad AS INTEGER) <= 0
                ORDER BY nombre COLLATE NOCASE
            """).fetchall()

            reportes["Productos faltantes"] = (
                ["Código", "Código de barra", "Nombre", "Marca", "Cantidad"],
                [list(fila) for fila in filas]
            )

        if "merma" in seleccionados:
            preparar_tabla_merma()

            filas = conn.execute("""
                SELECT codigo, codigo_barra, nombre, marca,
                       cantidad, motivo, fecha, empleado
                FROM merma
                ORDER BY id DESC
            """).fetchall()

            reportes["Merma para cambio"] = (
                ["Código", "Código de barra", "Nombre", "Marca",
                 "Cantidad", "Motivo", "Fecha", "Empleado"],
                [list(fila) for fila in filas]
            )

        if "precios_six" in seleccionados:
            filas = conn.execute("""
                SELECT codigo, nombre, marca, precio_six,
                       oferta, descuento
                FROM productos
                WHERE precio_six > 0
                ORDER BY nombre COLLATE NOCASE
            """).fetchall()

            reportes["Precios por six"] = (
                ["Código", "Nombre", "Marca", "Precio six",
                 "Oferta", "Descuento"],
                [list(fila) for fila in filas]
            )

        if "precios_descuentos" in seleccionados:
            filas = conn.execute("""
                SELECT codigo, nombre, marca, precio, precio_six,
                       oferta, descuento, precio_final
                FROM productos
                WHERE TRIM(COALESCE(oferta, '')) <> ''
                   OR COALESCE(descuento, 0) > 0
                ORDER BY nombre COLLATE NOCASE
            """).fetchall()

            reportes["Precios y descuentos"] = (
                ["Código", "Nombre", "Marca", "Precio",
                 "Precio six", "Oferta", "Descuento", "Precio final"],
                [list(fila) for fila in filas]
            )

        if "reglas_precios" in seleccionados:
            preparar_tabla_reglas_precios()

            filas = conn.execute("""
                SELECT activa, porcentaje, hora_inicio, dias, categoria
                FROM reglas_precios
                WHERE id = 1
            """).fetchall()

            reportes["Reglas de precios"] = (
                ["Activa", "Porcentaje", "Hora de inicio",
                 "Días", "Categoría"],
                [list(fila) for fila in filas]
            )

    return reportes


def generar_pdf_reportes(
    reportes,
    titulo_reporte="Reporte de inventario"):
    memoria = BytesIO()

    documento = SimpleDocTemplate(
        memoria,
        pagesize=landscape(letter),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm
    )

    estilos = getSampleStyleSheet()
    contenido = []

    contenido.append(Paragraph(
        "SISTEMA DE VENTAS - CANCÚN",
        estilos["Title"]
    ))

    contenido.append(Paragraph(
        titulo_reporte + " - " +
        datetime.now().strftime("%d/%m/%Y %H:%M"),
        estilos["Normal"]
    ))

    contenido.append(Spacer(1, 10 * mm))

    for titulo, (encabezados, filas) in reportes.items():
        contenido.append(Paragraph(titulo, estilos["Heading2"]))
        contenido.append(Spacer(1, 3 * mm))

        datos = [encabezados] + [
            [str(valor) if valor is not None else "" for valor in fila]
            for fila in filas
        ]

        tabla = Table(datos, repeatRows=1)

        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#164e70")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#EAF1F7")]),
        ]))

        contenido.append(tabla)
        contenido.append(Spacer(1, 8 * mm))

        if not filas:
            contenido.append(Paragraph(
                "No hay registros disponibles.",
                estilos["Normal"]
            ))

    documento.build(contenido)
    memoria.seek(0)
    return memoria


def generar_excel_reportes(reportes):
    memoria = BytesIO()
    libro = Workbook()
    libro.remove(libro.active)

    for titulo, (encabezados, filas) in reportes.items():
        hoja = libro.create_sheet(titulo[:31])

        hoja.append(encabezados)

        for fila in filas:
            hoja.append([
                valor if valor is not None else ""
                for valor in fila
            ])

        for celda in hoja[1]:
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = PatternFill(
                "solid",
                fgColor="164E70"
            )
            celda.alignment = Alignment(
                horizontal="center"
            )

        hoja.freeze_panes = "A2"
        hoja.auto_filter.ref = hoja.dimensions

        for columna in hoja.columns:
            letra = columna[0].column_letter
            ancho = max(
                len(str(celda.value or ""))
                for celda in columna
            )
            hoja.column_dimensions[letra].width = min(ancho + 3, 35)

    libro.save(memoria)
    memoria.seek(0)
    return memoria


@app.route("/api/inventario/exportar", methods=["POST"])
def api_exportar_inventario():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    datos = request.get_json(silent=True) or {}

    seleccionados = datos.get("reportes", [])
    formato = datos.get("formato", "pdf")
    nombre = secure_filename(
        str(datos.get("nombre", "Reporte_Sistema_Ventas"))
    )

    permitidos = {
        "inventario",
        "faltantes",
        "merma",
        "precios_six",
        "precios_descuentos",
        "reglas_precios"
    }

    if not isinstance(seleccionados, list):
        return {"error": "La selección de reportes no es válida."}, 400

    seleccionados = list(dict.fromkeys(seleccionados))

    if not seleccionados or any(
        reporte not in permitidos for reporte in seleccionados
    ):
        return {"error": "Selecciona reportes válidos."}, 400

    if formato not in ("pdf", "excel"):
        return {"error": "El formato seleccionado no es válido."}, 400

    if not nombre:
        nombre = "Reporte_Sistema_Ventas"

    try:
        reportes = obtener_datos_reportes(seleccionados)

        if formato == "pdf":
            archivo = generar_pdf_reportes(
                reportes,
                titulo_reporte="Reporte de estadísticas"
            )
            extension = "pdf"
            mimetype = "application/pdf"
        else:
            archivo = generar_excel_reportes(reportes)
            extension = "xlsx"
            mimetype = (
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )

        return send_file(
            archivo,
            mimetype=mimetype,
            as_attachment=True,
            download_name=f"{nombre}.{extension}"
        )

    except Exception:
        app.logger.exception("Error al generar los reportes")
        return {
            "error": "No se pudo generar el reporte. Revisa la consola."
        }, 500

# ==========================================
# ESTADÍSTICAS: EXPORTAR REPORTES PDF / EXCEL
# ==========================================

@app.route("/api/estadisticas/exportar", methods=["POST"])
def api_exportar_estadisticas():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    datos = request.get_json(silent=True) or {}

    seleccionados = datos.get("reportes", [])
    formato = datos.get("formato", "pdf")
    nombre = secure_filename(
        str(datos.get("nombre", "Reporte_Estadisticas"))
    )
    periodo = datos.get("periodo", "today")

    permitidos = {
        "resumen",
        "inversion",
        "ganancias",
        "perdidas",
        "productos",
        "pagos"
    }

    if not isinstance(seleccionados, list):
        return {"error": "La selección de reportes no es válida."}, 400

    seleccionados = list(dict.fromkeys(seleccionados))

    if not seleccionados or any(
        reporte not in permitidos for reporte in seleccionados
    ):
        return {"error": "Selecciona reportes válidos."}, 400

    if formato not in ("pdf", "excel"):
        return {"error": "El formato seleccionado no es válido."}, 400

    if periodo not in ("today", "week", "month"):
        periodo = "today"

    if not nombre:
        nombre = "Reporte_Estadisticas"

    hoy = datetime.now().date()

    if periodo == "today":
        fecha_inicio = hoy
        nombre_periodo = "Hoy"

    elif periodo == "week":
        fecha_inicio = hoy - timedelta(days=hoy.weekday())
        nombre_periodo = "Esta semana"

    else:
        fecha_inicio = hoy.replace(day=1)
        nombre_periodo = "Este mes"

    fecha_fin = hoy + timedelta(days=1)

    inicio = fecha_inicio.strftime("%Y-%m-%d")
    fin = fecha_fin.strftime("%Y-%m-%d")

    try:
        with conectar() as conn:

            # Respetar el reinicio de estadísticas del mes actual
            if periodo == "month":

                clave_reinicio = (
                    f"reinicio_estadisticas_{datetime.now().strftime('%Y-%m')}"
                )

                reinicio = conn.execute("""
                    SELECT valor
                    FROM configuracion_financiera
                    WHERE clave = ?
                """, (clave_reinicio,)).fetchone()

                if reinicio:
                    inicio = datetime.fromtimestamp(
                        float(reinicio["valor"])
                    ).strftime("%Y-%m-%d %H:%M:%S")

            # Ventas del periodo
            resumen = conn.execute("""
                SELECT
                    COALESCE(SUM(total), 0) AS revenue,
                    COUNT(*) AS sales_count,
                    COALESCE(SUM(efectivo), 0) AS cash_sales,
                    COALESCE(SUM(tarjeta), 0) AS card_sales
                FROM ventas
                WHERE datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            # Costo de productos vendidos
            resultado_costos = conn.execute("""
                SELECT
                    COALESCE(
                        SUM(
                            COALESCE(p.costo_compra, 0)
                            *
                            COALESCE(
                                NULLIF(d.unidades_descontadas, 0),
                                d.cantidad
                            )
                        ),
                        0
                    ) AS costo_productos
                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id
                LEFT JOIN productos p ON p.id = d.producto_id
                WHERE datetime(v.fecha) >= datetime(?)
                  AND datetime(v.fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            # Inversión actual del inventario
            inversion_row = conn.execute("""
                SELECT COALESCE(
                    SUM(
                        COALESCE(CAST(costo_compra AS REAL), 0)
                        * COALESCE(CAST(cantidad AS REAL), 0)
                    ),
                    0
                ) AS valor
                FROM productos
            """).fetchone()

            inversion = float(inversion_row["valor"] or 0)

            # Pérdidas por merma
            resultado_perdidas = conn.execute("""
                SELECT
                    COALESCE(SUM(perdida_total), 0) AS total_perdidas,

                    COALESCE(SUM(
                        CASE WHEN LOWER(motivo) LIKE '%robo%'
                        THEN perdida_total ELSE 0 END
                    ), 0) AS robo,

                    COALESCE(SUM(
                        CASE WHEN LOWER(motivo) LIKE '%caduc%'
                        THEN perdida_total ELSE 0 END
                    ), 0) AS caducidad,

                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(motivo) LIKE '%merma%'
                              OR LOWER(motivo) LIKE '%cambio%'
                              OR LOWER(motivo) LIKE '%dañ%'
                              OR LOWER(motivo) LIKE '%dan%'
                            THEN perdida_total
                            ELSE 0
                        END
                    ), 0) AS merma

                FROM merma
                WHERE datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            revenue = float(resumen["revenue"] or 0)
            costo_productos = float(
                resultado_costos["costo_productos"] or 0
            )

            ganancia_real = revenue - costo_productos

            recovered = max(ganancia_real, 0)
            pending = max(inversion - recovered, 0)

            percent = (
                (recovered / inversion) * 100
                if inversion > 0 else 0
            )

            excedente = max(ganancia_real - inversion, 0)

            total_perdidas = float(
                resultado_perdidas["total_perdidas"] or 0
            )

            perdidas_robo = float(resultado_perdidas["robo"] or 0)
            perdidas_caducidad = float(
                resultado_perdidas["caducidad"] or 0
            )
            perdidas_merma = float(resultado_perdidas["merma"] or 0)

            perdidas_otros = max(
                total_perdidas
                - perdidas_robo
                - perdidas_caducidad
                - perdidas_merma,
                0
            )

            # Productos más vendidos
            productos = conn.execute("""
                SELECT
                    d.nombre,
                    COALESCE(SUM(d.cantidad), 0) AS unidades,
                    COALESCE(SUM(d.subtotal), 0) AS total
                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id
                WHERE datetime(v.fecha) >= datetime(?)
                  AND datetime(v.fecha) < datetime(?)
                GROUP BY d.nombre
                ORDER BY unidades DESC
                LIMIT 10
            """, (inicio, fin)).fetchall()

            reportes = {}

            if "resumen" in seleccionados:
                reportes["Resumen general"] = (
                    ["Concepto", "Valor"],
                    [
                        ["Periodo", nombre_periodo],
                        ["Ingresos totales", round(revenue, 2)],
                        ["Ventas realizadas", int(resumen["sales_count"] or 0)],
                        ["Ganancia neta", round(ganancia_real, 2)],
                    ]
                )

            if "inversion" in seleccionados:
                reportes["Recuperación de inversión"] = (
                    ["Concepto", "Valor"],
                    [
                        ["Inversión actual del inventario", round(inversion, 2)],
                        ["Inversión recuperada", round(recovered, 2)],
                        ["Pendiente por recuperar", round(pending, 2)],
                        ["Porcentaje recuperado", f"{percent:.2f}%"],
                        ["Ganancia excedente", round(excedente, 2)],
                    ]
                )

            if "ganancias" in seleccionados:
                reportes["Ganancias y costos"] = (
                    ["Concepto", "Valor"],
                    [
                        ["Ingresos totales", round(revenue, 2)],
                        ["Costo de productos vendidos", round(costo_productos, 2)],
                        ["Ganancia neta", round(ganancia_real, 2)],
                        ["Ganancia excedente", round(excedente, 2)],
                    ]
                )

            if "perdidas" in seleccionados:
                reportes["Pérdidas por categoría"] = (
                    ["Categoría", "Importe"],
                    [
                        ["Robo", round(perdidas_robo, 2)],
                        ["Merma / Daño", round(perdidas_merma, 2)],
                        ["Caducidad", round(perdidas_caducidad, 2)],
                        ["Otros", round(perdidas_otros, 2)],
                        ["Total de pérdidas", round(total_perdidas, 2)],
                    ]
                )

            if "productos" in seleccionados:
                reportes["Productos más vendidos"] = (
                    ["Producto", "Unidades vendidas", "Importe vendido"],
                    [
                        [
                            p["nombre"],
                            int(p["unidades"] or 0),
                            round(float(p["total"] or 0), 2)
                        ]
                        for p in productos
                    ]
                )

            if "pagos" in seleccionados:
                reportes["Ventas por método de pago"] = (
                    ["Método de pago", "Importe"],
                    [
                        ["Efectivo", round(float(resumen["cash_sales"] or 0), 2)],
                        ["Tarjeta", round(float(resumen["card_sales"] or 0), 2)],
                    ]
                )

        # Generar archivo usando las funciones existentes
        if formato == "pdf":
            archivo = generar_pdf_reportes(reportes)
            extension = "pdf"
            mimetype = "application/pdf"

        else:
            archivo = generar_excel_reportes(reportes)
            extension = "xlsx"
            mimetype = (
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )

        return send_file(
            archivo,
            mimetype=mimetype,
            as_attachment=True,
            download_name=f"{nombre}.{extension}"
        )

    except Exception:
        app.logger.exception(
            "Error al generar reportes de estadísticas"
        )

        return {
            "error": "No se pudo generar el reporte de estadísticas."
        }, 500

# ==========================================
# INICIO Y AUTENTICACIÓN
# ==========================================

@app.route("/")
def inicio():
    if session.get("usuario"):
        return render_template(
            "index.html",
            nombre=session.get("nombre"),
            rol=session.get("rol")
        )

    return render_template("login.html", error=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        usuario = request.form.get("usuario", "").strip()
        contrasena = request.form.get("contrasena", "")

        with conectar() as conn:
            empleado = conn.execute(
                "SELECT * FROM empleados WHERE usuario = ?",
                (usuario,)
            ).fetchone()

        if empleado and check_password_hash(
            empleado["password"], contrasena
        ):
            session.clear()
            session["usuario"] = empleado["usuario"]
            session["nombre"] = empleado["nombre"]
            session["rol"] = empleado["rol"]

            return redirect(url_for("inicio"))

        return render_template(
            "login.html",
            error="Usuario o contraseña incorrectos."
        ), 401

    return render_template("login.html", error=None)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ==========================================
# ADMINISTRACIÓN DE USUARIOS
# ==========================================

@app.route("/api/usuarios", methods=["GET"])
def listar_usuarios():
    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401

    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    with conectar() as conn:
        usuarios = conn.execute("""
            SELECT id, nombre, usuario, rol
            FROM empleados
            ORDER BY id
        """).fetchall()

    return {
        "usuarios": [dict(usuario) for usuario in usuarios]
    }


@app.route("/api/usuarios", methods=["POST"])
def crear_usuario():
    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401

    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    datos = request.get_json(silent=True) or {}

    nombre = datos.get("nombre", "").strip()
    usuario = datos.get("usuario", "").strip()
    contrasena = datos.get("contrasena", "")
    rol = datos.get("rol", "")

    if not nombre or not usuario or not contrasena:
        return {"error": "Completa todos los campos."}, 400

    if rol not in ("admin", "ventas", "inventario"):
        return {"error": "Rol inválido."}, 400

    if len(contrasena) < 8:
        return {"error": "La contraseña debe tener al menos 8 caracteres."}, 400

    try:
        with conectar() as conn:
            conn.execute("""
                INSERT INTO empleados
                    (nombre, usuario, password, rol)
                VALUES (?, ?, ?, ?)
            """, (
                nombre,
                usuario,
                generate_password_hash(contrasena),
                rol
            ))

        return {"mensaje": "Usuario creado correctamente."}, 201

    except sqlite3.IntegrityError:
        return {"error": "Ese nombre de usuario ya existe."}, 409


# Operaciones adicionales de administración de empleados.
# Se mantienen separadas de Canci y del resto de los módulos.
def _usuario_objetivo_protegido(empleado):
    """Impide modificar o eliminar cuentas con rol administrador."""
    return not empleado or empleado["rol"] == "admin"


@app.route("/api/usuarios/<int:usuario_id>/usuario", methods=["PUT"])
def cambiar_usuario_empleado(usuario_id):
    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401
    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    datos = request.get_json(silent=True) or {}
    nuevo_usuario = str(datos.get("usuario", "")).strip()

    if not nuevo_usuario:
        return {"error": "Escribe el nuevo nombre de usuario."}, 400
    if len(nuevo_usuario) < 3:
        return {"error": "El nombre de usuario debe tener al menos 3 caracteres."}, 400

    try:
        with conectar() as conn:
            empleado = conn.execute(
                "SELECT id, usuario, rol FROM empleados WHERE id = ?",
                (usuario_id,)
            ).fetchone()

            if _usuario_objetivo_protegido(empleado):
                return {"error": "La cuenta de administrador está protegida."}, 403

            conn.execute(
                "UPDATE empleados SET usuario = ? WHERE id = ?",
                (nuevo_usuario, usuario_id)
            )

        return {"mensaje": "Nombre de usuario actualizado correctamente."}, 200

    except sqlite3.IntegrityError:
        return {"error": "Ese nombre de usuario ya está en uso."}, 409
    except Exception:
        app.logger.exception("Error al cambiar el nombre de usuario")
        return {"error": "No se pudo actualizar el nombre de usuario."}, 500


@app.route("/api/usuarios/<int:usuario_id>/contrasena", methods=["PUT"])
def cambiar_contrasena_empleado(usuario_id):
    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401
    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    datos = request.get_json(silent=True) or {}
    nueva_contrasena = datos.get("contrasena", "")

    if not isinstance(nueva_contrasena, str) or len(nueva_contrasena) < 8:
        return {"error": "La contraseña debe tener al menos 8 caracteres."}, 400

    try:
        with conectar() as conn:
            empleado = conn.execute(
                "SELECT id, rol FROM empleados WHERE id = ?",
                (usuario_id,)
            ).fetchone()

            if _usuario_objetivo_protegido(empleado):
                return {"error": "La cuenta de administrador está protegida."}, 403

            conn.execute(
                "UPDATE empleados SET password = ? WHERE id = ?",
                (generate_password_hash(nueva_contrasena), usuario_id)
            )

        return {"mensaje": "Contraseña actualizada correctamente."}, 200

    except Exception:
        app.logger.exception("Error al cambiar la contraseña del empleado")
        return {"error": "No se pudo actualizar la contraseña."}, 500


@app.route("/api/usuarios/<int:usuario_id>", methods=["DELETE"])
def eliminar_usuario_empleado(usuario_id):
    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401
    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    try:
        with conectar() as conn:
            empleado = conn.execute(
                "SELECT id, usuario, rol FROM empleados WHERE id = ?",
                (usuario_id,)
            ).fetchone()

            if not empleado:
                return {"error": "El usuario ya no existe."}, 404

            if _usuario_objetivo_protegido(empleado):
                return {"error": "No está permitido eliminar la cuenta de administrador."}, 403

            if empleado["usuario"] == session.get("usuario"):
                return {"error": "No puedes eliminar tu propia cuenta."}, 403

            conn.execute(
                "DELETE FROM empleados WHERE id = ?",
                (usuario_id,)
            )

        return {"mensaje": "Empleado eliminado correctamente."}, 200

    except Exception:
        app.logger.exception("Error al eliminar empleado")
        return {"error": "No se pudo eliminar el empleado."}, 500


@app.route("/cerrar-sesion", methods=["POST"])
def cerrar_sesion():
    session.clear()
    return redirect(url_for("inicio"))


# ==========================================
# INVENTARIO: ABRIR FORMULARIO
# ==========================================

@app.route("/inventario/ingresar")
def pagina_ingresar_producto():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/inventario/ingresar.html")

@app.route("/inventario/productos")
def pagina_lista_productos():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template(
        "modulos/inventario/lista_productos.html"
    )

@app.route("/inventario/faltantes")
def pagina_productos_faltantes():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/inventario/faltantes.html")


@app.route("/inventario/precios-six")
def pagina_precios_six():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/inventario/lista_precios_six.html")

@app.route("/api/inventario/precios-six")
def api_precios_six():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        with conectar() as conn:
            filas = conn.execute("""
                SELECT
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    precio_six,
                    oferta,
                    descuento
                FROM productos
                WHERE precio_six > 0
                ORDER BY nombre ASC
            """).fetchall()

        return {
            "productos": [dict(fila) for fila in filas]
        }

    except Exception:
        app.logger.exception("Error al consultar los precios por six")
        return {"error": "No se pudieron consultar los precios."}, 500

# ==========================================
# INVENTARIO: PRECIOS Y DESCUENTOS
# ==========================================

@app.route("/inventario/precios-descuentos")
def precios_descuentos():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template(
        "modulos/inventario/precios_descuentos.html"
    )


@app.route("/api/inventario/precios-descuentos")
def api_precios_descuentos():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        with conectar() as conn:
            filas = conn.execute("""
                SELECT
                    id,
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    tipo,
                    precio,
                    precio_six,
                    oferta,
                    descuento
                FROM productos
                WHERE
                    TRIM(COALESCE(oferta, '')) <> ''
                    OR COALESCE(descuento, 0) > 0
                ORDER BY nombre ASC
            """).fetchall()

        productos = []

        for fila in filas:
            producto = dict(fila)

            precio = float(producto.get("precio") or 0)
            precio_six = float(producto.get("precio_six") or 0)
            descuento = float(producto.get("descuento") or 0)

            producto["precio_final"] = round(
                precio * (1 - descuento / 100), 2
            )

            producto["precio_final_six"] = round(
                precio_six * (1 - descuento / 100), 2
            )

            productos.append(producto)

        return {"productos": productos}

    except Exception:
        app.logger.exception(
            "Error al consultar precios y descuentos"
        )
        return {
            "error": "No se pudieron consultar los precios y descuentos."
        }, 500
# ==========================================
# INVENTARIO: CONSULTAR PRODUCTOS
# ==========================================

@app.route("/api/inventario/productos", methods=["GET"])
def api_inventario_productos_con_regla():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401
    try:
        with conectar() as conn:
            filas = conn.execute("""
                SELECT *
                FROM productos
                ORDER BY codigo COLLATE NOCASE ASC
            """).fetchall()
            productos = []
            for fila in filas:
                prod = dict(fila)
                # Aplicar la regla de precios dinámicamente al precio final del producto
                prod["precio_final"] = calcular_precio_con_regla(prod)
                productos.append(prod)
                
        return {"productos": productos}
    except Exception:
        app.logger.exception("Error al consultar productos con regla")
        return {"error": "No se pudieron cargar los productos."}, 500


# ==========================================
# INVENTARIO: CONSULTAR UN PRODUCTO
# ==========================================

@app.route("/api/inventario/productos/<int:producto_id>", methods=["GET"])
def api_producto_detalle(producto_id):
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        with conectar() as conn:

            # Verificar las columnas existentes
            columnas = {
                fila["name"]
                for fila in conn.execute(
                    "PRAGMA table_info(productos)"
                ).fetchall()
            }

            # Crear fecha_modificacion si no existe
            if "fecha_modificacion" not in columnas:
                conn.execute("""
                    ALTER TABLE productos
                    ADD COLUMN fecha_modificacion TEXT
                """)

            # Crear costo_compra si no existe
            if "costo_compra" not in columnas:
                conn.execute("""
                    ALTER TABLE productos
                    ADD COLUMN costo_compra REAL NOT NULL DEFAULT 0
                """)

            # Consultar el producto
            producto = conn.execute(
                "SELECT * FROM productos WHERE id = ?",
                (producto_id,)
            ).fetchone()

        if producto is None:
            return {"error": "El producto no existe."}, 404

        datos_producto = dict(producto)

        # Garantizar que costo_compra tenga un valor numérico
        datos_producto["costo_compra"] = float(
            datos_producto.get("costo_compra") or 0
        )

        return {"producto": datos_producto}

    except Exception:
        app.logger.exception("Error al consultar el producto")
        return {
            "error": "No se pudo consultar el producto."
        }, 500

# ==========================================
# INVERSIÓN ACUMULADA (NO BAJA POR VENTAS/MERMA)
# ==========================================

def preparar_tabla_inversion():
    """Crea la tabla y conserva una inversión acumulada persistente."""
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS movimientos_inversion (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                concepto TEXT NOT NULL,
                producto_id INTEGER,
                cantidad INTEGER NOT NULL DEFAULT 0,
                costo_unitario REAL NOT NULL DEFAULT 0,
                importe REAL NOT NULL,
                tipo TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS configuracion_financiera (
                clave TEXT PRIMARY KEY,
                valor REAL NOT NULL
            )
        """)
        existe = conn.execute(
            "SELECT valor FROM configuracion_financiera WHERE clave = 'inversion_acumulada'"
        ).fetchone()
        if existe is None:
            # Primera inicialización: toma el valor del inventario que ya existe.
            row = conn.execute("""
                SELECT COALESCE(SUM(
                    COALESCE(CAST(costo_compra AS REAL), 0) *
                    COALESCE(CAST(cantidad AS REAL), 0)
                ), 0) AS total FROM productos
            """).fetchone()
            conn.execute(
                "INSERT INTO configuracion_financiera (clave, valor) VALUES (?, ?)",
                ("inversion_acumulada", float(row["total"] or 0))
            )

def obtener_inversion_acumulada(conn):
    row = conn.execute(
        "SELECT valor FROM configuracion_financiera WHERE clave = 'inversion_acumulada'"
    ).fetchone()
    return float(row["valor"] or 0) if row else 0.0

def ajustar_inversion_acumulada(conn, delta, concepto="Ajuste de inventario", producto_id=None, cantidad=0, costo_unitario=0):
    actual = obtener_inversion_acumulada(conn)
    nueva = max(0.0, round(actual + float(delta), 2))
    conn.execute(
        "UPDATE configuracion_financiera SET valor = ? WHERE clave = 'inversion_acumulada'",
        (nueva,)
    )
    if abs(float(delta)) > 0.000001:
        conn.execute("""
            INSERT INTO movimientos_inversion (fecha, concepto, producto_id, cantidad, costo_unitario, importe, tipo)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"), concepto, producto_id,
            int(cantidad or 0), float(costo_unitario or 0), round(float(delta), 2),
            "compra" if delta > 0 else "ajuste"
        ))
    return nueva

# ==========================================
# INVENTARIO: EDITAR UN PRODUCTO
# ==========================================

@app.route(
    "/api/inventario/productos/<int:producto_id>",
    methods=["PUT"]
)
def api_editar_producto(producto_id):
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        datos = request.form

        campos = [
            "codigo", "marca", "nombre", "tipo", "tamano",
            "costo_compra", "precio", "precio_six", "cantidad",
            "descuento", "fecha_modificacion"
        ]

        if any(str(datos.get(campo, "")).strip() == "" for campo in campos):
            return {
                "error": "Completa los campos obligatorios, incluida la fecha."
            }, 400

        codigo = str(datos["codigo"]).strip()
        marca = str(datos["marca"]).strip()
        nombre = str(datos["nombre"]).strip()
        tipo = str(datos["tipo"]).strip()
        tamano = str(datos["tamano"]).strip()
        fecha_modificacion = str(datos["fecha_modificacion"]).strip()

        try:
            costo_compra = float(datos["costo_compra"])
            precio = float(datos["precio"])
            precio_six = float(datos["precio_six"])
            cantidad = int(datos["cantidad"])
            descuento = float(datos["descuento"])
        except (ValueError, TypeError):
            return {
                "error": "Revisa los precios, la cantidad y el descuento."
            }, 400

        import math

        if not all(math.isfinite(v) for v in [
            costo_compra, precio, precio_six, descuento
        ]):
            return {"error": "Los valores numéricos no son válidos."}, 400

        if (
            costo_compra < 0 or precio < 0 or precio_six < 0
            or cantidad < 0
        ):
            return {
                "error": "El costo, los precios y la cantidad no pueden ser negativos."
            }, 400

        if not 0 <= descuento <= 100:
            return {"error": "El descuento debe estar entre 0 y 100."}, 400

        try:
            datetime.strptime(fecha_modificacion, "%Y-%m-%d")
        except ValueError:
            return {"error": "La fecha debe tener un formato válido."}, 400

        precio_final = round(precio * (1 - descuento / 100), 2)

        archivo = request.files.get("foto")
        ruta_foto_nueva = None

        if archivo and archivo.filename:
            extension = os.path.splitext(archivo.filename)[1].lower()

            if extension not in EXTENSIONES_FOTO:
                return {
                    "error": "La foto debe ser PNG, JPG, JPEG o WEBP."
                }, 400

            nombre_archivo = (
                f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_"
                f"{secure_filename(archivo.filename)}"
            )

            carpeta_fotos = os.path.join(
                app.root_path, "static", "img", "productos"
            )
            os.makedirs(carpeta_fotos, exist_ok=True)

            archivo.save(os.path.join(carpeta_fotos, nombre_archivo))
            ruta_foto_nueva = f"img/productos/{nombre_archivo}"

        with conectar() as conn:
            # Inicializa el saldo antes de aplicar el cambio manual.
            preparar_tabla_inversion()
            actual = conn.execute("""
                SELECT id, foto, cantidad, costo_compra
                FROM productos
                WHERE id = ?
            """, (producto_id,)).fetchone()

            if actual is None:
                return {"error": "El producto no existe."}, 404

            # Editar cantidad/costo es un movimiento administrativo:
            # ajustar por la diferencia del valor del producto.
            cantidad_anterior = int(actual["cantidad"] or 0)
            costo_anterior = float(actual["costo_compra"] or 0)
            valor_anterior = cantidad_anterior * costo_anterior
            valor_nuevo = cantidad * costo_compra
            diferencia_inversion = round(valor_nuevo - valor_anterior, 2)
            if abs(diferencia_inversion) > 0.000001:
                ajustar_inversion_acumulada(
                    conn, diferencia_inversion,
                    concepto=f"Edición de inventario: {nombre}",
                    producto_id=producto_id,
                    cantidad=cantidad - cantidad_anterior,
                    costo_unitario=costo_compra
                )

            # Asegurar que exista la columna de fecha de modificación
            columnas = {
                fila["name"]
                for fila in conn.execute(
                    "PRAGMA table_info(productos)"
                ).fetchall()
            }

            if "fecha_modificacion" not in columnas:
                conn.execute(
                    "ALTER TABLE productos ADD COLUMN fecha_modificacion TEXT"
                )

            # Si no se seleccionó una foto nueva, conservar la anterior
            if ruta_foto_nueva is None:
                ruta_foto_nueva = actual["foto"] or ""

            # Actualizar producto SIN utilizar codigo_barra
            conn.execute("""
                UPDATE productos
                SET codigo = ?, marca = ?, nombre = ?,
                    tipo = ?, tamano = ?, costo_compra = ?,
                    precio = ?, precio_six = ?, cantidad = ?,
                    oferta = ?, descuento = ?, precio_final = ?,
                    foto = ?, fecha_modificacion = ?, empleado = ?
                WHERE id = ?
            """, (
                codigo,
                marca,
                nombre,
                tipo,
                tamano,
                costo_compra,
                precio,
                precio_six,
                cantidad,
                str(datos.get("oferta", "no")).strip(),
                descuento,
                precio_final,
                ruta_foto_nueva,
                fecha_modificacion,
                session.get("usuario", ""),
                producto_id
            ))

        return {"mensaje": "Producto actualizado correctamente."}

    except sqlite3.IntegrityError:
        return {"error": "Ese código ya pertenece a otro producto."}, 409

    except Exception:
        app.logger.exception("Error al editar el producto")
        return {"error": "No se pudo actualizar el producto."}, 500


# ==========================================
# INVENTARIO: BORRAR UN PRODUCTO
# ==========================================

@app.route(
    "/api/inventario/productos/<int:producto_id>",
    methods=["DELETE"]
)
def api_borrar_producto(producto_id):
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        with conectar() as conn:
            preparar_tabla_inversion()

            producto = conn.execute(
                "SELECT nombre, cantidad, costo_compra FROM productos WHERE id = ?",
                (producto_id,)
            ).fetchone()
 
            if producto is None:
                return {"error": "El producto no existe."}, 404

            # Obtener toda la inversión registrada para este producto.
            movimiento = conn.execute("""
                SELECT COALESCE(SUM(importe), 0) AS total
                FROM movimientos_inversion
                WHERE producto_id = ?
                """, (producto_id,)).fetchone()

            valor_invertido_producto = max(
                0.0,
                float(movimiento["total"] or 0)
            )

            # Si no hay un historial válido, utilizar
            # el valor actual de las existencias.
            if valor_invertido_producto <= 0:
                valor_invertido_producto = (
                    float(producto["cantidad"] or 0)
                    * float(producto["costo_compra"] or 0)
                )

            # Compatibilidad con productos sin historial de inversión.
            if abs(valor_invertido_producto) < 0.000001:
                valor_invertido_producto = (
                    float(producto["cantidad"] or 0) *
                    float(producto["costo_compra"] or 0)
                )

            # Descontar la inversión asociada al producto.
            ajustar_inversion_acumulada(
                conn,
                -valor_invertido_producto,
                concepto=f"Eliminación de producto: {producto['nombre']}",
                producto_id=producto_id,
                cantidad=-(int(producto["cantidad"] or 0)),
                costo_unitario=float(producto["costo_compra"] or 0)
            )

            # Eliminar el producto.
            cursor = conn.execute(
                "DELETE FROM productos WHERE id = ?",
                (producto_id,)
            )

        return {"mensaje": "Producto eliminado correctamente."}

    except Exception:
        app.logger.exception("Error al borrar el producto")
        return {"error": "No se pudo borrar el producto."}, 500


# ==========================================
# INVENTARIO: GUARDAR PRODUCTO
# ==========================================


@app.route("/api/inventario/productos", methods=["POST"])
def api_guardar_producto():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    ruta_foto = ""

    try:
        codigo = request.form.get("codigo", "").strip()
        codigo_barra = request.form.get("codigo_barra", "").strip()
        marca = request.form.get("marca", "").strip()
        nombre = request.form.get("nombre", "").strip()
        tipo = request.form.get("tipo", "").strip()
        tamano = request.form.get("tamano", "").strip()

        if not all([codigo, marca, nombre, tipo, tamano]):
            return {
                "error": "Completa todos los campos obligatorios."
            }, 400

        # ----------------------------------
        # CONVERTIR DATOS NUMÉRICOS
        # ----------------------------------

        try:
            costo_compra = float(request.form.get("costo_compra", ""))
            precio = float(request.form.get("precio", ""))
            precio_six = float(request.form.get("precio_six") or 0)
            cantidad = int(request.form.get("cantidad", "0"))
            descuento = float(request.form.get("descuento") or 0)

        except (ValueError, TypeError):
            return {
                "error": "Revisa el costo de compra, precios, cantidad y descuento."
            }, 400

        # Comprobar que los números sean válidos
        valores = [costo_compra,
            precio,
            precio_six,
            descuento
        ]

        if costo_compra < 0 or precio < 0 or precio_six < 0 or cantidad < 0:
            return {
                "error": "El costo, los precios y la cantidad no pueden ser negativos."
            }, 400

        if not all(
            __import__("math").isfinite(valor)
            for valor in valores
        ):
            return {
                "error": "Introduce cantidades numéricas válidas."
            }, 400

        if not 0 <= descuento <= 100:
            return {
                "error": "El descuento debe estar entre 0 y 100."
            }, 400
        
        precio_final = round(
            precio * (1 - descuento / 100),
            2
        )

        # ----------------------------------
        # GUARDAR FOTO DEL PRODUCTO
        # ----------------------------------

        archivo = request.files.get("foto")

        if archivo and archivo.filename:
            extension = os.path.splitext(
                archivo.filename
            )[1].lower()

            if extension not in EXTENSIONES_FOTO:
                return {
                    "error": "La foto debe ser PNG, JPG, JPEG o WEBP."
                }, 400

            nombre_seguro = secure_filename(archivo.filename)

            if not nombre_seguro:
                return {
                    "error": "El nombre del archivo de imagen no es válido."
                }, 400

            nombre_archivo = (
                f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_"
                f"{nombre_seguro}"
            )

            carpeta_fotos = os.path.join(
                app.root_path,
                "static",
                "img",
                "productos"
            )

            os.makedirs(carpeta_fotos, exist_ok=True)

            archivo.save(
                os.path.join(carpeta_fotos, nombre_archivo)
            )

            ruta_foto = f"img/productos/{nombre_archivo}"

        # ----------------------------------
        # DATOS DEL PRODUCTO
        # ----------------------------------

        data = {
            "codigo": codigo,
            "codigo_barra": codigo_barra,
            "marca": marca,
            "nombre": nombre,
            "tipo": tipo,
            "costo_compra": costo_compra,
            "tamano": tamano,
            "costo_compra": costo_compra,
            "precio": precio,
            "precio_six": precio_six,
            "cantidad": cantidad,
            "oferta": request.form.get("oferta", "").strip(),
            "descuento": descuento,
            "precio_final": precio_final,
            "foto": ruta_foto,
            "fecha_registro": datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "empleado": session.get("usuario", "")
        }

        # Crear/sembrar el saldo antes de insertar, para no contar dos veces
        # el producto nuevo en la inicialización.
        preparar_tabla_inversion()
        producto_id = insertar_producto(data)

        with conectar() as conn:
            importe_nuevo = round(costo_compra * cantidad, 2)
            ajustar_inversion_acumulada(
                conn, importe_nuevo,
                concepto=f"Alta de producto: {nombre}",
                producto_id=producto_id, cantidad=cantidad,
                costo_unitario=costo_compra
            )

        return {
            "mensaje": "Producto guardado correctamente.",
            "id": producto_id,
            "precio_final": precio_final,
            "costo_compra": costo_compra
        }, 201

    except ValueError as error:
        return {"error": str(error)}, 400

    except Exception:
        app.logger.exception("Error al guardar el producto")

        return {
            "error": (
                "No se pudo guardar el producto. "
                "Revisa la base de datos."
            )
        }, 500


# ==========================================
# VENTAS: REGISTRO DE PAGOS EN EFECTIVO
# ==========================================

def preparar_tablas_ventas():
    """Crea las tablas de ventas sin borrar información existente."""

    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ventas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                empleado TEXT NOT NULL,
                metodo_pago TEXT NOT NULL,
                total REAL NOT NULL,
                monto_recibido REAL NOT NULL,
                cambio REAL NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS detalle_ventas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                venta_id INTEGER NOT NULL,
                producto_id INTEGER,
                codigo TEXT NOT NULL,
                nombre TEXT NOT NULL,
                presentacion TEXT NOT NULL,
                cantidad INTEGER NOT NULL,
                unidades_descontadas INTEGER NOT NULL,
                precio_unitario REAL NOT NULL,
                subtotal REAL NOT NULL,

                FOREIGN KEY (venta_id)
                    REFERENCES ventas(id),

                FOREIGN KEY (producto_id)
                    REFERENCES productos(id)
                    ON DELETE SET NULL
            )
        """)

        # Actualizar estructura de la tabla ventas sin borrar datos
        columnas_ventas = [
            fila["name"]
            for fila in conn.execute(
                "PRAGMA table_info(ventas)"
            ).fetchall()
        ]

        if "efectivo" not in columnas_ventas:
            conn.execute(
                "ALTER TABLE ventas ADD COLUMN efectivo REAL DEFAULT 0"
            )

        if "tarjeta" not in columnas_ventas:
            conn.execute(
                "ALTER TABLE ventas ADD COLUMN tarjeta REAL DEFAULT 0"
            )

        # Actualizar estructura de detalle_ventas
        columnas_detalle = [
            fila["name"]
            for fila in conn.execute(
                "PRAGMA table_info(detalle_ventas)"
            ).fetchall()
        ]

        if "producto_id" not in columnas_detalle:
            conn.execute(
                "ALTER TABLE detalle_ventas ADD COLUMN producto_id INTEGER"
            )

        if "unidades_descontadas" not in columnas_detalle:
            conn.execute(
                "ALTER TABLE detalle_ventas ADD COLUMN unidades_descontadas INTEGER DEFAULT 0"
            )

        if "precio_unitario" not in columnas_detalle:
            conn.execute(
                "ALTER TABLE detalle_ventas ADD COLUMN precio_unitario REAL DEFAULT 0"
            )

        print("COLUMNAS ACTUALES DE VENTAS:")
        print([
            fila["name"]
            for fila in conn.execute("PRAGMA table_info(ventas)").fetchall()
        ])


# ==========================================
# INVENTARIO: AGREGAR COSTO DE COMPRA
# ==========================================

def preparar_costo_compra_productos():
    """Agrega el costo de compra sin borrar productos existentes."""

    with conectar() as conn:

        columnas = {
            fila["name"]
            for fila in conn.execute(
                "PRAGMA table_info(productos)"
            ).fetchall()
        }

        if "costo_compra" not in columnas:
            conn.execute("""
                ALTER TABLE productos
                ADD COLUMN costo_compra REAL NOT NULL DEFAULT 0
            """)

        conn.commit()


# ==========================================
# CAJA: PREPARAR TABLAS Y RELACIONAR VENTAS
# ==========================================
CAJA_GENERAL = "GENERAL"
def preparar_tablas_caja():
    preparar_tablas_ventas()

    with conectar() as conn:

        # Relacionar cada venta con una caja.
        columnas = {
            fila["name"]
            for fila in conn.execute(
                "PRAGMA table_info(ventas)"
            ).fetchall()
        }

        if "caja_id" not in columnas:
            conn.execute(
                "ALTER TABLE ventas ADD COLUMN caja_id INTEGER"
            )

        # Crear tabla de cajas.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cierres_caja (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL,
                fecha_apertura TEXT NOT NULL,
                fecha_cierre TEXT,
                estado TEXT NOT NULL DEFAULT 'abierto',
                total_efectivo REAL NOT NULL DEFAULT 0,
                total_tarjeta REAL NOT NULL DEFAULT 0,
                total_sistema REAL NOT NULL DEFAULT 0,
                dinero_contado REAL NOT NULL DEFAULT 0,
                dotacion REAL NOT NULL DEFAULT 0,
                retiro REAL NOT NULL DEFAULT 0,
                diferencia REAL NOT NULL DEFAULT 0
            )
        """)

        # Agregar dotación inicial sin borrar los registros anteriores.
        columnas = {
            fila["name"]
            for fila in conn.execute(
                "PRAGMA table_info(cierres_caja)"
            ).fetchall()
        }

        if "dotacion_inicial" not in columnas:
            conn.execute("""
                ALTER TABLE cierres_caja
                ADD COLUMN dotacion_inicial REAL NOT NULL DEFAULT 0
            """)

        # Auditoría: conserva quién abrió y quién cerró cada caja.
        if "abierta_por" not in columnas:
            conn.execute("""
                ALTER TABLE cierres_caja
                ADD COLUMN abierta_por TEXT NOT NULL DEFAULT ''
            """)
        if "cerrada_por" not in columnas:
            conn.execute("""
                ALTER TABLE cierres_caja
                ADD COLUMN cerrada_por TEXT NOT NULL DEFAULT ''
            """)


# ==========================================
# VENTA DEL DÍA: PREPARAR TABLAS
# ==========================================


def preparar_tablas_venta_dia():

    preparar_tablas_ventas()

    with conectar() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS cierres_venta_dia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL,
                fecha TEXT NOT NULL,
                total_vendido REAL NOT NULL DEFAULT 0,
                productos_vendidos INTEGER NOT NULL DEFAULT 0,
                operaciones INTEGER NOT NULL DEFAULT 0,
                fecha_cierre TEXT NOT NULL,
                UNIQUE(usuario, fecha)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS cierres_venta_dia_detalle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cierre_id INTEGER NOT NULL,
                producto_id INTEGER,
                codigo TEXT,
                nombre TEXT NOT NULL,
                seccion TEXT NOT NULL,
                presentacion TEXT NOT NULL,
                cantidad INTEGER NOT NULL,
                unidades INTEGER NOT NULL,
                total_vendido REAL NOT NULL,
                FOREIGN KEY (cierre_id)
                    REFERENCES cierres_venta_dia(id)
            )
        """)

        columnas = {
            f["name"]
            for f in conn.execute(
                "PRAGMA table_info(cierres_venta_dia)"
            ).fetchall()
        }

        if "estado" not in columnas:
            conn.execute("""
                ALTER TABLE cierres_venta_dia
                ADD COLUMN estado TEXT NOT NULL DEFAULT 'cerrado'
            """)

        if "version" not in columnas:
            conn.execute("""
                ALTER TABLE cierres_venta_dia
                ADD COLUMN version INTEGER NOT NULL DEFAULT 1
            """)

        # Historial de versiones de los cierres.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS historial_cierres_venta_dia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cierre_id INTEGER NOT NULL,
                usuario TEXT NOT NULL,
                fecha TEXT NOT NULL,
                version INTEGER NOT NULL,
                total_vendido REAL NOT NULL,
                productos_vendidos INTEGER NOT NULL,
                operaciones INTEGER NOT NULL,
                fecha_cierre TEXT NOT NULL,
                fecha_archivo TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS historial_cierres_venta_dia_detalle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                historial_id INTEGER NOT NULL,
                producto_id INTEGER,
                codigo TEXT,
                nombre TEXT NOT NULL,
                seccion TEXT NOT NULL,
                presentacion TEXT NOT NULL,
                cantidad INTEGER NOT NULL,
                unidades INTEGER NOT NULL,
                total_vendido REAL NOT NULL,
                FOREIGN KEY (historial_id)
                    REFERENCES historial_cierres_venta_dia(id)
            )
        """)

        # Registro de cierres y reaperturas.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS movimientos_venta_dia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL,
                fecha TEXT NOT NULL,
                accion TEXT NOT NULL,
                motivo TEXT DEFAULT '',
                fecha_movimiento TEXT NOT NULL
            )
        """)


def es_administrador():
    return session.get("rol") == "admin"



# El día operativo comienza a la 1:00 AM.
HORA_CORTE_VENTA_DIA = 1


def rango_fecha_operativa(fecha):
    """Devuelve el intervalo [01:00 de fecha, 01:00 del día siguiente)."""
    dia = datetime.strptime(fecha, "%Y-%m-%d")
    inicio = dia.replace(hour=HORA_CORTE_VENTA_DIA, minute=0, second=0)
    fin = inicio + timedelta(days=1)
    return inicio.strftime("%Y-%m-%d %H:%M:%S"), fin.strftime("%Y-%m-%d %H:%M:%S")


def fecha_operativa_actual(ahora=None):
    ahora = ahora or datetime.now()
    if ahora.hour < HORA_CORTE_VENTA_DIA:
        return (ahora.date() - timedelta(days=1)).strftime("%Y-%m-%d")
    return ahora.strftime("%Y-%m-%d")


def consultar_ventas_por_fecha(conn, usuario, fecha):
    inicio, fin = rango_fecha_operativa(fecha)
    return conn.execute("""
        SELECT
            d.producto_id,
            d.codigo,
            d.nombre,
            COALESCE(p.tipo, 'Sin sección') AS seccion,
            d.presentacion,
            SUM(d.cantidad) AS cantidad,
            SUM(d.unidades_descontadas) AS unidades,
            ROUND(SUM(d.subtotal), 2) AS total_vendido
        FROM detalle_ventas d
        INNER JOIN ventas v ON v.id = d.venta_id
        LEFT JOIN productos p ON p.id = d.producto_id
        WHERE v.empleado = ?
          AND datetime(v.fecha) >= datetime(?)
          AND datetime(v.fecha) < datetime(?)
        GROUP BY
            d.producto_id,
            d.codigo,
            d.nombre,
            COALESCE(p.tipo, 'Sin sección'),
            d.presentacion
        ORDER BY d.nombre COLLATE NOCASE
    """, (usuario, inicio, fin)).fetchall()


def cerrar_venta_dia_automaticamente(usuario, fecha):
    """Cierra un día operativo si aún no existe un cierre; es idempotente."""
    preparar_tablas_venta_dia()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conectar() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existente = conn.execute("""
            SELECT id, estado FROM cierres_venta_dia
            WHERE usuario = ? AND fecha = ?
        """, (usuario, fecha)).fetchone()
        if existente and existente["estado"] == "cerrado":
            return False

        filas = consultar_ventas_por_fecha(conn, usuario, fecha)
        if not filas:
            app.logger.info(
                "Cierre automático omitido: no hay ventas para %s",
                fecha
            )
            return False
        total = round(sum(float(f["total_vendido"] or 0) for f in filas), 2)
        unidades = sum(int(f["unidades"] or 0) for f in filas)
        inicio, fin = rango_fecha_operativa(fecha)
        operaciones = conn.execute("""
            SELECT COUNT(*) FROM ventas
            WHERE empleado = ?
              AND datetime(fecha) >= datetime(?)
              AND datetime(fecha) < datetime(?)
        """, (usuario, inicio, fin)).fetchone()[0]

        if existente:
            cierre_id = existente["id"]
            conn.execute("""
                UPDATE cierres_venta_dia SET total_vendido=?, productos_vendidos=?,
                    operaciones=?, fecha_cierre=?, estado='cerrado', version=version+1
                WHERE id=?
            """, (total, unidades, operaciones, ahora, cierre_id))
            conn.execute("DELETE FROM cierres_venta_dia_detalle WHERE cierre_id=?", (cierre_id,))
        else:
            cur = conn.execute("""
                INSERT INTO cierres_venta_dia
                (usuario, fecha, total_vendido, productos_vendidos, operaciones, fecha_cierre, estado, version)
                VALUES (?, ?, ?, ?, ?, ?, 'cerrado', 1)
            """, (usuario, fecha, total, unidades, operaciones, ahora))
            cierre_id = cur.lastrowid

        for f in filas:
            conn.execute("""
                INSERT INTO cierres_venta_dia_detalle
                (cierre_id, producto_id, codigo, nombre, seccion, presentacion, cantidad, unidades, total_vendido)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (cierre_id, f["producto_id"], f["codigo"], f["nombre"], f["seccion"],
                  f["presentacion"], f["cantidad"], f["unidades"], f["total_vendido"]))

        conn.execute("""
            INSERT INTO movimientos_venta_dia (usuario, fecha, accion, motivo, fecha_movimiento)
            VALUES (?, ?, 'cierre automático', 'Cierre automático a la 1:00 AM', ?)
        """, (usuario, fecha, ahora))
    app.logger.info("Cierre automático de Venta del Día: usuario=%s fecha=%s", usuario, fecha)
    return True


def revisar_cierre_automatico_venta_dia():
    """Al iniciar y periódicamente, cierra el día anterior si pasó la 1 AM."""
    ahora = datetime.now()
    if ahora.hour < HORA_CORTE_VENTA_DIA:
        return
    fecha_a_cerrar = (ahora.date() - timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        # El cierre del módulo Venta del Día se realiza para la cuenta admin,
        # igual que el cierre manual existente.
        cerrar_venta_dia_automaticamente("admin", fecha_a_cerrar)
    except Exception:
        app.logger.exception("Falló el cierre automático de Venta del Día")


def iniciar_monitor_cierre_venta_dia():
    revisar_cierre_automatico_venta_dia()  # Recupera cierres si la app estuvo apagada.
    def monitor():
        while True:
            threading.Event().wait(60)
            revisar_cierre_automatico_venta_dia()
    threading.Thread(target=monitor, daemon=True, name="cierre-venta-dia").start()



def obtener_caja_abierta(usuario=None):
    preparar_tablas_caja()

    with conectar() as conn:
        caja = conn.execute("""
            SELECT *
            FROM cierres_caja
            WHERE usuario = ?
              AND estado = 'abierto'
            ORDER BY id DESC
            LIMIT 1
        """, (CAJA_GENERAL,)).fetchone()

    return dict(caja) if caja else None


# ==========================================
# CAJA: CONSULTAR ESTADO
# ==========================================

@app.route("/api/caja/actual", methods=["GET"])
def api_caja_actual():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401
    if session.get("rol") not in {"admin", "ventas"}:
        return {"error": "Solo el área de ventas puede consultar la caja."}, 403

    try:
        caja = obtener_caja_abierta(session["usuario"])
        return {"caja": caja}

    except Exception:
        app.logger.exception("Error consultando la caja")
        return {"error": "No se pudo consultar la caja."}, 500


# ==========================================
# CAJA: ABRIR
# ==========================================
@app.route("/api/caja/abrir", methods=["POST"])
def api_abrir_caja():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if session.get("rol") not in {"admin", "ventas"}:
        return {"error": "Solo el administrador o un empleado de ventas puede abrir la caja general."}, 403

    try:
        datos = request.get_json(silent=True) or {}
        dotacion_inicial = float(datos.get("dotacion_inicial", 0))

        import math

        if not math.isfinite(dotacion_inicial) or dotacion_inicial < 0:
            return {"error": "La dotación inicial no es válida."}, 400

        preparar_tablas_caja()

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            existente = conn.execute("""
                SELECT id
                FROM cierres_caja
                WHERE usuario = ? AND estado = 'abierto'
                LIMIT 1
            """, (CAJA_GENERAL,)).fetchone()

            if existente:
                return {
                    "error": "La caja general ya está abierta.",
                    "caja_id": existente["id"]
                }, 409

            fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            cursor = conn.execute("""
                INSERT INTO cierres_caja (
                    usuario,
                    fecha_apertura,
                    estado,
                    dotacion_inicial,
                    dotacion,
                    abierta_por,
                    cerrada_por
                )
                VALUES (?, ?, 'abierto', ?, ?, ?, '')
            """, (
                CAJA_GENERAL,
                fecha,
                dotacion_inicial,
                dotacion_inicial,
                session.get("usuario", "")
            ))

            caja_id = cursor.lastrowid

        return {
            "mensaje": "Caja general abierta correctamente.",
            "caja_id": caja_id,
            "dotacion_inicial": dotacion_inicial,
            "fecha_apertura": fecha,
            "abierta_por": session.get("usuario", "")
        }, 201

    except (ValueError, TypeError):
        return {"error": "Introduce una dotación inicial válida."}, 400

    except Exception:
        app.logger.exception("Error abriendo caja general")
        return {"error": "No se pudo abrir la caja general."}, 500



# ==========================================
# CAJA: CONSULTAR TOTALES
# ==========================================

@app.route("/api/caja/resumen", methods=["GET"])
def api_resumen_caja():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401
    if session.get("rol") not in {"admin", "ventas"}:
        return {"error": "Solo el área de ventas puede consultar la caja."}, 403

    try:
        caja = obtener_caja_abierta()

        if not caja:
            return {"error": "No hay una caja abierta."}, 404

        with conectar() as conn:
            efectivo = conn.execute("""
                SELECT COALESCE(SUM(total), 0)
                FROM ventas
                WHERE caja_id = ?
                  AND metodo_pago = 'Efectivo'
            """, (caja["id"],)).fetchone()[0]

            tarjeta = conn.execute("""
                SELECT COALESCE(SUM(total), 0)
                FROM ventas
                WHERE caja_id = ?
                  AND metodo_pago LIKE 'Tarjeta%'
            """, (caja["id"],)).fetchone()[0]

            vouchers = conn.execute("""
                SELECT COUNT(*)
                FROM ventas
                WHERE caja_id = ?
                  AND metodo_pago LIKE 'Tarjeta%'
            """, (caja["id"],)).fetchone()[0]

        efectivo = round(float(efectivo or 0), 2)
        tarjeta = round(float(tarjeta or 0), 2)

        return {
            "caja": caja,
            "efectivo": efectivo,
            "tarjeta": tarjeta,
            "total": round(efectivo + tarjeta, 2),
            "vouchers": vouchers
        }

    except Exception:
        app.logger.exception("Error calculando resumen de caja")
        return {"error": "No se pudo calcular el resumen."}, 500

# ==========================================
# CAJA: GENERAR REPORTE PDF
# ==========================================

@app.route("/api/caja/reporte", methods=["POST"])
def api_generar_reporte_caja():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    datos = request.get_json(silent=True) or {}

    try:
        # Obtener información del reporte.
        efectivo = float(datos.get("efectivo", 0))
        tarjeta = float(datos.get("tarjeta", 0))
        total = float(datos.get("total", 0))
        contado = float(datos.get("contado", 0))
        dotacion = float(datos.get("dotacion", 0))
        diferencia = float(datos.get("diferencia", 0))
        retiro = float(datos.get("retiro", 0))
        vouchers = int(datos.get("vouchers", 0))

        import math

        valores = [
            efectivo, tarjeta, total, contado,
            dotacion, diferencia, retiro
        ]

        if not all(math.isfinite(v) for v in valores):
            raise ValueError("Los importes del reporte no son válidos.")

        # Crear PDF en memoria.
        memoria = BytesIO()

        documento = SimpleDocTemplate(
            memoria,
            pagesize=letter,
            rightMargin=20 * mm,
            leftMargin=20 * mm,
            topMargin=20 * mm,
            bottomMargin=20 * mm
        )

        estilos = getSampleStyleSheet()
        contenido = []

        contenido.append(Paragraph(
            "SISTEMA DE VENTAS - CANCÚN",
            estilos["Title"]
        ))

        contenido.append(Paragraph(
            "REPORTE DE CORTE DE CAJA",
            estilos["Heading2"]
        ))

        contenido.append(Spacer(1, 10 * mm))

        contenido.append(Paragraph(
            f"Empleado: {session.get('usuario', '')}",
            estilos["Normal"]
        ))

        contenido.append(Paragraph(
            "Fecha: " + datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            estilos["Normal"]
        ))

        contenido.append(Spacer(1, 8 * mm))

        filas = [
            ["CONCEPTO", "IMPORTE"],
            ["Ventas en efectivo", f"${efectivo:,.2f}"],
            ["Ventas con tarjeta", f"${tarjeta:,.2f}"],
            ["Total de ventas", f"${total:,.2f}"],
            ["Vouchers ingresados", str(vouchers)],
            ["Dinero contado en caja", f"${contado:,.2f}"],
            ["Dotación", f"${dotacion:,.2f}"],
            ["Diferencia", f"${diferencia:,.2f}"],
            ["Retiro", f"${retiro:,.2f}"]
        ]

        tabla = Table(filas, colWidths=[100 * mm, 60 * mm])

        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#164E70")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                colors.white,
                colors.HexColor("#EAF1F7")
            ]),
            ("PADDING", (0, 0), (-1, -1), 8),
        ]))

        contenido.append(tabla)

        documento.build(contenido)
        memoria.seek(0)

        archivo_base64 = base64.b64encode(
            memoria.getvalue()
        ).decode("ascii")

        nombre = (
            "Corte_Caja_" +
            datetime.now().strftime("%Y%m%d_%H%M%S") +
            ".pdf"
        )

        return {
            "nombre": nombre,
            "contenido": archivo_base64
        }

    except (ValueError, TypeError) as error:
        return {"error": str(error)}, 400

    except Exception:
        app.logger.exception("Error generando corte de caja")
        return {"error": "No se pudo generar el reporte PDF."}, 500

# ==========================================
# CAJA: CERRAR
# ==========================================
@app.route("/api/caja/cerrar", methods=["POST"])
def api_cerrar_caja():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if session.get("rol") not in {"admin", "ventas"}:
        return {"error": "Solo el administrador o un empleado de ventas puede cerrar la caja general."}, 403

    datos = request.get_json(silent=True) or {}

    try:
        contado = float(datos.get("dinero_contado", 0))
        retiro = float(datos.get("retiro", 0))

        import math

        if not all(math.isfinite(v) for v in [contado, retiro]):
            raise ValueError("Los importes no son válidos.")

        if contado < 0 or retiro < 0:
            raise ValueError("Los importes no pueden ser negativos.")

        if retiro > contado:
            raise ValueError(
                "El retiro no puede ser mayor que el dinero contado."
            )

        preparar_tablas_caja()

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            caja = conn.execute("""
                SELECT *
                FROM cierres_caja
                WHERE usuario = ?
                  AND estado = 'abierto'
                ORDER BY id DESC
                LIMIT 1
            """, (CAJA_GENERAL,)).fetchone()

            if not caja:
                return {"error": "No hay una caja abierta."}, 404

            efectivo = conn.execute("""
                SELECT COALESCE(SUM(total), 0)
                FROM ventas
                WHERE caja_id = ?
                  AND metodo_pago = 'Efectivo'
            """, (caja["id"],)).fetchone()[0]

            tarjeta = conn.execute("""
                SELECT COALESCE(SUM(total), 0)
                FROM ventas
                WHERE caja_id = ?
                  AND metodo_pago LIKE 'Tarjeta%'
            """, (caja["id"],)).fetchone()[0]

            efectivo = round(float(efectivo or 0), 2)
            tarjeta = round(float(tarjeta or 0), 2)
            total = round(efectivo + tarjeta, 2)

            # Recuperar la dotación que se capturó al abrir.
            dotacion_inicial = round(
                float(caja["dotacion_inicial"] or 0), 2
            )

            # Dinero esperado antes del retiro.
            esperado = round(dotacion_inicial + efectivo, 2)

            # Diferencia entre el dinero físico y el esperado.
            diferencia = round(contado - esperado, 2)

            # Dinero que quedará en caja después del retiro.
            nueva_dotacion = round(contado - retiro, 2)

            fecha_cierre = datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            conn.execute("""
                UPDATE cierres_caja
                SET fecha_cierre = ?,
                    estado = 'cerrado',
                    total_efectivo = ?,
                    total_tarjeta = ?,
                    total_sistema = ?,
                    dinero_contado = ?,
                    dotacion = ?,
                    retiro = ?,
                    diferencia = ?,
                    cerrada_por = ?
                WHERE id = ? AND estado = 'abierto'
            """, (
                fecha_cierre,
                efectivo,
                tarjeta,
                total,
                contado,
                nueva_dotacion,
                retiro,
                diferencia,
                session.get("usuario", ""),
                caja["id"]
            ))

        return {
            "mensaje": "Caja cerrada correctamente.",
            "efectivo": efectivo,
            "tarjeta": tarjeta,
            "total": total,
            "dotacion_inicial": dotacion_inicial,
            "dinero_contado": contado,
            "retiro": retiro,
            "nueva_dotacion": nueva_dotacion,
            "diferencia": diferencia,
            "cerrada_por": session.get("usuario", "")
        }

    except (ValueError, TypeError) as error:
        return {"error": str(error)}, 400

    except Exception:
        app.logger.exception("Error cerrando caja")
        return {"error": "No se pudo cerrar la caja."}, 500


# ==========================================
# RUTAS DE COBRO Y APLICACIÓN DE REGLAS DE PRECIOS
# ==========================================

@app.route("/api/ventas/efectivo", methods=["POST"])
def api_registrar_venta_efectivo():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    # Obtener caja abierta
    caja = obtener_caja_abierta()

    if not caja:
        return {"error": "No hay una caja abierta."}, 400

    caja_id = caja["id"]

    datos = request.get_json(silent=True) or {}

    try:
        monto_recibido = float(datos.get("monto_recibido", 0))
    except (ValueError, TypeError):
        return {"error": "El monto recibido no es válido."}, 400

    items_carrito = datos.get("productos", [])

    if not items_carrito:
        return {"error": "El carrito está vacío."}, 400

    if monto_recibido <= 0:
        return {"error": "El monto recibido debe ser mayor a cero."}, 400

    total_calculado = 0
    detalles_procesados = []

    with conectar() as conn:

        # Validar productos y calcular total
        for item in items_carrito:

            prod_id = item.get("id")
            presentacion = item.get("presentacion", "unidad")

            try:
                cantidad = int(item.get("cantidad", 1))
            except (ValueError, TypeError):
                return {"error": "La cantidad no es válida."}, 400

            if cantidad <= 0:
                return {"error": "La cantidad debe ser mayor a cero."}, 400

            prod_db = conn.execute(
                "SELECT * FROM productos WHERE id = ?",
                (prod_id,)
            ).fetchone()

            if not prod_db:
                return {
                    "error": f"Producto con ID {prod_id} no encontrado."
                }, 400

            prod_dict = dict(prod_db)

            if presentacion == "six":
                precio_unitario = float(
                    prod_dict.get("precio_six") or 0
                )
                unidades_descontadas = cantidad * 6
            else:
                precio_unitario = float(
                    calcular_precio_con_regla(prod_dict)
                )
                unidades_descontadas = cantidad

            stock_actual = int(prod_dict.get("cantidad") or 0)

            if stock_actual < unidades_descontadas:
                return {
                    "error": (
                        f"Stock insuficiente para "
                        f"{prod_dict.get('nombre')}. "
                        f"Disponible: {stock_actual} unidades."
                    )
                }, 400

            subtotal = precio_unitario * cantidad
            total_calculado += subtotal

            detalles_procesados.append({
                "id": prod_id,
                "codigo": prod_dict.get("codigo"),
                "nombre": prod_dict.get("nombre"),
                "presentacion": presentacion,
                "cantidad": cantidad,
                "unidades_descontadas": unidades_descontadas,
                "precio": precio_unitario,
                "subtotal": subtotal
            })

        if monto_recibido < total_calculado:
            return {
                "error": "El monto recibido es insuficiente."
            }, 400

        cambio = monto_recibido - total_calculado

        # Registrar venta asociada a la caja abierta
        cursor = conn.execute("""
            INSERT INTO ventas (
                fecha,
                empleado,
                metodo_pago,
                total,
                monto_recibido,
                cambio,
                efectivo,
                tarjeta,
                caja_id
            )
            VALUES (
                datetime('now', 'localtime'),
                ?,
                'Efectivo',
                ?,
                ?,
                ?,
                ?,
                0,
                ?
            )
        """, (
            session.get("usuario"),
            total_calculado,
            monto_recibido,
            cambio,
            total_calculado,
            caja_id
        ))

        venta_id = cursor.lastrowid

        # Registrar detalles y descontar inventario
        for det in detalles_procesados:

            conn.execute("""
                INSERT INTO detalle_ventas (
                    venta_id,
                    producto_id,
                    codigo,
                    nombre,
                    presentacion,
                    cantidad,
                    unidades_descontadas,
                    precio_unitario,
                    subtotal
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                venta_id,
                det["id"],
                det["codigo"],
                det["nombre"],
                det["presentacion"],
                det["cantidad"],
                det["unidades_descontadas"],
                det["precio"],
                det["subtotal"]
            ))

            conn.execute("""
                UPDATE productos
                SET cantidad = cantidad - ?
                WHERE id = ?
            """, (
                det["unidades_descontadas"],
                det["id"]
            ))

        conn.commit()

    return {
        "venta_id": venta_id,
        "total": round(total_calculado, 2),
        "cambio": round(cambio, 2)
    }, 200


# ==========================================
# MERCADO PAGO POINT - CREAR ORDEN
# ==========================================
MP_POINT_TERMINAL_ID = "NEWLAND_N950__N950NCD600118610"


@app.route("/api/ventas/tarjeta", methods=["POST"])
def api_registrar_venta_tarjeta():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if not MP_ACCESS_TOKEN:
        return {"error": "No está configurado MP_ACCESS_TOKEN."}, 500

    caja = obtener_caja_abierta()

    if not caja:
        return {"error": "No hay una caja abierta."}, 400

    datos = request.get_json(silent=True) or {}
    items_carrito = datos.get("productos", [])

    if not items_carrito:
        return {"error": "El carrito está vacío."}, 400

    total_calculado = 0.0
    detalles_procesados = []

    try:
        # 1. Validar productos y calcular el total
        with conectar() as conn:

            for item in items_carrito:

                prod_id = item.get("id")
                presentacion = item.get("presentacion", "unidad")

                try:
                    cantidad = int(item.get("cantidad", 1))
                except (ValueError, TypeError):
                    return {
                        "error": "La cantidad no es válida."
                    }, 400

                if cantidad <= 0:
                    return {
                        "error": "La cantidad debe ser mayor a cero."
                    }, 400

                prod_db = conn.execute(
                    "SELECT * FROM productos WHERE id = ?",
                    (prod_id,)
                ).fetchone()

                if not prod_db:
                    return {
                        "error": f"Producto con ID {prod_id} no encontrado."
                    }, 400

                prod_dict = dict(prod_db)

                if presentacion == "six":
                    precio_unitario = float(
                        prod_dict.get("precio_six") or 0
                    )
                    unidades_descontadas = cantidad * 6
                else:
                    precio_unitario = float(
                        calcular_precio_con_regla(prod_dict)
                    )
                    unidades_descontadas = cantidad

                stock_actual = int(
                    prod_dict.get("cantidad") or 0
                )

                if stock_actual < unidades_descontadas:
                    return {
                        "error": (
                            f"Stock insuficiente para "
                            f"{prod_dict.get('nombre')}. "
                            f"Disponible: {stock_actual} unidades."
                        )
                    }, 400

                subtotal = precio_unitario * cantidad
                total_calculado += subtotal

                detalles_procesados.append({
                    "id": prod_id,
                    "codigo": prod_dict.get("codigo"),
                    "nombre": prod_dict.get("nombre"),
                    "presentacion": presentacion,
                    "cantidad": cantidad,
                    "unidades_descontadas": unidades_descontadas,
                    "precio": precio_unitario,
                    "subtotal": subtotal
                })

        if total_calculado <= 0:
            return {
                "error": "El total de la venta debe ser mayor a cero."
            }, 400

        # 2. Crear la orden en Mercado Pago
        external_reference = secrets.token_urlsafe(16)
        idempotency_key = secrets.token_urlsafe(24)

        payload = {
            "type": "point",
            "external_reference": external_reference,
            "description": "Venta Sistema de Ventas Cancun",
            "transactions": {
                "payments": [
                    {
                        "amount": f"{total_calculado:.2f}"
                    }
                ]
            },
            "config": {
                "point": {
                    "terminal_id": MP_POINT_TERMINAL_ID
                }
            }
        }

        respuesta_mp = requests.post(
            "https://api.mercadopago.com/v1/orders",
            headers={
                "Authorization": f"Bearer {MP_ACCESS_TOKEN}",
                "Content-Type": "application/json",
                "X-Idempotency-Key": idempotency_key
            },
            json=payload,
            timeout=30
        )

        respuesta_mp.raise_for_status()
        orden_mp = respuesta_mp.json()

        orden_mp_id = orden_mp.get("id")

        if not orden_mp_id:
            app.logger.error(
                "Mercado Pago no devolvió ID de orden: %s",
                orden_mp
            )

            return {
                "error": "Mercado Pago no devolvió el ID de la orden."
            }, 502

        # 3. Guardar orden local como pendiente
        with conectar() as conn:

            conn.execute("""
                INSERT INTO ordenes_point (
                    orden_mp_id,
                    estado,
                    estado_detalle,
                    total,
                    productos_json,
                    empleado,
                    caja_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                orden_mp_id,
                orden_mp.get("status", "created"),
                orden_mp.get("status_detail", "created"),
                total_calculado,
                json.dumps(
                    detalles_procesados,
                    ensure_ascii=False
                ),
                session.get("usuario"),
                caja["id"]
            ))

        app.logger.info(
            "Orden Point creada: %s | Total: %.2f",
            orden_mp_id,
            total_calculado
        )

        return {
            "orden_id": orden_mp_id,
            "total": round(total_calculado, 2),
            "estado": orden_mp.get("status", "created"),
            "estado_detalle": orden_mp.get(
                "status_detail",
                "created"
            ),
            "mensaje": (
                "Orden creada. Esperando confirmación del pago."
            )
        }, 202

    except requests.exceptions.HTTPError as e:

        respuesta_error = e.response

        try:
            detalle_mp = respuesta_error.json()
        except Exception:
            detalle_mp = respuesta_error.text

        app.logger.error(
            "Mercado Pago HTTP %s: %s",
            respuesta_error.status_code,
            detalle_mp
        )

        return {
            "error": "Mercado Pago rechazó la orden.",
            "codigo_http": respuesta_error.status_code,
            "detalle": detalle_mp
        }, 502

    except requests.exceptions.RequestException:

        app.logger.exception(
            "Error de conexión con Mercado Pago"
        )

        return {
            "error": "No se pudo conectar con Mercado Pago."
        }, 502

    except Exception:

        app.logger.exception(
            "Error creando orden Point"
        )

        return {
            "error": (
                "Ocurrió un error al crear la orden de pago."
            )
        }, 500

# ==========================================
# MERCADO PAGO POINT - CONSULTAR Y CONFIRMAR
# ==========================================

@app.route(
    "/api/ventas/tarjeta/estado/<string:orden_id>",
    methods=["GET"]
)
def api_estado_orden_point(orden_id):

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if not MP_ACCESS_TOKEN:
        return {"error": "No está configurado MP_ACCESS_TOKEN."}, 500

    try:
        # Consultar la orden directamente en Mercado Pago.
        respuesta_mp = requests.get(
            f"https://api.mercadopago.com/v1/orders/{orden_id}",
            headers={
                "Authorization": f"Bearer {MP_ACCESS_TOKEN}"
            },
            timeout=30
        )

        respuesta_mp.raise_for_status()
        orden_mp = respuesta_mp.json()
        app.logger.warning("RESPUESTA COMPLETA MERCADO PAGO: %s", orden_mp)

        estado_mp = orden_mp.get("status", "unknown")
        detalle_mp = orden_mp.get("status_detail", "")

        pagos = (
            orden_mp.get("transactions", {}).get("payments", [])
        )

        pago = pagos[0] if pagos else {}
        estado_pago = pago.get("status", "")
        detalle_pago = pago.get("status_detail", "")

        # Actualizar estado local aunque todavía no esté pagada.
        with conectar() as conn:
            orden_local = conn.execute("""
                SELECT *
                FROM ordenes_point
                WHERE orden_mp_id = ?
            """, (orden_id,)).fetchone()

            if not orden_local:
                return {"error": "La orden no existe en el sistema."}, 404

            if orden_local["venta_id"]:
                return {
                    "estado": "approved",
                    "venta_id": orden_local["venta_id"],
                    "total": orden_local["total"],
                    "mensaje": "La venta ya fue registrada."
                }, 200

            conn.execute("""
                UPDATE ordenes_point
                SET estado = ?,
                    estado_detalle = ?,
                    fecha_actualizacion = datetime('now', 'localtime')
                WHERE orden_mp_id = ?
            """, (
                estado_mp,
                detalle_mp or detalle_pago,
                orden_id
            ))

        # No registrar la venta hasta confirmar pago procesado/acreditado.
        pago_confirmado = (
            estado_mp == "processed"
            and estado_pago == "processed"
            and detalle_pago == "accredited"
        )

        if not pago_confirmado:
            return {
                "estado": estado_mp,
                "estado_detalle": detalle_mp or detalle_pago,
                "mensaje": "El pago todavía no está confirmado."
            }, 200

        # Registrar venta de forma idempotente.
        with conectar() as conn:

            conn.execute("BEGIN IMMEDIATE")

            orden_local = conn.execute("""
                SELECT *
                FROM ordenes_point
                WHERE orden_mp_id = ?
            """, (orden_id,)).fetchone()

            if not orden_local:
                return {"error": "No se encontró la orden local."}, 404

            if orden_local["venta_id"]:
                return {
                    "estado": "approved",
                    "venta_id": orden_local["venta_id"],
                    "total": orden_local["total"],
                    "mensaje": "La venta ya estaba registrada."
                }, 200

            detalles = json.loads(orden_local["productos_json"])
            total = float(orden_local["total"])

            # Verificar stock nuevamente antes de registrar.
            for det in detalles:
                prod = conn.execute("""
                    SELECT cantidad
                    FROM productos
                    WHERE id = ?
                """, (det["id"],)).fetchone()

                if not prod:
                    return {
                        "error": f"Producto {det['nombre']} ya no existe."
                    }, 409

                if int(prod["cantidad"] or 0) < int(
                    det["unidades_descontadas"]
                ):
                    return {
                        "error": (
                            "El pago fue aprobado, pero el inventario "
                            "cambió y no hay existencias suficientes. "
                            "Requiere revisión administrativa."
                        ),
                        "estado_pago": "approved",
                        "orden_id": orden_id
                    }, 409

            metodo_pago_str = "Tarjeta Mercado Pago (Point)"

            cursor = conn.execute("""
                INSERT INTO ventas (
                    fecha,
                    total,
                    metodo_pago,
                    monto_recibido,
                    cambio,
                    efectivo,
                    tarjeta,
                    empleado,
                    caja_id
                )
                VALUES (
                    datetime('now', 'localtime'),
                    ?, ?, ?, 0, 0, ?, ?, ?
                )
            """, (
                total,
                metodo_pago_str,
                total,
                total,
                orden_local["empleado"],
                orden_local["caja_id"]
            ))

            venta_id = cursor.lastrowid

            for det in detalles:

                conn.execute("""
                    INSERT INTO detalle_ventas (
                        venta_id,
                        producto_id,
                        codigo,
                        nombre,
                        presentacion,
                        cantidad,
                        unidades_descontadas,
                        precio_unitario,
                        subtotal
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    venta_id,
                    det["id"],
                    det["codigo"],
                    det["nombre"],
                    det["presentacion"],
                    det["cantidad"],
                    det["unidades_descontadas"],
                    det["precio"],
                    det["subtotal"]
                ))

                conn.execute("""
                    UPDATE productos
                    SET cantidad = cantidad - ?
                    WHERE id = ?
                """, (
                    det["unidades_descontadas"],
                    det["id"]
                ))

            conn.execute("""
                UPDATE ordenes_point
                SET venta_id = ?,
                    estado = 'processed',
                    estado_detalle = 'accredited',
                    fecha_actualizacion = datetime('now', 'localtime')
                WHERE orden_mp_id = ?
                  AND venta_id IS NULL
            """, (venta_id, orden_id))

            conn.commit()

        return {
            "estado": "approved",
            "venta_id": venta_id,
            "total": round(total, 2),
            "autorizacion": orden_id,
            "mensaje": "Pago confirmado y venta registrada."
        }, 200

    except requests.exceptions.RequestException:
        app.logger.exception("Error consultando orden en Mercado Pago")
        return {
            "error": "No se pudo consultar el estado en Mercado Pago."
        }, 502

    except Exception:
        app.logger.exception("Error confirmando venta Point")
        return {
            "error": "Ocurrió un error al confirmar la venta."
        }, 500


# ==========================================
# VENTA DEL DÍA: CONSULTAR
# ==========================================

@app.route("/api/ventas/dia", methods=["GET"])
def api_ventas_del_dia():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        preparar_tablas_venta_dia()

        usuario = session["usuario"]
        fecha = request.args.get(
            "fecha",
            fecha_operativa_actual()
        )

        # Validar fecha.
        datetime.strptime(fecha, "%Y-%m-%d")

        with conectar() as conn:

            cierre = conn.execute("""
                SELECT *
                FROM cierres_venta_dia
                WHERE usuario = ? AND fecha = ?
                    AND estado = 'cerrado'
            """, (usuario, fecha)).fetchone()

            if cierre:
                filas = conn.execute("""
                    SELECT
                        producto_id, codigo, nombre, seccion,
                        presentacion, cantidad, unidades,
                        total_vendido
                    FROM cierres_venta_dia_detalle
                    WHERE cierre_id = ?
                    ORDER BY nombre COLLATE NOCASE
                """, (cierre["id"],)).fetchall()

                return {
                    "fecha": fecha,
                    "cerrado": True,
                    "total": cierre["total_vendido"],
                    "productos_vendidos": cierre["productos_vendidos"],
                    "operaciones": cierre["operaciones"],
                    "productos": [dict(f) for f in filas]
                }

            filas = consultar_ventas_por_fecha(
                conn, usuario, fecha
            )

            total = sum(float(f["total_vendido"] or 0) for f in filas)
            unidades = sum(int(f["unidades"] or 0) for f in filas)

            inicio, fin = rango_fecha_operativa(fecha)
            operaciones = conn.execute("""
                SELECT COUNT(*)
                FROM ventas
                WHERE empleado = ?
                  AND datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (usuario, inicio, fin)).fetchone()[0]

        return {
            "fecha": fecha,
            "cerrado": False,
            "total": round(total, 2),
            "productos_vendidos": unidades,
            "operaciones": operaciones,
            "productos": [dict(f) for f in filas]
        }

    except ValueError:
        return {"error": "La fecha no es válida."}, 400

    except Exception:
        app.logger.exception("Error consultando venta del día")
        return {"error": "No se pudieron consultar las ventas."}, 500


# ==========================================
# VENTA DEL DÍA: CERRAR Y GUARDAR HISTORIAL
# ==========================================
@app.route("/api/ventas/dia/cerrar", methods=["POST"])
def api_cerrar_venta_dia():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if not es_administrador():
        return {"error": "Solo el administrador puede cerrar el día."}, 403

    try:
        preparar_tablas_venta_dia()

        usuario = session["usuario"]
        fecha = fecha_operativa_actual()
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            existente = conn.execute("""
                SELECT *
                FROM cierres_venta_dia
                WHERE usuario = ? AND fecha = ?
            """, (usuario, fecha)).fetchone()

            if existente and existente["estado"] == "cerrado":
                return {"error": "El día ya está cerrado."}, 409

            filas = consultar_ventas_por_fecha(conn, usuario, fecha)

            if not filas:
                return {
                    "error": "No hay ventas registradas para cerrar este día."
                },400

            total = round(
                sum(float(f["total_vendido"] or 0) for f in filas), 2
            )

            unidades = sum(
                int(f["unidades"] or 0) for f in filas
            )

            inicio, fin = rango_fecha_operativa(fecha)
            operaciones = conn.execute("""
                SELECT COUNT(*)
                FROM ventas
                WHERE empleado = ?
                  AND datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (usuario, inicio, fin)).fetchone()[0]

            if existente:
                # Guardar la versión anterior antes de reemplazar
                # el detalle del cierre actual.
                cursor_hist = conn.execute("""
                    INSERT INTO historial_cierres_venta_dia (
                        cierre_id, usuario, fecha, version,
                        total_vendido, productos_vendidos,
                        operaciones, fecha_cierre, fecha_archivo
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    existente["id"],
                    usuario,
                    fecha,
                    existente["version"],
                    existente["total_vendido"],
                    existente["productos_vendidos"],
                    existente["operaciones"],
                    existente["fecha_cierre"],
                    ahora
                ))

                historial_id = cursor_hist.lastrowid

                anteriores = conn.execute("""
                    SELECT *
                    FROM cierres_venta_dia_detalle
                    WHERE cierre_id = ?
                """, (existente["id"],)).fetchall()

                for f in anteriores:
                    conn.execute("""
                        INSERT INTO historial_cierres_venta_dia_detalle (
                            historial_id, producto_id, codigo, nombre,
                            seccion, presentacion, cantidad, unidades,
                            total_vendido
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        historial_id, f["producto_id"], f["codigo"],
                        f["nombre"], f["seccion"], f["presentacion"],
                        f["cantidad"], f["unidades"], f["total_vendido"]
                    ))

                cierre_id = existente["id"]
                nueva_version = existente["version"] + 1

                conn.execute("""
                    UPDATE cierres_venta_dia
                    SET total_vendido = ?,
                        productos_vendidos = ?,
                        operaciones = ?,
                        fecha_cierre = ?,
                        estado = 'cerrado',
                        version = ?
                    WHERE id = ?
                """, (
                    total, unidades, operaciones, ahora,
                    nueva_version, cierre_id
                ))

                conn.execute("""
                    DELETE FROM cierres_venta_dia_detalle
                    WHERE cierre_id = ?
                """, (cierre_id,))

            else:
                cursor = conn.execute("""
                    INSERT INTO cierres_venta_dia (
                        usuario, fecha, total_vendido,
                        productos_vendidos, operaciones,
                        fecha_cierre, estado, version
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'cerrado', 1)
                """, (
                    usuario, fecha, total,
                    unidades, operaciones, ahora
                ))

                cierre_id = cursor.lastrowid
                nueva_version = 1

            for f in filas:
                conn.execute("""
                    INSERT INTO cierres_venta_dia_detalle (
                        cierre_id, producto_id, codigo, nombre,
                        seccion, presentacion, cantidad, unidades,
                        total_vendido
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    cierre_id, f["producto_id"], f["codigo"],
                    f["nombre"], f["seccion"], f["presentacion"],
                    f["cantidad"], f["unidades"], f["total_vendido"]
                ))

            conn.execute("""
                INSERT INTO movimientos_venta_dia (
                    usuario, fecha, accion, motivo, fecha_movimiento
                )
                VALUES (?, ?, 'cierre', '', ?)
            """, (usuario, fecha, ahora))

        return {
            "mensaje": "El día se cerró correctamente.",
            "fecha": fecha,
            "version": nueva_version,
            "total": total,
            "productos_vendidos": unidades,
            "operaciones": operaciones
        }, 201

    except Exception:
        app.logger.exception("Error cerrando venta del día")
        return {"error": "No se pudo guardar el cierre diario."}, 500


@app.route("/api/ventas/dia/reabrir", methods=["POST"])
def api_reabrir_venta_dia():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    if not es_administrador():
        return {"error": "Solo el administrador puede reabrir el día."}, 403

    datos = request.get_json(silent=True) or {}
    motivo = str(datos.get("motivo", "")).strip()

    if len(motivo) < 5:
        return {"error": "Escribe un motivo de al menos 5 caracteres."}, 400

    try:
        preparar_tablas_venta_dia()

        usuario = session["usuario"]
        fecha = fecha_operativa_actual()
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            cierre = conn.execute("""
                SELECT id, estado
                FROM cierres_venta_dia
                WHERE usuario = ? AND fecha = ?
            """, (usuario, fecha)).fetchone()

            if not cierre or cierre["estado"] != "cerrado":
                return {"error": "No existe un cierre que pueda reabrirse."}, 409

            conn.execute("""
                UPDATE cierres_venta_dia
                SET estado = 'abierto'
                WHERE id = ?
            """, (cierre["id"],))

            conn.execute("""
                INSERT INTO movimientos_venta_dia (
                    usuario, fecha, accion, motivo, fecha_movimiento
                )
                VALUES (?, ?, 'reapertura', ?, ?)
            """, (usuario, fecha, motivo, ahora))

        return {
            "mensaje": "El día se reabrió correctamente.",
            "fecha": fecha
        }

    except Exception:
        app.logger.exception("Error reabriendo venta del día")
        return {"error": "No se pudo reabrir el día."}, 500


# ==========================================
# VENTA DEL DÍA: HISTORIAL DE DÍAS CERRADOS
# ==========================================

@app.route("/api/ventas/dias-cerrados", methods=["GET"])
def api_dias_ventas_cerrados():

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        preparar_tablas_venta_dia()

        with conectar() as conn:
            filas = conn.execute("""
                SELECT
                    fecha,
                    total_vendido,
                    productos_vendidos,
                    operaciones
                FROM cierres_venta_dia
                WHERE usuario = ?
                ORDER BY fecha DESC
                LIMIT 90
            """, (session["usuario"],)).fetchall()

        return {"dias": [dict(f) for f in filas]}

    except Exception:
        app.logger.exception("Error consultando días cerrados")
        return {"error": "No se pudo consultar el historial."}, 500

# ==========================================
# INVENTARIO: MERMA PARA CAMBIO
# ==========================================

def preparar_tabla_merma():
    """Crea la tabla de merma y agrega columnas sin borrar registros."""
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS merma (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL,
                codigo_barra TEXT DEFAULT '',
                nombre TEXT NOT NULL,
                marca TEXT DEFAULT '',
                cantidad INTEGER NOT NULL CHECK (cantidad > 0),
                motivo TEXT NOT NULL,
                categoria TEXT NOT NULL DEFAULT 'otro',
                fecha TEXT DEFAULT '',
                empleado TEXT DEFAULT '',
                costo_unitario REAL NOT NULL DEFAULT 0,
                perdida_total REAL NOT NULL DEFAULT 0
            )
        """)

        columnas = {
            fila["name"]
            for fila in conn.execute("PRAGMA table_info(merma)").fetchall()
        }

        nuevas_columnas = {
            "fecha": "TEXT DEFAULT ''",
            "empleado": "TEXT DEFAULT ''",
            "costo_unitario": "REAL NOT NULL DEFAULT 0",
            "perdida_total": "REAL NOT NULL DEFAULT 0",
            "categoria": "TEXT NOT NULL DEFAULT 'otro'"
        }

        for nombre, tipo in nuevas_columnas.items():
            if nombre not in columnas:
                conn.execute(
                    f"ALTER TABLE merma ADD COLUMN {nombre} {tipo}"
                )

        conn.commit()


@app.route("/inventario/merma-cambio")
def pagina_merma_cambio():
    if not session.get("usuario"):
        return redirect(url_for("inicio"))

    return render_template("modulos/inventario/merma_cambio.html")


# Buscar producto por código o código de barras
@app.route("/api/inventario/merma/producto")
def api_buscar_producto_merma():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    codigo = request.args.get("codigo", "").strip()

    if not codigo:
        return {"error": "Escribe un código."}, 400

    try:
        with conectar() as conn:
            producto = conn.execute("""
                SELECT
                    id,
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    cantidad,
                    foto
                FROM productos
                WHERE codigo = ? OR codigo_barra = ?
                LIMIT 1
            """, (codigo, codigo)).fetchone()

        if producto is None:
            return {"error": "No se encontró el producto."}, 404

        return {"producto": dict(producto)}

    except Exception:
        app.logger.exception("Error buscando producto para merma")
        return {"error": "No se pudo consultar el producto."}, 500


# Consultar historial de mermas
@app.route("/api/inventario/merma", methods=["GET"])
def api_listar_mermas():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        preparar_tabla_merma()

        with conectar() as conn:
            filas = conn.execute("""
                SELECT id, codigo, codigo_barra, nombre, marca,
                       cantidad,categoria,motivo, fecha, empleado
                FROM merma
                ORDER BY id DESC
            """).fetchall()

        return {"mermas": [dict(fila) for fila in filas]}

    except Exception:
        app.logger.exception("Error consultando historial de mermas")
        return {"error": "No se pudo cargar el historial."}, 500


# ==========================================
# REGISTRAR MERMA Y DESCONTAR EXISTENCIAS
# ==========================================

@app.route("/api/inventario/merma", methods=["POST"])
def api_registrar_merma():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    datos = request.get_json(silent=True) or {}

    codigo = str(datos.get("codigo", "")).strip()
    motivo = str(datos.get("motivo", "")).strip()
    categoria = str(datos.get("categoria", "")).strip().lower()
    
    categorias_validas = {
        "robo",
        "caducidad",
        "daño",
        "otro"
    }
    
    if categoria not in categorias_validas:
        return {"error": "Selecciona una categoría de merma válida."}, 400

    try:
        cantidad = int(datos.get("cantidad", 0))
    except (ValueError, TypeError, OverflowError):
        return {"error": "La cantidad debe ser un número entero."}, 400

    if not codigo or not motivo:
        return {"error": "Completa el código y el motivo."}, 400

    if cantidad <= 0:
        return {"error": "La cantidad dañada debe ser mayor que cero."}, 400

    try:
        preparar_tabla_merma()

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            # Obtener producto y costo de compra
            producto = conn.execute("""
                SELECT
                    id,
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    cantidad,
                    costo_compra
                FROM productos
                WHERE codigo = ? OR codigo_barra = ?
                LIMIT 1
            """, (codigo, codigo)).fetchone()

            if producto is None:
                conn.rollback()
                return {"error": "El producto ya no existe."}, 404

            existencias = int(producto["cantidad"] or 0)
            costo_unitario = float(producto["costo_compra"] or 0)

            if existencias < cantidad:
                conn.rollback()
                return {
                    "error": (
                        f"Existencias insuficientes. "
                        f"Disponibles: {existencias}; solicitadas: {cantidad}."
                    )
                }, 409

            if costo_unitario < 0:
                conn.rollback()
                return {
                    "error": "El costo de compra del producto no es válido."
                }, 409

            # Calcular pérdida usando costo de compra
            perdida_total = round(costo_unitario * cantidad, 2)

            fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # Descontar mercancía
            actualizacion = conn.execute("""
                UPDATE productos
                SET cantidad = CAST(cantidad AS INTEGER) - ?
                WHERE id = ?
                  AND CAST(cantidad AS INTEGER) >= ?
            """, (cantidad, producto["id"], cantidad))

            if actualizacion.rowcount != 1:
                conn.rollback()
                return {
                    "error": "No se pudo actualizar el inventario."
                }, 409

            # Guardar merma y valor económico en la misma transacción
            conn.execute("""
                INSERT INTO merma (
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    cantidad,
                    motivo,
                    categoria,
                    fecha,
                    empleado,
                    costo_unitario,
                    perdida_total
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                producto["codigo"],
                producto["codigo_barra"] or "",
                producto["nombre"],
                producto["marca"] or "",
                cantidad,
                motivo,
                categoria,
                fecha_actual,
                session.get("usuario", ""),
                costo_unitario,
                perdida_total
            ))

        return {
            "mensaje": "Merma registrada e inventario actualizado.",
            "existencias_restantes": existencias - cantidad,
            "costo_unitario": costo_unitario,
            "perdida_total": perdida_total
        }, 201

    except Exception:
        app.logger.exception("Error registrando merma")
        return {
            "error": "No se pudo registrar la merma. No se confirmó la operación."
        }, 500

# Borrar un registro del historial, sin reponer existencias
# Eliminar una merma y devolver las existencias al inventario
@app.route("/api/inventario/merma/<int:merma_id>", methods=["DELETE"])
def api_eliminar_merma(merma_id):
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    try:
        preparar_tabla_merma()

        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")

            # Buscar el registro de merma
            merma = conn.execute("""
                SELECT codigo, cantidad
                FROM merma
                WHERE id = ?
            """, (merma_id,)).fetchone()

            if merma is None:
                conn.rollback()
                return {"error": "El registro de merma no existe."}, 404

            codigo = merma["codigo"]
            cantidad = int(merma["cantidad"])

            # Verificar que el producto todavía exista
            producto = conn.execute("""
                SELECT id
                FROM productos
                WHERE codigo = ?
                LIMIT 1
            """, (codigo,)).fetchone()

            if producto is None:
                conn.rollback()
                return {
                    "error": (
                        "No se puede eliminar la merma porque "
                        "el producto ya no existe en el inventario."
                    )
                }, 409

            # Devolver las unidades al inventario
            actualizacion = conn.execute("""
                UPDATE productos
                SET cantidad = CAST(cantidad AS INTEGER) + ?
                WHERE id = ?
            """, (cantidad, producto["id"]))

            if actualizacion.rowcount != 1:
                conn.rollback()
                return {
                    "error": "No se pudieron devolver las existencias."
                }, 409

            # Eliminar el registro de merma
            conn.execute("""
                DELETE FROM merma
                WHERE id = ?
            """, (merma_id,))

        return {
            "mensaje": (
                f"Merma eliminada. Se devolvieron "
                f"{cantidad} unidades al inventario."
            )
        }

    except Exception:
        app.logger.exception("Error eliminando registro de merma")
        return {
            "error": "No se pudo eliminar la merma."
        }, 500
    
def iniciar_sistema():
    global ventana_principal, url_servidor

    iniciar_monitor_cierre_venta_dia()

    servidor = make_server(
        "127.0.0.1",
        0,
        app,
        threaded=True
    )

    url_servidor = f"http://127.0.0.1:{servidor.server_port}"
    print("SERVIDOR FLASK:", url_servidor)

    hilo_servidor = threading.Thread(
        target=servidor.serve_forever,
        daemon=False
    )
    hilo_servidor.start()

    try:
        ventana_principal = webview.create_window(
            title="Sistema de Ventas",
            url=url_servidor,
            js_api=api,
            width=1400,
            height=850,
            min_size=(1000, 650),
            background_color="#F0F6FC"
        )

        webview.start(debug=False)

    finally:
        print("CERRANDO SERVIDOR FLASK...")
        servidor.shutdown()
        hilo_servidor.join(timeout=5)
        servidor.server_close()

# ==========================================
# ESTADÍSTICAS: DATOS REALES DE SQLITE
# ==========================================
@app.route("/api/estadisticas", methods=["GET"])
def api_estadisticas(periodo_override=None, top_override=None):

    if not session.get("usuario"):
        return {"error": "La sesión ha expirado."}, 401

    periodo = periodo_override or request.args.get("periodo", "month")
    top = top_override if top_override is not None else request.args.get("top", "5")

    try:
        top = max(1, min(int(top), 10))
    except (ValueError, TypeError):
        top = 5

    hoy = datetime.now().date()

    # Fechas de inicio y fin del periodo
    if periodo == "today":
        fecha_inicio = hoy
    elif periodo == "week":
        fecha_inicio = hoy - timedelta(days=hoy.weekday())
    elif periodo == "month":
        fecha_inicio = hoy.replace(day=1)
    elif periodo == "all":
        fecha_inicio = datetime(2000, 1, 1).date()
    else:
        fecha_inicio = hoy.replace(day=1)

    fecha_fin = hoy + timedelta(days=1)

    inicio = fecha_inicio.strftime("%Y-%m-%d")
    fin = fecha_fin.strftime("%Y-%m-%d")

    # Inversión correspondiente al mes actual
    mes_actual = datetime.now().strftime("%Y-%m")
    clave_mes = f"inversion_{mes_actual}"

    try:
        with conectar() as conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS gastos_fijos (
                    categoria TEXT PRIMARY KEY,
                    monto REAL NOT NULL DEFAULT 0,
                    actualizado_en TEXT NOT NULL
                )
            """)
            fecha_gasto_default = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for categoria_gasto in CATEGORIAS_GASTOS_FIJOS if "CATEGORIAS_GASTOS_FIJOS" in globals() else ("sueldos", "renta", "agua", "luz", "internet", "otros"):
                conn.execute("""
                    INSERT OR IGNORE INTO gastos_fijos (categoria, monto, actualizado_en)
                    VALUES (?, 0, ?)
                """, (categoria_gasto, fecha_gasto_default))

            # Asegurar la tabla de gastos para instalaciones que aún no la tengan.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gastos_operativos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    categoria TEXT NOT NULL,
                    concepto TEXT NOT NULL,
                    importe REAL NOT NULL DEFAULT 0,
                    fecha TEXT NOT NULL,
                    empleado TEXT
                )
            """)

            # Filtro inicial de fechas
            filtro = ""
            parametros = []

            if fecha_inicio:
                filtro = "WHERE DATE(fecha) >= ?"
                parametros.append(inicio)

                # Si es el mes actual, revisar si hubo un reinicio
                if periodo == "month":

                    clave_reinicio = (
                        f"reinicio_estadisticas_{datetime.now().strftime('%Y-%m')}"
                    )

                    reinicio = conn.execute("""
                        SELECT valor
                        FROM configuracion_financiera
                        WHERE clave = ?
                    """, (clave_reinicio,)).fetchone()

                    if reinicio:
                        fecha_reinicio = datetime.fromtimestamp(
                            float(reinicio["valor"])
                        ).strftime("%Y-%m-%d %H:%M:%S")

                        inicio = fecha_reinicio

            # Ventas del periodo
            resumen = conn.execute("""
                SELECT
                    COALESCE(SUM(total), 0) AS revenue,
                    COUNT(*) AS sales_count,

                    COALESCE(SUM(efectivo), 0) AS cash_sales,
                    COALESCE(SUM(tarjeta), 0) AS card_sales,

                    SUM(
                        CASE WHEN COALESCE(efectivo, 0) > 0
                        THEN 1 ELSE 0 END
                    ) AS cash_sales_count,

                    SUM(
                        CASE WHEN COALESCE(tarjeta, 0) > 0
                        THEN 1 ELSE 0 END
                    ) AS card_sales_count

                FROM ventas
                WHERE datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            # Productos más vendidos
            productos = conn.execute("""
                SELECT
                    d.nombre,
                    COALESCE(SUM(d.cantidad), 0) AS unidades,
                    COALESCE(SUM(d.subtotal), 0) AS total,

                    COALESCE((
                        SELECT p.foto
                        FROM productos p
                        WHERE p.nombre = d.nombre
                        LIMIT 1
                    ), '') AS foto

                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id

                WHERE datetime(v.fecha) >= datetime(?)
                  AND datetime(v.fecha) < datetime(?)

                GROUP BY d.nombre
                ORDER BY unidades DESC
                LIMIT ?
            """, (inicio, fin, top)).fetchall()

            # Inversión acumulada persistente: ventas y mermas no la reducen.
            preparar_tabla_inversion()
            inversion_row = conn.execute(
                "SELECT valor FROM configuracion_financiera WHERE clave = 'inversion_acumulada'"
            ).fetchone()
            inversion = float(inversion_row["valor"] or 0) if inversion_row else 0.0

            # Costo de productos vendidos
            resultado_costos = conn.execute("""
                SELECT
                    COALESCE(
                        SUM(
                            COALESCE(p.costo_compra, 0)
                            *
                            COALESCE(
                                NULLIF(d.unidades_descontadas, 0),
                                d.cantidad
                            )
                        ),
                        0
                    ) AS costo_productos
                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id
                LEFT JOIN productos p ON p.id = d.producto_id
                WHERE datetime(v.fecha) >= datetime(?)
                  AND datetime(v.fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            
            # Pérdidas por merma registradas durante el periodo
            resultado_perdidas = conn.execute("""
                SELECT
                    COALESCE(SUM(perdida_total), 0) AS total_perdidas,
                    COALESCE(SUM(cantidad), 0) AS total_unidades,

                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(TRIM(motivo)) LIKE '%robo%'
                            THEN perdida_total
                            ELSE 0
                        END
                    ), 0) AS robo,

                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(TRIM(motivo)) LIKE '%caduc%'
                            THEN perdida_total
                            ELSE 0
                        END
                    ), 0) AS caducidad,

                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(TRIM(motivo)) LIKE '%dañ%'
                              OR LOWER(TRIM(motivo)) LIKE '%dan%'
                            THEN perdida_total
                            ELSE 0
                        END
                    ), 0) AS dano

                FROM merma
                WHERE datetime(fecha) >= datetime(?)
                  AND datetime(fecha) < datetime(?)
            """, (inicio, fin)).fetchone()

            perdidas_robo = float(
                resultado_perdidas["robo"] or 0
            )

            perdidas_caducidad = float(
                resultado_perdidas["caducidad"] or 0
            )

            perdidas_dano = float(
                resultado_perdidas["dano"] or 0
            )

            total_perdidas = float(
                resultado_perdidas["total_perdidas"] or 0
            )

            # Todo lo que no sea robo, caducidad o daño
            # se clasifica como Otro.
            perdidas_otros = max(
                total_perdidas
                - perdidas_robo
                - perdidas_caducidad
                - perdidas_dano,
                0
            )

            total_unidades_perdidas = int(
                resultado_perdidas["total_unidades"] or 0
            )

            revenue = float(resumen["revenue"] or 0)

            costo_productos = float(
                resultado_costos["costo_productos"] or 0
            )

            # Ganancia real: ingresos menos costo de productos
            ganancia_real = revenue - costo_productos - total_perdidas

            # Gastos operativos del periodo seleccionado.
            # La tabla ya existe en la base de datos del proyecto.
            gastos_fijos_rows = conn.execute("""
                SELECT categoria, monto
                FROM gastos_fijos
            """).fetchall()

            fixed_expenses = {
                categoria: 0.0
                for categoria in (
                    "sueldos", "renta", "agua", "luz", "internet", "otros"
                )
            }
            for gasto_fijo in gastos_fijos_rows:
                categoria = str(gasto_fijo["categoria"] or "").strip().lower()
                if categoria in fixed_expenses:
                    fixed_expenses[categoria] = round(
                        float(gasto_fijo["monto"] or 0), 2
                    )

            expenses = round(sum(fixed_expenses.values()), 2)
            fixed_expenses["total"] = expenses

            # Ganancia real del periodo: ventas menos costo de mercancía,
            # mermas y gastos operativos registrados.
            ganancia_real = (
                revenue - costo_productos - total_perdidas - expenses
            )

            # Recuperación histórica: no depende del filtro Hoy/Semana/Mes
            # ni del reinicio mensual de estadísticas.
            historico_ventas = conn.execute("""
                SELECT COALESCE(SUM(total), 0) AS ingresos
                FROM ventas
            """).fetchone()

            historico_costos = conn.execute("""
                SELECT COALESCE(SUM(
                    COALESCE(p.costo_compra, 0) *
                    COALESCE(NULLIF(d.unidades_descontadas, 0), d.cantidad)
                ), 0) AS costos
                FROM detalle_ventas d
                INNER JOIN ventas v ON v.id = d.venta_id
                LEFT JOIN productos p ON p.id = d.producto_id
            """).fetchone()

            historico_perdidas = conn.execute("""
                SELECT COALESCE(SUM(perdida_total), 0) AS perdidas
                FROM merma
            """).fetchone()

            historico_gastos = conn.execute("""
                SELECT COALESCE(SUM(importe), 0) AS gastos,
                       COUNT(*) AS cantidad
                FROM gastos_operativos
            """).fetchone()

            utilidad_historica = (
                float(historico_ventas["ingresos"] or 0)
                - float(historico_costos["costos"] or 0)
                - float(historico_perdidas["perdidas"] or 0)
                - float(historico_gastos["gastos"] or 0)
            )

            recovered = max(utilidad_historica, 0)
            pending = max(inversion - recovered, 0)
            percent = (recovered / inversion * 100) if inversion > 0 else 0
            excedente = max(utilidad_historica - inversion, 0)

            mensaje = (
                "Aún no se registra inversión."
                if inversion <= 0
                else (
                    f"Inversión recuperada. Ganancia excedente: "
                    f"${excedente:,.2f}"
                    if utilidad_historica >= inversion
                    else "La inversión todavía no se recupera."
                )
            )

            # Proyección basada en las cantidades originalmente adquiridas.
            # movimientos_inversion registra compras y ajustes administrativos,
            # pero las ventas y mermas no reducen esa cantidad base.
            productos_proyeccion = conn.execute("""
                SELECT
                    p.id,
                    COALESCE(p.costo_compra, 0) AS costo_compra,
                    COALESCE(p.precio, 0) AS precio,
                    COALESCE(p.precio_six, 0) AS precio_six,
                    COALESCE(p.precio_final, 0) AS precio_final,
                    COALESCE(p.descuento, 0) AS descuento,
                    COALESCE(p.cantidad, 0) AS cantidad_actual,
                    CASE
                        WHEN COUNT(mi.id) > 0
                        THEN COALESCE(SUM(mi.cantidad), 0)
                        ELSE COALESCE(p.cantidad, 0)
                    END AS cantidad_adquirida
                FROM productos p
                LEFT JOIN movimientos_inversion mi
                    ON mi.producto_id = p.id
                GROUP BY p.id
            """).fetchall()

            current_stock_cost = 0.0
            potential_unit = 0.0
            potential_six = 0.0

            for producto in productos_proyeccion:
                cantidad_actual = max(
                    int(producto["cantidad_actual"] or 0), 0
                )
                cantidad_adquirida = max(
                    int(producto["cantidad_adquirida"] or 0), 0
                )

                costo_unitario = float(producto["costo_compra"] or 0)
                precio = float(producto["precio"] or 0)
                precio_six = float(producto["precio_six"] or 0)
                descuento = float(producto["descuento"] or 0)

                precio_unitario_final = (
                    float(producto["precio_final"])
                    if float(producto["precio_final"] or 0) > 0
                    else precio * (1 - descuento / 100.0)
                )
                precio_six_final = precio_six * (
                    1 - descuento / 100.0
                )

                current_stock_cost += costo_unitario * cantidad_actual
                potential_unit += (
                    precio_unitario_final * cantidad_adquirida
                )

                if precio_six_final > 0:
                    paquetes_six = cantidad_adquirida // 6
                    unidades_sueltas = cantidad_adquirida % 6
                    potential_six += (
                        paquetes_six * precio_six_final
                        + unidades_sueltas * precio_unitario_final
                    )
                else:
                    potential_six += (
                        cantidad_adquirida * precio_unitario_final
                    )

            # Para este tablero, el costo de inventario representa el costo
            # original adquirido, que coincide con la inversión inicial.
            cost_stock = round(current_stock_cost, 2)

            potential_unit = round(potential_unit, 2)
            potential_six = round(potential_six, 2)
            estimated_unit = round(potential_unit - inversion, 2)
            estimated_six = round(potential_six - inversion, 2)

            # Si todavía no se han registrado gastos fijos, la utilidad neta
            # proyectada se mantiene en cero como solicitó el usuario.
            if expenses > 0:
                net_unit = round(estimated_unit - expenses, 2)
                net_six = round(estimated_six - expenses, 2)
            else:
                net_unit = 0.0
                net_six = 0.0

            best_products = [
                {
                    "nombre": p["nombre"],
                    "unidades": int(p["unidades"] or 0),
                    "total": float(p["total"] or 0),
                    "foto": p["foto"] or ""
                }
                for p in productos
            ]

            return {
                "revenue": round(revenue, 2),

                "cash_sales": round(
                    float(resumen["cash_sales"] or 0), 2
                ),

                "card_sales": round(
                    float(resumen["card_sales"] or 0), 2
                ),

                "cash_sales_count": int(
                    resumen["cash_sales_count"] or 0
                ),

                "card_sales_count": int(
                    resumen["card_sales_count"] or 0
                ),

                "sales_count": int(resumen["sales_count"] or 0),
                
                "initial_investment": round(inversion, 2),
                "profit": round(ganancia_real, 2),
                "net_profit": round(ganancia_real, 2),
                "estimated_profit": round(ganancia_real, 2),
                "total_profit": round(ganancia_real, 2),

                "cost_of_goods": round(costo_productos, 2),
                "expenses": round(expenses, 2),
                "fixed_expenses": fixed_expenses,
                "cost_stock": round(cost_stock, 2),
                "current_stock_cost": round(current_stock_cost, 2),
                "potential_unit": round(potential_unit, 2),
                "potential_six": round(potential_six, 2),
                "estimated_unit": round(estimated_unit, 2),
                "estimated_six": round(estimated_six, 2),
                "net_unit": round(net_unit, 2),
                "net_six": round(net_six, 2),

                "recovered": round(recovered, 2),
                "pending": round(pending, 2),
                "investment_percent": round(percent, 2),
                "excess_profit": round(excedente, 2),
                "message": mensaje,

                "best_products": best_products,

                "total_loss_units": total_unidades_perdidas,
                "total_losses": round(total_perdidas, 2),

                "losses": {
                    "robo": round(perdidas_robo, 2),
                    "otro": round(perdidas_otros, 2),
                    "dano": round(perdidas_dano, 2),
                    "caducidad": round(perdidas_caducidad, 2)
            }   }

    except Exception:
        app.logger.exception("Error cargando estadísticas")

        return {
            "error": "No se pudieron cargar las estadísticas."
        }, 500

# ==========================================
# ESTADÍSTICAS: INVERSIÓN MENSUAL
# ==========================================

@app.route("/api/estadisticas/inversion", methods=["GET", "POST"])
def inversion_inicial():

    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401

    if session.get("rol") != "admin":
        return {"error": "Acceso denegado."}, 403

    mes_actual = datetime.now().strftime("%Y-%m")
    clave_mes = f"inversion_{mes_actual}"

    with conectar() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS configuracion_financiera (
                clave TEXT PRIMARY KEY,
                valor REAL NOT NULL
            )
        """)

        # Consultar inversión actual directamente desde el inventario.
        # Se recalcula en cada consulta: agregar, editar o eliminar stock
        # actualiza automáticamente el valor mostrado en Estadísticas.
        if request.method == "GET":
            preparar_tabla_inversion()
            resultado = conn.execute(
                "SELECT valor AS inversion FROM configuracion_financiera WHERE clave = 'inversion_acumulada'"
            ).fetchone()
            inversion = float(resultado["inversion"] or 0) if resultado else 0.0

            return {
                "inversion_inicial": round(inversion, 2),
                "mes": mes_actual,
                "origen": "inventario"
            }

        # No se registra manualmente la inversión; el inventario es la fuente.
        preparar_tabla_inversion()
        resultado = conn.execute(
            "SELECT valor AS inversion FROM configuracion_financiera WHERE clave = 'inversion_acumulada'"
        ).fetchone()
        inversion = float(resultado["inversion"] or 0) if resultado else 0.0
        return {
            "mensaje": "La inversión se calcula automáticamente desde el inventario.",
            "inversion_inicial": round(inversion, 2),
            "mes": mes_actual,
            "origen": "inventario"
        }, 200



# ==========================================
# ESTADÍSTICAS: REINICIAR PERIODO MENSUAL
# ==========================================



# ==========================================
# GASTOS FIJOS: CONFIGURACIÓN PERSISTENTE
# ==========================================
CATEGORIAS_GASTOS_FIJOS = (
    "sueldos", "renta", "agua", "luz", "internet", "otros"
)

def preparar_tabla_gastos_fijos():
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS gastos_fijos (
                categoria TEXT PRIMARY KEY,
                monto REAL NOT NULL DEFAULT 0,
                actualizado_en TEXT NOT NULL
            )
        """)
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for categoria in CATEGORIAS_GASTOS_FIJOS:
            conn.execute("""
                INSERT OR IGNORE INTO gastos_fijos
                    (categoria, monto, actualizado_en)
                VALUES (?, 0, ?)
            """, (categoria, ahora))

def obtener_gastos_fijos_db(conn):
    filas = conn.execute(
        "SELECT categoria, monto FROM gastos_fijos"
    ).fetchall()

    gastos = {
        categoria: 0.0
        for categoria in CATEGORIAS_GASTOS_FIJOS
    }

    for fila in filas:
        if fila["categoria"] in gastos:
            gastos[fila["categoria"]] = float(fila["monto"] or 0)

    gastos["total"] = round(sum(gastos.values()), 2)

    return gastos

@app.route("/api/gastos-fijos", methods=["GET", "POST"])
def api_gastos_fijos():
    if not session.get("usuario"):
        return {"error": "La sesión ha expirado. Inicia sesión nuevamente."}, 401

    preparar_tabla_gastos_fijos()

    if request.method == "GET":
        with conectar() as conn:
            return {"gastos": obtener_gastos_fijos_db(conn)}

    if not es_administrador():
        return {"error": "Solo el administrador puede modificar los gastos fijos."}, 403

    datos = request.get_json(silent=True) or {}
    valores = {}
    try:
        for categoria in CATEGORIAS_GASTOS_FIJOS:
            valor = float(datos.get(categoria, 0) or 0)
            if not math.isfinite(valor) or valor < 0:
                raise ValueError
            valores[categoria] = round(valor, 2)
    except (TypeError, ValueError):
        return {"error": "Todos los importes deben ser números válidos y no negativos."}, 400

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conectar() as conn:
        for categoria, monto in valores.items():
            conn.execute("""
                INSERT INTO gastos_fijos (categoria, monto, actualizado_en)
                VALUES (?, ?, ?)
                ON CONFLICT(categoria) DO UPDATE SET
                    monto = excluded.monto,
                    actualizado_en = excluded.actualizado_en
            """, (categoria, monto, ahora))
        gastos = obtener_gastos_fijos_db(conn)

    return {
        "ok": True,
        "mensaje": "Gastos fijos guardados correctamente.",
        "gastos": gastos
    }


@app.route("/api/estadisticas/reset-mensual", methods=["POST"])
def reset_estadisticas_mensual():

    if not session.get("usuario"):
        return {"error": "No has iniciado sesión."}, 401

    if session.get("rol") != "admin":
        return {
            "error": "Solo el administrador puede reiniciar el periodo."
        }, 403

    datos = request.get_json(silent=True) or {}
    contrasena = datos.get("contrasena", "")

    if not contrasena:
        return {"error": "Debes ingresar la contraseña."}, 400

    try:
        with conectar() as conn:

            admin = conn.execute("""
                SELECT password
                FROM empleados
                WHERE usuario = ?
            """, (session.get("usuario"),)).fetchone()

            if not admin or not check_password_hash(
                admin["password"], contrasena
            ):
                return {"error": "Contraseña incorrecta."}, 401

            mes_actual = datetime.now().strftime("%Y-%m")

            clave_inicio = f"reinicio_estadisticas_{mes_actual}"
            clave_inversion = f"inversion_{mes_actual}"

            # Guardar momento exacto del reinicio
            momento = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            conn.execute("""
                INSERT INTO configuracion_financiera (clave, valor)
                VALUES (?, ?)
                ON CONFLICT(clave)
                DO UPDATE SET valor = excluded.valor
            """, (clave_inicio, datetime.now().timestamp()))

            # Reiniciar inversión del mes
            conn.execute("""
                DELETE FROM configuracion_financiera
                WHERE clave = ?
            """, (clave_inversion,))

        return {
            "mensaje": "Periodo mensual reiniciado correctamente.",
            "momento": momento
        }, 200

    except Exception:
        app.logger.exception("Error reiniciando estadísticas mensuales")

        return {
            "error": "No se pudo reiniciar el periodo."
        }, 500

# ==========================================
# ADMIN: BORRAR DATOS OPERATIVOS
# CONSERVAR INVENTARIO Y TODOS LOS USUARIOS
# ==========================================

@app.route("/api/admin/borrar-todos-datos", methods=["POST"])
def api_borrar_todos_datos():

    if not session.get("usuario"):
        return {
            "error": "La sesión ha expirado. Inicia sesión nuevamente."
        }, 401

    if session.get("rol") != "admin":
        return {
            "error": "Solo el administrador puede reiniciar las ventas."
        }, 403

    # Recibir la contraseña introducida en la ventana.
    datos = request.get_json(silent=True) or {}
    contrasena = datos.get("contrasena", "")

    if not contrasena:
        return {
            "error": "Debes ingresar la contraseña del administrador."
        }, 400

    tablas_a_borrar = [
        "detalle_ventas",
        "ventas",
        "cierres_venta_dia_detalle",
        "cierres_venta_dia",
        "historial_cierres_venta_dia_detalle",
        "historial_cierres_venta_dia",
        "movimientos_venta_dia",
        "cierres_caja",
        "merma",
    ]

    try:
        with conectar() as conn:

            # Comprobar la contraseña real del administrador.
            admin = conn.execute("""
                SELECT password
                FROM empleados
                WHERE usuario = ?
                  AND rol = 'admin'
            """, (session.get("usuario"),)).fetchone()

            if not admin or not check_password_hash(
                admin["password"], contrasena
            ):
                return {
                    "error": "La contraseña del administrador es incorrecta."
                }, 401

            # La contraseña es correcta: comenzar el reinicio.
            conn.execute("BEGIN")

            for tabla in tablas_a_borrar:

                existe = conn.execute("""
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'table'
                      AND name = ?
                """, (tabla,)).fetchone()

                if existe:
                    conn.execute(
                        f'DELETE FROM "{tabla}"'
                    )

            # Reiniciar los contadores de las tablas limpiadas.
            for tabla in tablas_a_borrar:
                conn.execute("""
                    DELETE FROM sqlite_sequence
                    WHERE name = ?
                """, (tabla,))

            conn.commit()

        return {
            "ok": True,
            "mensaje": (
                "Las ventas, estadísticas, cierres y mermas "
                "se reiniciaron correctamente. "
                "El inventario y la inversión se conservaron."
            )
        }, 200

    except Exception:
        app.logger.exception(
            "Error al reiniciar los datos operativos"
        )

        return {
            "error": "Ocurrió un error al reiniciar los datos."
        }, 500



# ==========================================
# INICIAR APLICACIÓN DE ESCRITORIO
# ==========================================
preparar_tablas_ventas()
preparar_tabla_inversion()

if __name__ == "__main__":
    preparar_tablas_ventas()
    preparar_costo_compra_productos()
    preparar_tabla_inversion()
    
    conn = conectar()
    try:
        conn.execute("""
            DELETE FROM cierres_venta_dia
            WHERE id = 4
              AND total_vendido = 0
              AND productos_vendidos = 0
              AND operaciones = 0
        """)
        conn.commit()
        print("Cierre vacío eliminado.")
    finally:
        conn.close()
    
    iniciar_sistema()
