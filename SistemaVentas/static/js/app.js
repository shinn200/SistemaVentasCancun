document.addEventListener("DOMContentLoaded", () => {
    // ==========================================
    // ELEMENTOS PRINCIPALES
    // ==========================================
    const config = document.getElementById("configuracion-view");
    const placeholder = document.getElementById("placeholder-view");
    const title = document.getElementById("placeholder-title");
    const nav = document.querySelectorAll(".navigation .nav-item");

    const toggle = document.getElementById("assistant-enabled");
    const status = document.getElementById("assistant-toggle-status");
    const feedback = document.getElementById("configuration-feedback");

    // ==========================================
    // ROL DEL USUARIO
    // ==========================================
    const userRole = window.USER_ROLE;

    // ==========================================
    // PERMISOS POR ROL
    // ==========================================
    const permisos = {
        admin: ["Ventas", "Inventario", "Estadísticas", "Configuración"],
        ventas: ["Ventas", "Configuración"],
        inventario: ["Inventario", "Configuración"]
    };

    const vistasPermitidas = permisos[userRole] || [];
    console.log("Rol recibido:", userRole);
    console.log("Vistas permitidas:", vistasPermitidas);

    const adminUsersCard = document.getElementById("admin-users-card");
    if (adminUsersCard) {
        adminUsersCard.hidden = userRole !== "admin";
    }

    // ==========================================
    // MÓDULOS PRINCIPALES
    // ==========================================
    const views = {
        "Ventas": document.getElementById("ventas-view"),
        "Inventario": document.getElementById("inventario-view"),
        "Estadísticas": document.getElementById("estadisticas-view"),
        "Configuración": config
    };

    Object.entries(views).forEach(([name, view]) => {
        if (!view) {
            console.warn(`No se encontró el módulo "${name}".`);
        }
    });

    // ==========================================
    // OCULTAR OPCIONES NO PERMITIDAS
    // ==========================================
    nav.forEach(button => {
        button.hidden = !vistasPermitidas.includes(button.dataset.view);
    });

    // ==========================================
    // MENSAJES DE CONFIGURACIÓN
    // ==========================================
    function message(text) {
        if (!feedback) return;

        feedback.textContent = text;
        feedback.hidden = false;
    }

    // ==========================================
    // CAMBIAR ENTRE MÓDULOS
    // ==========================================
    function showView(name) {

        // Verificar permisos
        if (!vistasPermitidas.includes(name)) {
            console.warn("Acceso restringido al módulo:", name);
            return;
        }

        const selectedView = views[name];

        if (!selectedView) {
            console.warn(`No se encontró el módulo: ${name}`);
            return;
        }

        Object.values(views).forEach(view => {
            if (view) view.hidden = true;
        });

        if (placeholder) placeholder.hidden = true;

        selectedView.hidden = false;

        nav.forEach(button => {
            button.classList.toggle(
                "active",
                button.dataset.view === name
            );
        });

        if (name === "Configuración" && feedback) {
            feedback.hidden = true;
        }

        if (title) {
            title.textContent = name;
        }

        document.dispatchEvent(
            new CustomEvent("moduleChanged", {
                detail: { view: name }
            })
        );
    }

    // ==========================================
    // NAVEGACIÓN
    // ==========================================
    nav.forEach(button => {
        button.addEventListener("click", () => {
            showView(button.dataset.view);
        });
    });

    // Mostrar el primer módulo autorizado
    if (vistasPermitidas.length > 0) {
        showView(vistasPermitidas[0]);
    }
    // ==========================================
    // ASISTENTE VIRTUAL: CONFIGURACIÓN
    // ==========================================
    toggle?.addEventListener("change", () => {
        if (status) {
            status.textContent = toggle.checked
                ? "Actualmente activado"
                : "Actualmente desactivado";
        }

        message(
            toggle.checked
                ? "El asistente virtual está activado."
                : "El asistente virtual está desactivado en esta interfaz."
        );
    });

    // ==========================================
    // CONFIGURACIÓN: ACCIONES PROVISIONALES
    // ==========================================
    const usersModal = document.getElementById("users-modal");
    
    document.getElementById("manage-users-button")
        ?.addEventListener("click", () => {
            usersModal.hidden = false;
        });

    document.getElementById("close-users-modal")
        ?.addEventListener("click", () => {
            usersModal.hidden = true;
        });
        
    // Cerrar al hacer clic fuera del modal
    usersModal?.addEventListener("click", (event) => {
        if (event.target === usersModal) {
            usersModal.hidden = true;
        }
    });

    // Cerrar con tecla Escape
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && usersModal && !usersModal.hidden) {
            usersModal.hidden = true;
        }
    });

    
    // ==========================================
    // ADMINISTRAR USUARIOS: CONEXIÓN CON FLASK
    // ==========================================

    const usersForm = document.getElementById("create-user-form");
    const usersTableBody = document.getElementById("users-table-body");
    const usersFeedback = document.getElementById("users-modal-feedback");

    function showUsersFeedback(text, error = false) {
        if (!usersFeedback) return;

        usersFeedback.textContent = text;
        usersFeedback.style.color = error ? "#dc2626" : "#16a34a";
    }

    // Cargar usuarios desde la base de datos.
    async function loadUsers() {
        try {
            const response = await fetch("/api/usuarios", { cache: "no-store" });
            const data = await response.json();

            if (!response.ok) {
                showUsersFeedback(
                    data.error || "Error al cargar usuarios.",
                    true
                );
                return;
            }

            usersTableBody.innerHTML = "";

            data.usuarios.forEach(usuario => {
                const fila = document.createElement("tr");

                const nombre = document.createElement("td");
                nombre.textContent = usuario.nombre;

                const username = document.createElement("td");
                username.textContent = usuario.usuario;

                const rol = document.createElement("td");
                rol.textContent = usuario.rol;

                const acciones = document.createElement("td");

                if (usuario.rol === "admin") {
                    acciones.textContent = "Cuenta protegida";
                } else {
                    acciones.className = "users-actions-cell";

                    const cambiarUsuario = document.createElement("button");
                    cambiarUsuario.type = "button";
                    cambiarUsuario.className = "users-edit-button";
                    cambiarUsuario.textContent = "Cambiar usuario";
                    cambiarUsuario.dataset.userAction = "username";
                    cambiarUsuario.dataset.userId = usuario.id;
                    cambiarUsuario.dataset.currentUsername = usuario.usuario;

                    const cambiarContrasena = document.createElement("button");
                    cambiarContrasena.type = "button";
                    cambiarContrasena.className = "users-edit-button";
                    cambiarContrasena.textContent = "Contraseña";
                    cambiarContrasena.dataset.userAction = "password";
                    cambiarContrasena.dataset.userId = usuario.id;

                    const eliminar = document.createElement("button");
                    eliminar.type = "button";
                    eliminar.className = "users-delete-button";
                    eliminar.textContent = "Eliminar";
                    eliminar.dataset.userAction = "delete";
                    eliminar.dataset.userId = usuario.id;
                    eliminar.dataset.username = usuario.usuario;

                    acciones.append(cambiarUsuario, cambiarContrasena, eliminar);
                }

                fila.append(nombre, username, rol, acciones);
                usersTableBody.appendChild(fila);
            });

        } catch (error) {
            console.error("Error al cargar usuarios:", error);
            showUsersFeedback(
                "No se pudo conectar con el servidor.",
                true
            );
        }
    }

    // Acciones de empleados. La protección real también se valida en Flask.
    usersTableBody?.addEventListener("click", async (event) => {
        const boton = event.target.closest("button[data-user-action]");
        if (!boton) return;

        const id = boton.dataset.userId;
        const accion = boton.dataset.userAction;

        if (accion === "username") {
            const usuarioActual = boton.dataset.currentUsername || "";
            const nuevoUsuario = window.prompt(
                "Escribe el nuevo nombre de usuario:",
                usuarioActual
            );

            if (nuevoUsuario === null) return;
            if (!nuevoUsuario.trim()) {
                showUsersFeedback("El nombre de usuario no puede estar vacío.", true);
                return;
            }

            await ejecutarAccionUsuario(
                `/api/usuarios/${encodeURIComponent(id)}/usuario`,
                "PUT",
                { usuario: nuevoUsuario.trim() }
            );
            return;
        }

        if (accion === "password") {
            const nuevaContrasena = window.prompt(
                "Escribe la nueva contraseña (mínimo 8 caracteres):"
            );

            if (nuevaContrasena === null) return;
            if (nuevaContrasena.length < 8) {
                showUsersFeedback("La contraseña debe tener al menos 8 caracteres.", true);
                return;
            }

            await ejecutarAccionUsuario(
                `/api/usuarios/${encodeURIComponent(id)}/contrasena`,
                "PUT",
                { contrasena: nuevaContrasena }
            );
            return;
        }

        if (accion === "delete") {
            const nombreUsuario = boton.dataset.username || "este empleado";
            if (!window.confirm(
                `¿Seguro que deseas eliminar a "${nombreUsuario}"? Esta acción no se puede deshacer.`
            )) return;

            await ejecutarAccionUsuario(
                `/api/usuarios/${encodeURIComponent(id)}`,
                "DELETE"
            );
        }
    });

    async function ejecutarAccionUsuario(url, method, datos = null) {
        try {
            const opciones = {
                method,
                headers: { "Content-Type": "application/json" }
            };

            if (datos) opciones.body = JSON.stringify(datos);

            const response = await fetch(url, opciones);
            const resultado = await response.json();

            if (!response.ok) {
                showUsersFeedback(
                    resultado.error || "No se pudo completar la operación.",
                    true
                );
                return;
            }

            showUsersFeedback(resultado.mensaje || "Operación realizada correctamente.");
            await loadUsers();

        } catch (error) {
            console.error("Error al administrar empleado:", error);
            showUsersFeedback("Error de conexión con el servidor.", true);
        }
    }

    // Cargar usuarios al abrir el modal.
    document.getElementById("manage-users-button")
        ?.addEventListener("click", loadUsers);

    // Crear un usuario nuevo.
    usersForm?.addEventListener("submit", async (event) => {
        event.preventDefault();

        const datos = {
            nombre: document.getElementById("new-user-name").value.trim(),
            usuario: document.getElementById("new-user-username").value.trim(),
            contrasena: document.getElementById("new-user-password").value,
            rol: document.getElementById("new-user-role").value
        };

        try {
            const response = await fetch("/api/usuarios", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(datos)
            });

            const resultado = await response.json();

            if (!response.ok) {
                showUsersFeedback(
                    resultado.error || "No se pudo crear el usuario.",
                    true
                );
                return;
            }

            showUsersFeedback(resultado.mensaje);
            usersForm.reset();

            await loadUsers();

        } catch (error) {
            console.error("Error al crear usuario:", error);
            showUsersFeedback(
                "Error de conexión con el servidor.",
                true
            );
        }
    });

    // ==========================================
    // CERRAR SESIÓN
    // ==========================================
    function logout() {
        if (confirm("¿Deseas cerrar la sesión?")) {
            window.location.href = "/logout";
        }
    }

    document.getElementById("logout-button")
        ?.addEventListener("click", logout);

    // El botón de la tarjeta de usuario cierra la aplicación.
    document.getElementById("card-logout-button")
        ?.addEventListener("click", () => {
            window.location.href = "/logout";
        });
    // ==========================================
    // INVENTARIO: NAVEGACIÓN
    // ==========================================
    const inventario = document.getElementById("inventario-view");

    // Abrir Inventario general en la misma ventana.
    document
        .querySelector('[data-inventory-action="list"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/productos";
        });

    // Abrir Ingresar productos en la misma ventana.
    inventario
        ?.querySelector('[data-inventory-action="add"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/ingresar?origen=menu";
        });

    // Abrir Lista de precios por six.
    inventario
        ?.querySelector('[data-inventory-action="six-prices"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/precios-six";
        });

    // Abrir Productos faltantes en la misma ventana.
    inventario
        ?.querySelector('[data-inventory-action="alerts"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/faltantes";
        });

    inventario
        ?.querySelector('[data-inventory-action="prices"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/precios-descuentos";
        });

    inventario
        ?.querySelector('[data-inventory-action="waste"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/merma-cambio";
        });

    inventario
        ?.querySelector('[data-inventory-action="taxes"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/impuestos";
        });
    inventario
        ?.querySelector('[data-inventory-action="export"]')
        ?.addEventListener("click", () => {
            window.location.href = "/inventario/exportar";
        });
    // ==========================================
    // VENTAS: NAVEGACIÓN
    // ==========================================
    
    const ventas = document.getElementById("ventas-view");
    
    // Abrir módulo de cobro en efectivo.
    ventas
        ?.querySelector('[data-view="Pagos en efectivo"]')
        ?.addEventListener("click", () => {
            window.location.href = "/ventas/pagos-efectivo";
        });

    // Abrir módulo de pago con tarjeta.
    ventas
        ?.querySelector('[data-view="Pagos con tarjeta"]')
        ?.addEventListener("click", () => {
            window.location.href = "/ventas/pagos-tarjeta";
        });
    
    // Abrir módulo de cierre de caja.
    ventas
        ?.querySelector('[data-view="Corte de caja"]')
        ?.addEventListener("click", () => {
            window.location.href = "/ventas/cierre-caja";
        });

    // Abrir módulo de Venta del Día.
    ventas
        ?.querySelector('[data-view="Venta del día"]')
        ?.addEventListener("click", () => {
            window.location.href = "/ventas/venta-dia";
        });
    // ==========================================
    // INICIAR APLICACIÓN
    // ==========================================
    const parametros = new URLSearchParams(window.location.search);
    const seccion = parametros.get("seccion");

    if (seccion === "inventario") {
        showView("Inventario");

    } else if (seccion === "estadisticas") {
        showView("Estadísticas");

    } else if (seccion === "configuracion") {
        showView("Configuración");

    } else if (seccion === "ventas") {
        showView("Ventas");

    } else {
        showView(vistasPermitidas[0] || "Ventas");
    }
});

