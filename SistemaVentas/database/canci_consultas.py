
from database.conexion import conectar


# ==========================================
# INVENTARIO GENERAL
# ==========================================

def consultar_inventario():
    """Obtiene un resumen general del inventario."""

    with conectar() as conn:

        resumen = conn.execute("""
            SELECT
                COUNT(*) AS total_productos,
                COALESCE(SUM(cantidad), 0) AS unidades,
                COALESCE(SUM(costo_compra * cantidad), 0)
                    AS valor_inventario,
                COALESCE(SUM(precio * cantidad), 0)
                    AS valor_venta
            FROM productos
        """).fetchone()

        return {
            "total_productos": int(resumen["total_productos"] or 0),
            "unidades": int(resumen["unidades"] or 0),
            "valor_inventario": round(
                float(resumen["valor_inventario"] or 0), 2
            ),
            "valor_venta": round(
                float(resumen["valor_venta"] or 0), 2
            )
        }


# ==========================================
# CONSULTAR TODOS LOS PRODUCTOS
# ==========================================

def consultar_todos_productos(limite=100, offset=0):
    """Obtiene productos registrados con sus datos."""

    limite = max(1, min(int(limite), 200))
    offset = max(0, int(offset))

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                id,
                codigo,
                codigo_barra,
                marca,
                nombre,
                tipo,
                tamano,
                precio,
                precio_six,
                cantidad,
                oferta,
                descuento,
                precio_final,
                costo_compra,
                fecha_registro,
                empleado,
                fecha_modificacion
            FROM productos
            ORDER BY nombre
            LIMIT ? OFFSET ?
        """, (limite, offset)).fetchall()

        return [dict(fila) for fila in filas]


# ==========================================
# BUSCAR PRODUCTOS
# ==========================================

def buscar_productos(termino):
    """
    Busca por código, código de barras,
    nombre, marca, tipo o presentación.
    """

    termino = (termino or "").strip()

    if not termino:
        return []

    patron = f"%{termino}%"

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                id,
                codigo,
                codigo_barra,
                marca,
                nombre,
                tipo,
                tamano,
                precio,
                precio_six,
                cantidad,
                oferta,
                descuento,
                precio_final,
                costo_compra,
                fecha_registro,
                empleado,
                fecha_modificacion
            FROM productos
            WHERE codigo LIKE ?
               OR codigo_barra LIKE ?
               OR nombre LIKE ?
               OR marca LIKE ?
               OR tipo LIKE ?
               OR tamano LIKE ?
            ORDER BY nombre
            LIMIT 50
        """, (
            patron, patron, patron,
            patron, patron, patron
        )).fetchall()

        return [dict(fila) for fila in filas]


# ==========================================
# PRODUCTOS FALTANTES
# ==========================================

def consultar_productos_faltantes(limite=5):
    """Consulta productos con existencias bajas."""

    limite = max(0, int(limite))

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                codigo,
                codigo_barra,
                nombre,
                marca,
                tipo,
                tamano,
                cantidad,
                precio,
                precio_six
            FROM productos
            WHERE cantidad <= ?
            ORDER BY cantidad ASC, nombre
        """, (limite,)).fetchall()

        return [dict(fila) for fila in filas]


def consultar_productos_agotados():
    """Consulta exclusivamente productos sin existencias."""

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                codigo,
                nombre,
                marca,
                tamano,
                cantidad
            FROM productos
            WHERE cantidad <= 0
            ORDER BY nombre
        """).fetchall()

        return [dict(fila) for fila in filas]


# ==========================================
# PRECIOS, OFERTAS Y DESCUENTOS
# ==========================================

def consultar_precios_productos():
    """Obtiene precios y descuentos de los productos."""

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                codigo,
                nombre,
                marca,
                tamano,
                precio,
                precio_six,
                oferta,
                descuento,
                precio_final,
                cantidad
            FROM productos
            ORDER BY nombre
        """).fetchall()

        return [dict(fila) for fila in filas]


def consultar_productos_en_oferta():
    """Consulta productos que tienen una oferta registrada."""

    with conectar() as conn:

        filas = conn.execute("""
            SELECT
                codigo,
                nombre,
                marca,
                precio,
                precio_six,
                oferta,
                descuento,
                precio_final,
                cantidad
            FROM productos
            WHERE oferta IS NOT NULL
              AND TRIM(oferta) != ''
              AND LOWER(TRIM(oferta)) NOT IN ('no', 'ninguna', 'false', '0')
            ORDER BY nombre
        """).fetchall()

        return [dict(fila) for fila in filas]


# ==========================================
# MERMA
# ==========================================

def consultar_merma(termino=None, limite=100):
    """
    Consulta los registros de merma.
    Permite buscar por código, nombre, marca o motivo.
    """

    limite = max(1, min(int(limite), 200))
    termino = (termino or "").strip()

    with conectar() as conn:

        if termino:

            patron = f"%{termino}%"

            filas = conn.execute("""
                SELECT
                    id,
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    cantidad,
                    motivo,
                    fecha,
                    empleado,
                    costo_unitario,
                    perdida_total,
                    categoria
                FROM merma
                WHERE codigo LIKE ?
                   OR codigo_barra LIKE ?
                   OR nombre LIKE ?
                   OR marca LIKE ?
                   OR motivo LIKE ?
                   OR categoria LIKE ?
                   OR empleado LIKE ?
                ORDER BY fecha DESC
                LIMIT ?
            """, (
                patron, patron, patron, patron,
                patron, patron, patron, limite
            )).fetchall()

        else:

            filas = conn.execute("""
                SELECT
                    id,
                    codigo,
                    codigo_barra,
                    nombre,
                    marca,
                    cantidad,
                    motivo,
                    fecha,
                    empleado,
                    costo_unitario,
                    perdida_total,
                    categoria
                FROM merma
                ORDER BY fecha DESC
                LIMIT ?
            """, (limite,)).fetchall()

        return [dict(fila) for fila in filas]


def consultar_resumen_merma():
    """Obtiene estadísticas generales de la merma."""

    with conectar() as conn:

        resumen = conn.execute("""
            SELECT
                COUNT(*) AS registros,
                COALESCE(SUM(cantidad), 0) AS unidades,
                COALESCE(SUM(perdida_total), 0) AS perdida_total
            FROM merma
        """).fetchone()

        return {
            "registros": int(resumen["registros"] or 0),
            "unidades": int(resumen["unidades"] or 0),
            "perdida_total": round(
                float(resumen["perdida_total"] or 0), 2
            )
        }
