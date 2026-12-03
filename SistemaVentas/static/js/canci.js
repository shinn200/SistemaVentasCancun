
/* ==========================================
   CANCI - ASISTENTE VIRTUAL GLOBAL
   CervezaControl
========================================== */

document.addEventListener("DOMContentLoaded", () => {

    // ==========================================
    // ELEMENTOS DEL ASISTENTE
    // ==========================================

    const button = document.getElementById("assistant-button");
    const panel = document.getElementById("assistant-panel");
    const closeButton = document.getElementById("assistant-close");
    const form = document.getElementById("assistant-form");
    const input = document.getElementById("assistant-input");
    const messages = document.getElementById("assistant-messages");

    if (!button || !panel || !closeButton || !form || !input || !messages) {
        return;
    }

    if (panel.dataset.canciInicializado === "true") {
        return;
    }

    panel.dataset.canciInicializado = "true";

    // ==========================================
    // RUTAS AUTORIZADAS
    // ==========================================

    const rutasAccionesCanci = {
        inventario: "/?seccion=inventario",
        inventario_lista: "/inventario/productos",
        inventario_ingresar: "/inventario/ingresar?origen=menu",
        inventario_faltantes: "/inventario/faltantes",
        inventario_merma: "/inventario/merma-cambio",
        inventario_six: "/inventario/precios-six",
        inventario_precios: "/inventario/precios-descuentos",
        inventario_impuestos: "/inventario/impuestos",
        inventario_exportar: "/inventario/exportar",

        ventas: "/?seccion=ventas",
        ventas_efectivo: "/ventas/pagos-efectivo",
        ventas_tarjeta: "/ventas/pagos-tarjeta",
        estadisticas: "/?seccion=estadisticas",
        configuracion: "/?seccion=configuracion",
        ventas_dia: "/ventas/venta-dia",
        ventas_semanal: "/ventas/venta-semanal",
        ventas_mes: "/ventas/venta-mes",
        cierre_caja: "/ventas/cierre-caja"
    };

    // ==========================================
    // HISTORIAL DE CONVERSACIÓN
    // ==========================================

    // El servidor conserva la conversación en SQLite por cuenta de usuario.
    let historialCanci = [];

    let accionPendienteCanci = null;
    let temporizadorReposo = null;
    let canciEstaAtenta = false;

    const TIEMPO_REPOSO = 1500;

    // ==========================================
    // ANIMACIONES
    // ==========================================

    function animarCanci(animacion) {
        if (typeof window.canciAnimacion === "function") {
            window.canciAnimacion(animacion);
        }
    }
    
    // ==========================================
    // VOZ FEMENINA DE CANCI
    // ==========================================

    let vozCanci = null;
    let vozCanciActivada = true;

    function seleccionarVozCanci() {
        if (!("speechSynthesis" in window)) {
            console.warn("Este navegador no admite voz.");
            return;
        }

        const voces = window.speechSynthesis.getVoices();

        // Preferir voces femeninas en español de México.
        vozCanci =
            voces.find(voz =>
               voz.lang.toLowerCase() === "es-mx" &&
               /female|femenina|sabina|helena|paulina/i.test(voz.name)
            ) ||
            voces.find(voz =>
                voz.lang.toLowerCase() === "es-mx"
            ) ||
            voces.find(voz =>
                voz.lang.toLowerCase().startsWith("es")
            ) ||
            null;
    }

    if ("speechSynthesis" in window) {
        seleccionarVozCanci();

        window.speechSynthesis.onvoiceschanged =
            seleccionarVozCanci;
    }

    let temporizadorBocaCanci = null;

    function hablarCanci(texto) {
        if (!vozCanciActivada ||
            !("speechSynthesis" in window) ||
            !texto) {
            return;
        }

        window.speechSynthesis.cancel();

        const mensaje = new SpeechSynthesisUtterance(texto);

        if (vozCanci) {
            mensaje.voice = vozCanci;
        }

        mensaje.lang = vozCanci?.lang || "es-MX";
        mensaje.rate = 1;
        mensaje.pitch = 1.08;
        mensaje.volume = 1;

        mensaje.onstart = () => {
            animarCanci("explicar");
        };

        // SpeechSynthesis emite límites de palabra (no fonemas). Usamos la
        // vocal dominante de cada palabra como aproximación visual de visemas.
        mensaje.onboundary = (evento) => {
            if (typeof window.canciBoca !== "function") return;
            const inicio = Number(evento.charIndex || 0);
            const palabra = texto.slice(inicio).match(/^[^\s,.!?;:]+/)?.[0] || "";
            const vocales = palabra.toLowerCase().match(/[aeiouáéíóú]/g) || [];
            if (vocales.length) {
                const vocal = vocales[Math.min(vocales.length - 1, Math.floor(vocales.length / 2))]
                    .normalize("NFD").replace(/[\u0300-\u036f]/g, "");
                window.canciBoca(vocal);
                clearTimeout(temporizadorBocaCanci);
                temporizadorBocaCanci = setTimeout(() => {
                    if (typeof window.canciBocaCerrar === "function") window.canciBocaCerrar();
                }, 140);
            }
        };

        const finalizarVoz = () => {
            clearTimeout(temporizadorBocaCanci);
            if (typeof window.canciBocaCerrar === "function") window.canciBocaCerrar();
            animarCanci("reposo");
        };

        mensaje.onend = finalizarVoz;
        mensaje.onerror = finalizarVoz;

        window.speechSynthesis.speak(mensaje);
    }


    // ==========================================
    // ABRIR Y CERRAR EL CHAT
    // ==========================================

    function abrirCanci() {
        panel.hidden = false;
        input.focus();
        animarCanci("saludar");
    }

    function cerrarCanci() {
        panel.hidden = true;
        button.focus();
        animarCanci("reposo");
    }

    button.addEventListener("click", () => {
        if (panel.hidden) {
            abrirCanci();
        } else {
            cerrarCanci();
        }
    });

    closeButton.addEventListener("click", cerrarCanci);

    // ==========================================
    // MOSTRAR MENSAJES
    // ==========================================

    function limpiarRespuestaCanci(texto) {
        return String(texto || "")
            .replace(/```[\s\S]*?```/g, "")
            .replace(/^\s{0,3}#{1,6}\s+/gm, "")
            .replace(/\*\*(.*?)\*\*/g, "$1")
            .replace(/__(.*?)__/g, "$1")
            .replace(/\*(.*?)\*/g, "$1")
            .replace(/_(.*?)_/g, "$1")
            .replace(/^\s*[-*+]\s+/gm, "")
            .replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, "$1")
            .replace(/`([^`]+)`/g, "$1")
            .replace(/\n{3,}/g, "\n\n")
            .trim();
    }

    function agregarMensaje(texto, tipo) {
        texto = tipo === "bot" ? limpiarRespuestaCanci(texto) : String(texto || "");
        const mensaje = document.createElement("div");

        mensaje.className =
            `assistant-message assistant-message-${tipo}`;

        mensaje.textContent = texto;

        messages.appendChild(mensaje);
        messages.scrollTop = messages.scrollHeight;
    }

    // ==========================================
    // GUARDAR HISTORIAL
    // ==========================================

    function guardarHistorial() {
        // El backend guarda el intercambio en SQLite al completar cada respuesta.
        // Conservamos aquí una ventana corta para el contexto de esta sesión.
        historialCanci = historialCanci.slice(-12);
    }

    // ==========================================
    // RECUPERAR MENSAJES
    // ==========================================

    async function restaurarHistorial() {
        try {
            const response = await fetch("/api/canci/historial", {
                method: "GET",
                headers: { "Accept": "application/json" }
            });
            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || "No se pudo recuperar la conversación.");
            }

            historialCanci = Array.isArray(data.mensajes)
                ? data.mensajes.map(({ role, content }) => ({ role, content }))
                : [];

            messages.innerHTML = "";
            historialCanci.forEach((mensaje) => {
                agregarMensaje(mensaje.content, mensaje.role === "user" ? "user" : "bot");
            });
        } catch (error) {
            console.warn("No se pudo recuperar el historial de Canci:", error);
        }
    }

    restaurarHistorial();

    // ==========================================
    // DETECTAR SALUDOS
    // ==========================================

    function detectarSaludo(mensaje) {
        const texto = mensaje
            .trim()
            .toLowerCase()
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "");

        if (/\bhola+\b/.test(texto)) {
            animarCanci("saludar");
            return true;
        }

        return false;
    }

    // ==========================================
    // DETECTAR ESCRITURA
    // ==========================================

    input.addEventListener("input", () => {
        const escribiendo = input.value.trim().length > 0;

        clearTimeout(temporizadorReposo);

        if (escribiendo && !canciEstaAtenta) {
            animarCanci("atenta");
            canciEstaAtenta = true;
        }

        temporizadorReposo = setTimeout(() => {
            animarCanci("reposo");
            canciEstaAtenta = false;
        }, TIEMPO_REPOSO);
    });

    // ==========================================
    // NORMALIZAR CONFIRMACIONES
    // ==========================================

    function normalizarTexto(texto) {
        return texto
            .toLowerCase()
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .replace(/[¿?¡!.,;:]/g, "")
            .trim();
    }

    // ==========================================
    // CONFIRMAR ACCIONES PENDIENTES
    // ==========================================

    function procesarConfirmacion(pregunta) {
        const respuesta = normalizarTexto(pregunta);

        if (/^(si|claro|confirmo|adelante|hazlo|correcto)(\s|$)/.test(respuesta)) {

            const accion = accionPendienteCanci;
            accionPendienteCanci = null;

            if (
                Object.prototype.hasOwnProperty.call(
                    rutasAccionesCanci,
                    accion
                )
            ) {
                agregarMensaje(
                    "¡Claro! Voy a abrir la sección que confirmaste.",
                    "bot"
                );

                window.location.assign(
                    rutasAccionesCanci[accion]
                );

                return true;
            }
        }

        if (/^(no|cancelar|mejor no)(\s|$)/.test(respuesta)) {

            accionPendienteCanci = null;

            agregarMensaje(
                "De acuerdo, no abriré esa sección. ¿Qué necesitas que haga?",
                "bot"
            );

            animarCanci("atenta");

            return true;
        }

        agregarMensaje(
            "Para confirmar, responde «sí» o «no».",
            "bot"
        );

        return true;
    }

    // ==========================================
    // ENVIAR MENSAJES A GEMINI
    // ==========================================

    form.addEventListener("submit", async (event) => {

        event.preventDefault();

        const pregunta = input.value.trim();

        if (!pregunta) {
            return;
        }

        const esSaludo = detectarSaludo(pregunta);

        agregarMensaje(pregunta, "user");

        input.value = "";

        // Procesar confirmaciones pendientes.
        if (accionPendienteCanci) {
            procesarConfirmacion(pregunta);
            input.focus();
            return;
        }

        clearTimeout(temporizadorReposo);
        canciEstaAtenta = false;

        if (!esSaludo) {
            animarCanci("escuchar");
        }

        const botonEnviar = form.querySelector(
            'button[type="submit"]'
        );

        if (botonEnviar) {
            botonEnviar.disabled = true;
        }

        try {

            // Obtener periodo seleccionado en Estadísticas.
            const selectorPeriodo = document.getElementById(
                "statistics-period"
            );

            const periodoEstadisticas =
                selectorPeriodo?.value || "month";

            const response = await fetch("/api/canci/chat", {
                method: "POST",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify({
                    mensaje: pregunta,
                    periodo_estadisticas: periodoEstadisticas
                })
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(
                    data.error || "No pude procesar tu mensaje."
                );
            }

            // Mostrar y leer la respuesta limpia, sin Markdown.
            const respuestaLimpia = limpiarRespuestaCanci(data.respuesta);
            agregarMensaje(respuestaLimpia, "bot");
            hablarCanci(respuestaLimpia);

            // Guardar conversación.
            historialCanci.push(
                { role: "user", content: pregunta },
                { role: "model", content: data.respuesta }
            );

            guardarHistorial();

            // ======================================
            // ACCIONES QUE REQUIEREN CONFIRMACIÓN
            // ======================================

            if (
                data.requiere_confirmacion &&
                data.accion_sugerida
            ) {
                if (
                    Object.prototype.hasOwnProperty.call(
                        rutasAccionesCanci,
                        data.accion_sugerida
                    )
                ) {
                    accionPendienteCanci =
                        data.accion_sugerida;
                }
            }

            // ======================================
            // NAVEGACIÓN AUTOMÁTICA
            // ======================================

            if (
                data.accion &&
                Object.prototype.hasOwnProperty.call(
                    rutasAccionesCanci,
                    data.accion
                )
            ) {
                animarCanci("explicar");

                window.location.assign(
                    rutasAccionesCanci[data.accion]
                );

                return;
            }

            // ======================================
            // ANIMACIÓN DE RESPUESTA
            // ======================================

            if (data.animacion) {
                animarCanci(data.animacion);
            } else {
                animarCanci("explicar");
            }

        } catch (error) {

            console.error(
                "Error al comunicarse con Canci:",
                error
            );

            agregarMensaje(
                error.message || "No pude conectarme con el asistente.",
                "bot"
            );

            animarCanci("atenta");

        } finally {

            if (botonEnviar) {
                botonEnviar.disabled = false;
            }

            input.focus();
        }
    });

    console.log("Canci global inicializada correctamente.");
});