// ==========================================
// CONTROL DEL ASISTENTE DESDE CONFIGURACIÓN
// ==========================================
document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("assistant-enabled");
    const status = document.getElementById("assistant-toggle-status");
    const button = document.getElementById("assistant-button");
    const panel = document.getElementById("assistant-panel");

    if (!toggle || !button) {
        console.warn(
            "No se encontró el interruptor o el botón de Canci."
        );
        return;
    }

    function actualizarAsistente() {
        const activado = toggle.checked;

        // Mostrar u ocultar el botón flotante.
        button.hidden = !activado;

        // Cerrar el chat si se desactiva.
        if (!activado && panel) {
            panel.hidden = true;
        }

        if (status) {
            status.textContent = activado
                ? "Actualmente activado"
                : "Actualmente desactivado";
        }
    }

    toggle.addEventListener("change", actualizarAsistente);

    // Aplicar el estado inicial.
    actualizarAsistente();
});

// ==========================================
// VENTA SEMANAL
// ==========================================

document.addEventListener("DOMContentLoaded", () => {
    const botonVentaSemanal = document.querySelector(
        '#ventas-view [data-view="Venta semanal"]'
    );

    if (botonVentaSemanal) {
        botonVentaSemanal.addEventListener("click", () => {
            window.location.assign("/ventas/venta-semanal");
        });
    } else {
        console.error("No se encontró la tarjeta Venta semanal");
    }
});

// ==========================================
// VENTA SEMANAL: CONSULTAR Y MOSTRAR DATOS
// ==========================================

document.addEventListener("DOMContentLoaded", () => {

    const tabla = document.getElementById("tabla-ventas-semanales");

    // Evitar que este código afecte otras páginas.
    if (!tabla) return;

    const totalSemanal = document.getElementById("total-semanal");
    const totalEfectivo = document.getElementById("total-efectivo");
    const totalTarjeta = document.getElementById("total-tarjeta");
    const botonReporte = document.getElementById("btn-generar-reporte");

    if (botonReporte) {
        
        botonReporte.addEventListener("click", async () => {
            
            if (botonReporte.disabled) return;

            botonReporte.disabled = true;
            botonReporte.textContent = "Generando PDF...";
            
            try {
                
                const respuesta = await fetch(
                    "/api/ventas/semanales/pdf"
                );

                const resultado = await respuesta.json();
                
                if (!respuesta.ok) {
                    throw new Error(
                        resultado.error || "No se pudo generar el PDF."
                    );
                }

                if (!window.pywebview || !window.pywebview.api) {
                    throw new Error(
                        "Abre el sistema desde PyWebView para guardar el PDF."
                    );
                }

                const guardado = await window.pywebview.api.guardar_archivo(
                    resultado.nombre,
                    resultado.contenido
                );

                if (guardado.error) {
                    throw new Error(guardado.error);
                }

                if (guardado.cancelado) {
                    return;
                }

                alert("¡Reporte semanal guardado correctamente!");

            } catch (error) {
                console.error(error);
                alert(error.message);

            } finally {
                botonReporte.disabled = false;
                botonReporte.textContent = "Generar Reporte";

            }
        });
    }

    const formatoDinero = valor =>
        Number(valor || 0).toLocaleString("es-MX", {
            style: "currency",
            currency: "MXN"
        });

    // ==========================================
    // CARGAR REPORTE SEMANAL
    // ==========================================

    async function cargarVentasSemanales() {

        tabla.innerHTML = `
            <tr>
                <td colspan="7">Cargando reporte semanal...</td>
            </tr>
        `;

        try {

            const respuesta = await fetch("/api/ventas/semanales", {
                cache: "no-store"
            });

            const datos = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(
                    datos.error || "No se pudo cargar el reporte."
                );
            }

            totalSemanal.textContent =
                formatoDinero(datos.total_semanal);

            totalEfectivo.textContent =
                formatoDinero(datos.total_efectivo);

            totalTarjeta.textContent =
                formatoDinero(datos.total_tarjeta);

            tabla.innerHTML = "";

            if (!datos.semanas || datos.semanas.length === 0) {

                tabla.innerHTML = `
                    <tr>
                        <td colspan="7">
                            No hay ventas registradas.
                        </td>
                    </tr>
                `;

                return;
            }

            datos.semanas.forEach(semana => {

                const fila = document.createElement("tr");

                fila.innerHTML = `
                    <td>Semana ${semana.numero}</td>
                    <td>${semana.periodo}</td>
                    <td>${formatoDinero(semana.efectivo)}</td>
                    <td>${formatoDinero(semana.tarjeta)}</td>
                    <td>${formatoDinero(semana.total)}</td>
                    <td>${semana.productos}</td>
                    <td>
                        <button
                            type="button"
                            class="btn-detalle-semanal"
                            data-inicio="${semana.inicio}"
                        >
                            Ver productos
                        </button>
                    </td>
                `;

                tabla.appendChild(fila);
            });

        } catch (error) {

            console.error("Error en ventas semanales:", error);

            tabla.innerHTML = `
                <tr>
                    <td colspan="7">
                        ${error.message}
                    </td>
                </tr>
            `;
        }
    }

    // ==========================================
    // CONSULTAR PRODUCTOS DE UNA SEMANA
    // ==========================================

    tabla.addEventListener("click", async event => {

        const boton = event.target.closest(".btn-detalle-semanal");

        if (!boton) return;

        const fechaInicio = boton.dataset.inicio;

        boton.disabled = true;
        boton.textContent = "Consultando...";

        try {

            const respuesta = await fetch(
                `/api/ventas/semanales/${fechaInicio}/productos`,
                {
                    cache: "no-store"
                }
            );

            const datos = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(
                    datos.error || "No se pudieron consultar los productos."
                );
            }

            if (!datos.productos || datos.productos.length === 0) {
                alert("Esta semana no tiene productos vendidos.");
                return;
            }

            const contenido = datos.productos.map(producto => {

                return (
                    `${producto.nombre} | ` +
                    `Presentación: ${producto.presentacion || "-"} | ` +
                    `Cantidad: ${producto.cantidad} | ` +
                    `Total: ${formatoDinero(producto.total)}`
                );

            }).join("\n");

            alert("PRODUCTOS VENDIDOS\n\n" + contenido);

        } catch (error) {

            console.error(error);
            alert(error.message);

        } finally {

            boton.disabled = false;
            boton.textContent = "Ver productos";
        }
    });

    // ==========================================
    // INICIAR REPORTE
    // ==========================================

    cargarVentasSemanales();

});

// Navegación hacia Venta por mes
document.addEventListener("DOMContentLoaded", () => {
    const botonVentaMes = document.querySelector(
        '#ventas-view [data-view="Venta por mes"]'
    );

    if (botonVentaMes) {
        botonVentaMes.addEventListener("click", () => {
            window.location.href = "/ventas/venta-mes";
        });
    } else {
        console.error("No se encontró la tarjeta Venta por mes");
    }
});

// BOTÓN REGRESAR DESDE VENTA MENSUAL
document.addEventListener("DOMContentLoaded", () => {
    const botonRegresar = document.getElementById("btn-regresar-ventas");

    if (botonRegresar) {
        botonRegresar.addEventListener("click", () => {
            window.location.href = "/?seccion=ventas";
        });
    }
});

// ==========================================
// VENTA MENSUAL: PERIODOS AUTOMÁTICOS DE 30 DÍAS
// ==========================================

document.addEventListener("DOMContentLoaded", () => {

    const tabla = document.getElementById("tabla-ventas-mensuales");

    // Solo se ejecuta en la página de venta mensual.
    if (!tabla) return;

    const totalMensual = document.getElementById(
        "resumen-total-mensual"
    );

    const totalEfectivo = document.getElementById(
        "resumen-efectivo-mensual"
    );

    const totalTarjeta = document.getElementById(
        "resumen-tarjeta-mensual"
    );

    const botonPDF = document.getElementById(
        "btn-generar-reporte-mensual"
    );

    const modal = document.getElementById(
        "modal-detalle-mensual"
    );

    const cerrarModal = document.getElementById(
        "cerrar-detalle-mensual"
    );

    const tituloDetalle = document.getElementById(
        "detalle-titulo-mensual"
    );

    const tablaDetalle = document.getElementById(
        "detalle-productos-mensual"
    );

    const formatoDinero = valor =>
        Number(valor || 0).toLocaleString("es-MX", {
            style: "currency",
            currency: "MXN"
        });

    // Regresar al menú de ventas.
    document.getElementById("btn-regresar-ventas")
        ?.addEventListener("click", () => {
            window.location.href = "/?seccion=ventas";
        });

    // ==========================================
    // CARGAR PERIODOS
    // ==========================================

    async function cargarVentasMensuales() {

        tabla.innerHTML = `
            <tr>
                <td colspan="7">Calculando periodos de 30 días...</td>
            </tr>
        `;

        try {

            const respuesta = await fetch(
                "/api/ventas/mensuales",
                { cache: "no-store" }
            );

            const datos = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(
                    datos.error || "No se pudo cargar el reporte."
                );
            }

            totalMensual.textContent =
                formatoDinero(datos.total_mensual);

            totalEfectivo.textContent =
                formatoDinero(datos.total_efectivo);

            totalTarjeta.textContent =
                formatoDinero(datos.total_tarjeta);

            tabla.innerHTML = "";

            if (!datos.meses || datos.meses.length === 0) {

                tabla.innerHTML = `
                    <tr>
                        <td colspan="7">
                            Todavía no hay periodos completos de 30 días.
                        </td>
                    </tr>
                `;

                return;
            }

            datos.meses.forEach(periodo => {

                const fila = document.createElement("tr");

                fila.innerHTML = `
                    <td>Periodo ${periodo.numero}</td>
                    <td>${periodo.periodo}</td>
                    <td>${formatoDinero(periodo.efectivo)}</td>
                    <td>${formatoDinero(periodo.tarjeta)}</td>
                    <td>${formatoDinero(periodo.total)}</td>
                    <td>${periodo.productos}</td>
                    <td>
                        <button
                            type="button"
                            class="btn-detalle-mensual"
                            data-inicio="${periodo.inicio}"
                            data-periodo="${periodo.periodo}">
                            Ver productos
                        </button>
                    </td>
                `;

                tabla.appendChild(fila);
            });

        } catch (error) {

            console.error("Error en ventas mensuales:", error);

            tabla.innerHTML = `
                <tr>
                    <td colspan="7">${error.message}</td>
                </tr>
            `;
        }
    }

    // ==========================================
    // VER PRODUCTOS DEL PERIODO
    // ==========================================

    tabla.addEventListener("click", async event => {

        const boton = event.target.closest(
            ".btn-detalle-mensual"
        );

        if (!boton) return;

        const fechaInicio = boton.dataset.inicio;
        const periodo = boton.dataset.periodo;

        boton.disabled = true;
        boton.textContent = "Consultando...";

        try {

            const respuesta = await fetch(
                `/api/ventas/mensuales/${fechaInicio}/productos`,
                { cache: "no-store" }
            );

            const datos = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(
                    datos.error || "No se pudieron consultar los productos."
                );
            }

            tituloDetalle.textContent =
                `Productos vendidos: ${periodo}`;

            tablaDetalle.innerHTML = "";

            if (!datos.productos || datos.productos.length === 0) {

                tablaDetalle.innerHTML = `
                    <tr>
                        <td colspan="3">
                            No se registraron productos en este periodo.
                        </td>
                    </tr>
                `;

            } else {

                datos.productos.forEach(producto => {

                    const fila = document.createElement("tr");

                    fila.innerHTML = `
                        <td>${producto.nombre || "-"}</td>
                        <td>${producto.cantidad || 0}</td>
                        <td>${formatoDinero(producto.total)}</td>
                    `;

                    tablaDetalle.appendChild(fila);
                });
            }

            modal.style.display = "flex";

        } catch (error) {

            console.error(error);
            alert(error.message);

        } finally {

            boton.disabled = false;
            boton.textContent = "Ver productos";
        }
    });

    cerrarModal?.addEventListener("click", () => {
        modal.style.display = "none";
    });

    modal?.addEventListener("click", event => {
        if (event.target === modal) {
            modal.style.display = "none";
        }
    });

    // ==========================================
    // GENERAR PDF
    // ==========================================

    botonPDF?.addEventListener("click", async () => {

        botonPDF.disabled = true;
        botonPDF.textContent = "Generando PDF...";

        try {

            const respuesta = await fetch(
                "/api/ventas/mensuales/pdf"
            );

            const resultado = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(
                    resultado.error || "No se pudo generar el PDF."
                );
            }

            if (!window.pywebview?.api) {
                throw new Error(
                    "Abre el sistema desde PyWebView para guardar el PDF."
                );
            }

            const guardado = await window.pywebview.api.guardar_archivo(
                resultado.nombre,
                resultado.contenido
            );

            if (guardado.error) {
                throw new Error(guardado.error);
            }

            if (!guardado.cancelado) {
                alert("¡Reporte mensual guardado correctamente!");
            }

        } catch (error) {

            console.error(error);
            alert(error.message);

        } finally {

            botonPDF.disabled = false;
            botonPDF.textContent = "📄 Generar Reporte";
        }
    });

    // Cargar automáticamente al abrir la página.
    cargarVentasMensuales();

});

// ==========================================
// ESTADÍSTICAS: INVERSIÓN INICIAL
// ==========================================

document.addEventListener("DOMContentLoaded", function () {

    const input = document.getElementById("initial-investment-input");
    const button = document.getElementById("save-investment-button");
    const message = document.getElementById("investment-save-message");
    const display = document.querySelector('[data-stat="initial_investment"]');

    if (!input || !button || !message || !display) return;

    // Consultar inversión guardada al abrir estadísticas
    fetch("/api/estadisticas/inversion")
        .then(response => response.json())
        .then(data => {
            if (data.inversion_inicial !== undefined) {
                input.value = data.inversion_inicial;
                display.textContent = formatoMoneda(data.inversion_inicial);
            }
        })
        .catch(error => console.error("Error al cargar inversión:", error));

    // Guardar inversión
    button.addEventListener("click", async function () {

        const inversion = parseFloat(input.value);

        if (isNaN(inversion) || inversion < 0) {
            message.textContent = "Ingresa una cantidad válida.";
            return;
        }

        button.disabled = true;
        message.textContent = "Guardando...";

        try {
            const response = await fetch("/api/estadisticas/inversion", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ inversion })
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || "No se pudo guardar.");
            }

            display.textContent = formatoMoneda(data.inversion_inicial);
            message.textContent = "Inversión guardada correctamente.";
            document.dispatchEvent(new Event("investmentUpdated"));
        } catch (error) {
            message.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

    function formatoMoneda(cantidad) {
        return new Intl.NumberFormat("es-MX", {
            style: "currency",
            currency: "MXN"
        }).format(cantidad);
    }

});


// ==========================================
// ESTADÍSTICAS: CONEXIÓN CON VENTAS REALES
// ==========================================

document.addEventListener("DOMContentLoaded", () => {
    const periodoSelect = document.getElementById("statistics-period");
    const limiteSelect = document.getElementById("top-products-limit");
    const listaProductos = document.getElementById("best-products-list");

    const formatoMoneda = cantidad =>
        new Intl.NumberFormat("es-MX", {
            style: "currency",
            currency: "MXN"
        }).format(Number(cantidad) || 0);


    function actualizarDato(nombre, valor) {
        document
            .querySelectorAll(`[data-stat="${nombre}"]`)
            .forEach(elemento => {
                elemento.textContent = valor;
            });
    }

    function escapeHTML(texto) {
        return String(texto ?? "").replace(/[&<>"']/g, caracter => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#039;"
        })[caracter]);
    }

    async function cargarEstadisticas() {
        if (!periodoSelect) return;

        const periodo = periodoSelect.value;
        const limite = limiteSelect?.value || 5;

        try {
            const respuesta = await fetch(
                `/api/estadisticas?periodo=${encodeURIComponent(periodo)}&top=${encodeURIComponent(limite)}`,
                { cache: "no-store" }
            );

            const datos = await respuesta.json();

            if (!respuesta.ok) {
                throw new Error(datos.error || "No se pudieron cargar las estadísticas.");
            }

            // Indicadores principales del diseño de referencia
            actualizarDato("total_profit", formatoMoneda(datos.total_profit));
            actualizarDato("estimated_profit", formatoMoneda(datos.estimated_profit));
            actualizarDato("card_sales", formatoMoneda(datos.card_sales));
            actualizarDato("cash_sales", formatoMoneda(datos.cash_sales));
            actualizarDato("sales_count", datos.sales_count ?? 0);
            actualizarDato("cash_sales_count", datos.cash_sales_count ?? 0);
            actualizarDato("card_sales_count", datos.card_sales_count ?? 0);

            // Proyección de venta del inventario completo
            actualizarDato("potential_unit", formatoMoneda(datos.potential_unit));
            actualizarDato("potential_six", formatoMoneda(datos.potential_six));
            actualizarDato("estimated_unit", formatoMoneda(datos.estimated_unit));
            actualizarDato("estimated_six", formatoMoneda(datos.estimated_six));
            actualizarDato("cost_stock", formatoMoneda(datos.cost_stock));
            actualizarDato("net_unit", formatoMoneda(datos.net_unit));
            actualizarDato("net_six", formatoMoneda(datos.net_six));

            // Resumen financiero
            actualizarDato("revenue", formatoMoneda(datos.revenue));
            actualizarDato("net_profit", formatoMoneda(datos.net_profit));
            actualizarDato("cost_of_goods", formatoMoneda(datos.cost_of_goods));
            actualizarDato("expenses", formatoMoneda(datos.expenses));

            // Reflejar cada categoría de gastos fijos en el desglose visual.
            const gastosFijos = datos.fixed_expenses || {};
            ["sueldos", "renta", "agua", "luz", "internet", "otros"].forEach(categoria => {
                const celda = document.querySelector(`[data-expense="${categoria}"]`);
                if (celda) celda.textContent = formatoMoneda(gastosFijos[categoria] || 0);
            });
            const totalGastos = document.querySelector("[data-expense-total]");
            if (totalGastos) totalGastos.textContent = formatoMoneda(
                gastosFijos.total ?? datos.expenses ?? 0
            );

            // Inversión
            actualizarDato("initial_investment", formatoMoneda(datos.initial_investment));
            actualizarDato("recovered", formatoMoneda(datos.recovered));
            actualizarDato("pending", formatoMoneda(datos.pending));
            actualizarDato("excess_profit", formatoMoneda(datos.excess_profit));

            const porcentaje = Number(datos.investment_percent) || 0;
            const recuperada = porcentaje >= 100;

            // Cambiar estado de la tarjeta Ganancia de tu venta
            const tarjetaGanancia = document.getElementById("profit-panel");
            const subtituloGanancia = document.getElementById("profit-subtitle");
            
            if (tarjetaGanancia) {
                tarjetaGanancia.classList.toggle("recovered", recuperada);
                tarjetaGanancia.classList.toggle("not-recovered", !recuperada);

                if (subtituloGanancia) {
                    subtituloGanancia.textContent = recuperada
                        ? "Tu inversión ya fue recuperada"
                        : "Aún no se ha recuperado tu inversión";
                }

                // Mientras no se recupere la inversión, mostrar ganancia neta en cero
                tarjetaGanancia
                    .querySelectorAll('[data-stat="net_profit"]')
                    .forEach(elemento => {
                        elemento.textContent = formatoMoneda(datos.net_profit);
                    });
            }



            // Cambiar color de toda la tarjeta de inversión
            const tarjetaInversion = document.querySelector(
                "#estadisticas-view .investment-panel"
            );

            if (tarjetaInversion) {
                tarjetaInversion.classList.toggle("investment-recovered", recuperada);
                tarjetaInversion.classList.toggle("investment-pending", !recuperada);
            }

            // Cambiar color del círculo
            const circulo = document.getElementById("investment-chart");

            if (circulo) {
                const avance = Math.max(0, Math.min(porcentaje, 100));

                circulo.style.setProperty(
                    "--investment-angle",
                    `${avance * 3.6}deg`
                );

                circulo.classList.toggle("investment-recovered", recuperada);
                circulo.classList.toggle("investment-pending", !recuperada);

                circulo.setAttribute(
                    "aria-label",
                    `${porcentaje.toFixed(2)}% de inversión recuperada`
                );
            }

            // Mostrar porcentaje real, incluso si supera 100%
            actualizarDato("investment_percent", `${porcentaje.toFixed(2)}%`);
            actualizarDato("investment_message", datos.message || "");

            // Barra de progreso: visualmente máximo 100%
            const barraInversion = document.getElementById(
                "investment-progress-bar"
            );

            if (barraInversion) {
                barraInversion.style.width =
                    `${Math.max(0, Math.min(porcentaje, 100))}%`;
            }

            // Productos más vendidos
            if (listaProductos) {
                const productos = datos.best_products || [];

                if (productos.length === 0) {
                    listaProductos.innerHTML = `
                        <p class="statistics-empty">
                            Todavía no hay ventas registradas en este periodo.
                        </p>
                    `;
                } else {
                    const maxUnidades = Math.max(
                        ...productos.map(p => Number(p.unidades) || 0),
                        1
                    );

                    function rutaFotoEstadistica(foto) {
                        if (!foto) return "";

                        foto = String(foto).trim();

                        if (/^(https?:|data:)/i.test(foto)) {
                            return foto;
                        }

                        if (foto.startsWith("/")) {
                            return foto;
                        }

                        if (foto.startsWith("static/")) {
                            return "/" + foto;
                        }

                        return "/static/" + foto;
                    }

                    listaProductos.innerHTML = productos.map((producto, indice) => {
                        const unidades = Number(producto.unidades) || 0;

                        const porcentaje = Math.max(
                            0,
                            Math.min((unidades / maxUnidades) * 100, 100)
                        );

                        const foto = rutaFotoEstadistica(producto.foto);

                        return `
                            <div class="best-product-item">

                                <span class="best-product-position">
                                    ${indice + 1}
                                </span>

                                <div class="best-product-image">
                                    ${
                                        foto
                                            ? `<img src="${escapeHTML(foto)}"
                                                    alt="${escapeHTML(producto.nombre)}"
                                                    onerror="this.style.display='none';">`
                                            : `<span>📦</span>`
                                    }
                                </div>

                                <div class="best-product-info">

                                    <strong>
                                        ${escapeHTML(producto.nombre)}
                                    </strong>

                                    <div class="best-product-bar-container">
                                        <div
                                            class="best-product-bar"
                                            style="width: ${porcentaje}%">
                                        </div>
                                    </div>

                                </div>

                                <div class="best-product-data">
                                    <strong>${unidades}</strong>
                                    <small>vendidas</small>
                                </div>

                            </div>
                        `;
                    }).join("");
                }
            }

            // Pérdidas
            const perdidas = datos.losses || {};

            const categoriasPerdidas = [
                { key: "robo", nombre: "Robo", color: "#ef5360" },
                { key: "otro", nombre: "Otro", color: "#ffa72b" },
                { key: "dano", nombre: "Daño", color: "#347fe8" },
                { key: "caducidad", nombre: "Caducidad", color: "#9654e8" }
            ];

            const totalPerdidas = Number(datos.total_losses) || 0;

            const graficaPerdidas = document.getElementById("losses-chart");
            const listaPerdidas = document.querySelector(
                "#estadisticas-view .losses-list"
            );

            // Obtener valores de cada categoría
            const valoresPerdidas = categoriasPerdidas.map(categoria => ({
                ...categoria,
                monto: Number(perdidas[categoria.key]) || 0
            }));

            // Calcular porcentajes
            valoresPerdidas.forEach(categoria => {
                categoria.porcentaje = totalPerdidas > 0
                    ? (categoria.monto / totalPerdidas) * 100
                    : 0;
            });

            // Actualizar gráfica circular
            if (graficaPerdidas) {
                let grados = 0;

                const segmentos = valoresPerdidas.map(categoria => {
                    const inicio = grados;
                    grados += categoria.porcentaje * 3.6;

                    return `${categoria.color} ${inicio}deg ${grados}deg`;
                });

                graficaPerdidas.style.background = totalPerdidas > 0
                    ? `conic-gradient(${segmentos.join(", ")})`
                    : "#e8edf4";

                graficaPerdidas.setAttribute(
                    "aria-label",
                    `Total de pérdidas: ${formatoMoneda(totalPerdidas)}`
                );
            }

            // Ordenar categorías de mayor a menor pérdida
            const categoriasOrdenadas = [...valoresPerdidas].sort(
                (a, b) => b.monto - a.monto
            );

            // Actualizar lista de categorías
            if (listaPerdidas) {
                categoriasOrdenadas.forEach(categoria => {
                    const fila = listaPerdidas.querySelector(
                        `[data-loss="${categoria.key}"]`
                    )?.closest(".loss-row");

                    if (!fila) return;

                    const nombre = fila.querySelector("span:nth-child(2)");
                    const monto = fila.querySelector("strong[data-loss]");

                    if (nombre) {
                        nombre.textContent = categoria.nombre;

                        if (
                            categoria.monto > 0 &&
                            categoria.monto === categoriasOrdenadas[0].monto
                        ) {
                            nombre.textContent += " · Mayor pérdida";
                        } else if (
                            categoria.monto > 0 &&
                            categoria.monto === categoriasOrdenadas[categoriasOrdenadas.length - 1].monto
                        ) {
                            nombre.textContent += " · Menor pérdida";
                        }
                    }

                    if (monto) {
                        monto.textContent =
                            `${formatoMoneda(categoria.monto)} · ${categoria.porcentaje.toFixed(2)}%`;
                    }

                    // Mover fila según el monto de pérdida
                    listaPerdidas.appendChild(fila);
                });
            }

            actualizarDato("total_losses", formatoMoneda(totalPerdidas));

        } catch (error) {
            console.error("Error al cargar estadísticas:", error);
        }
    }

    // Actualizar al cambiar el periodo
    periodoSelect?.addEventListener("change", cargarEstadisticas);

    // Actualizar al cambiar Top 5 / Top 10
    limiteSelect?.addEventListener("change", cargarEstadisticas);

    // Actualizar al entrar al módulo
    document.addEventListener("moduleChanged", evento => {
        if (evento.detail?.view === "Estadísticas") {
            cargarEstadisticas();
        }
    });

    // Actualizar cuando se guarda la inversión
    document.addEventListener("investmentUpdated", cargarEstadisticas);

    // Carga inicial
    cargarEstadisticas();
});


// ==========================================
// ESTADÍSTICAS: ABRIR EXPORTADOR
// ==========================================

document.addEventListener("DOMContentLoaded", () => {
    const boton = document.getElementById(
        "export-statistics-button"
    );

    if (!boton || boton.dataset.listenerAdded === "true") {
        return;
    }

    boton.dataset.listenerAdded = "true";

    boton.addEventListener("click", () => {
        const selectorPeriodo = document.getElementById(
            "statistics-period"
        );

        const periodo = selectorPeriodo
            ? selectorPeriodo.value
            : "today";

        window.location.href =
            "/estadisticas/exportar?periodo=" +
            encodeURIComponent(periodo);
    });
});

// ==========================================
// GASTOS FIJOS: CONTROLADOR COMPATIBLE CON VISTAS DINÁMICAS
// Los módulos se insertan después de DOMContentLoaded; por eso se
// utilizan eventos delegados en document y no listeners al elemento.
 // ==========================================
(() => {
    const categories = ["sueldos", "renta", "agua", "luz", "internet", "otros"];
    const money = value => new Intl.NumberFormat("es-MX", {
        style: "currency", currency: "MXN"
    }).format(Number(value) || 0);

    const get = id => document.getElementById(id);
    const getForm = () => get("fixed-expenses-form");

    function updateExpenseTable(data = {}) {
        categories.forEach(key => {
            const cell = document.querySelector(`[data-expense="${key}"]`);
            if (cell) cell.textContent = money(data[key] || 0);
        });
        const total = Number(data.total ?? categories.reduce(
            (sum, key) => sum + (Number(data[key]) || 0), 0
        ));
        const totalCell = document.querySelector("[data-expense-total]");
        if (totalCell) totalCell.textContent = money(total);

        document.querySelectorAll('[data-stat="expenses"]').forEach(el => {
            el.textContent = money(total);
        });
    }

    function updatePreview() {
        const form = getForm();
        if (!form) return;
        const total = categories.reduce((sum, key) => {
            const input = form.elements.namedItem(key);
            return sum + (Number(input?.value) || 0);
        }, 0);
        const preview = get("fixed-expenses-total-preview");
        if (preview) preview.textContent = money(total);
    }

    async function loadFixedExpenses() {
        const response = await fetch("/api/gastos-fijos", { cache: "no-store" });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "No se pudieron cargar los gastos fijos.");

        const gastos = data.gastos || {};
        const form = getForm();
        categories.forEach(key => {
            const input = form?.elements.namedItem(key);
            if (input) input.value = Number(gastos[key] || 0).toFixed(2);
        });
        updatePreview();
        updateExpenseTable(gastos);
        return gastos;
    }

    async function openExpensesModal() {
        const modal = get("fixed-expenses-modal");
        if (!modal) {
            console.error("No se encontró #fixed-expenses-modal en la vista de Estadísticas.");
            return;
        }
        modal.hidden = false;
        document.body.classList.add("modal-open");
        const feedback = get("fixed-expenses-feedback");
        if (feedback) feedback.textContent = "Cargando gastos...";
        try {
            await loadFixedExpenses();
            if (feedback) feedback.textContent = "";
            getForm()?.elements.namedItem("sueldos")?.focus();
        } catch (error) {
            if (feedback) feedback.textContent = error.message;
            console.error("Error al consultar gastos fijos:", error);
        }
    }

    function closeExpensesModal() {
        const modal = get("fixed-expenses-modal");
        if (modal) modal.hidden = true;
        document.body.classList.remove("modal-open");
        const feedback = get("fixed-expenses-feedback");
        if (feedback) feedback.textContent = "";
    }

    // Click delegado: funciona incluso si Estadísticas se inserta dinámicamente.
    document.addEventListener("click", event => {
        if (event.target.closest("#open-fixed-expenses-button")) {
            event.preventDefault();
            openExpensesModal();
            return;
        }
        if (
            event.target.closest("#close-fixed-expenses-button") ||
            event.target.closest("#cancel-fixed-expenses-button")
        ) {
            event.preventDefault();
            closeExpensesModal();
            return;
        }
        const modal = get("fixed-expenses-modal");
        if (modal && event.target === modal) closeExpensesModal();
    });

    document.addEventListener("input", event => {
        if (event.target.matches("#fixed-expenses-form input[type='number']")) {
            updatePreview();
        }
    });

    document.addEventListener("submit", async event => {
        if (!event.target.matches("#fixed-expenses-form")) return;
        event.preventDefault();

        const form = event.target;
        const saveButton = get("save-fixed-expenses-button");
        const feedback = get("fixed-expenses-feedback");
        const values = {};

        for (const key of categories) {
            const input = form.elements.namedItem(key);
            const value = Number(input?.value);
            if (!Number.isFinite(value) || value < 0) {
                if (feedback) feedback.textContent = "Ingresa importes válidos y no negativos.";
                input?.focus();
                return;
            }
            values[key] = Math.round(value * 100) / 100;
        }

        if (saveButton) saveButton.disabled = true;
        if (feedback) feedback.textContent = "Guardando gastos...";
        try {
            const response = await fetch("/api/gastos-fijos", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(values)
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "No se pudieron guardar los gastos.");

            updateExpenseTable(data.gastos || values);
            if (feedback) feedback.textContent = data.mensaje || "Gastos guardados correctamente.";
            document.dispatchEvent(new Event("fixedExpensesUpdated"));
            document.dispatchEvent(new Event("investmentUpdated"));

            // Refresca los KPIs y el desglose cuando existe el selector del módulo.
            const period = get("statistics-period");
            if (period) period.dispatchEvent(new Event("change", { bubbles: true }));
            setTimeout(closeExpensesModal, 700);
        } catch (error) {
            if (feedback) feedback.textContent = error.message;
            console.error("Error al guardar gastos fijos:", error);
        } finally {
            if (saveButton) saveButton.disabled = false;
        }
    });

    document.addEventListener("keydown", event => {
        const modal = get("fixed-expenses-modal");
        if (event.key === "Escape" && modal && !modal.hidden) closeExpensesModal();
    });

    // La vista puede estar ya montada o aparecer después.
    document.addEventListener("moduleChanged", event => {
        if (event.detail?.view === "Estadísticas") {
            loadFixedExpenses().catch(error => console.error(error));
        }
    });
    if (document.readyState !== "loading") {
        loadFixedExpenses().catch(() => {});
    } else {
        document.addEventListener("DOMContentLoaded", () => {
            loadFixedExpenses().catch(() => {});
        }, { once: true });
    }
})();
