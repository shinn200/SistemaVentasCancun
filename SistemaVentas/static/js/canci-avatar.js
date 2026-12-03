import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import {
    VRMLoaderPlugin,
    VRMUtils,
    VRMHumanBoneName
} from "@pixiv/three-vrm";

import {
    VRMAnimationLoaderPlugin,
    VRMLookAtQuaternionProxy,
    createVRMAnimationClip
} from "@pixiv/three-vrm-animation";

function diagnosticoCanci(mensaje) {
    const enviar = () => {
        if (window.pywebview?.api?.registrar_diagnostico) {
            window.pywebview.api.registrar_diagnostico(mensaje);
        } else {
            console.warn("[DIAGNOSTICO CANCI] API de Python no disponible");
        }
    };

    if (window.pywebview?.api) {
        enviar();
    } else {
        window.addEventListener("pywebviewready", enviar, { once: true });
    }
}

let renderer;
let scene;
let camera;
let vrm;
let animationFrame;
let mixer = null;
let canciIniciada = false;
let canciIniciando = false;
let bucleAnimacionIniciado = false;
let resizeObserver = null;
// Acciones VRMA de Canci.
const accionesCanci = {};
let accionActual = null;
let animacionPendiente = null;
let headBone;
let clock;
let brazoIzquierdo;
let brazoDerecho;
let antebrazoDerecho;
let manoDerecha;

// Rotaciones originales.
let rotacionBaseAntebrazoDerecho;
let rotacionBaseManoDerecha;

let rotacionBaseIzquierda;
let rotacionBaseDerecha;
// Controlador de animaciones de Canci.
let animacionCanci = "reposo";
let tiempoAnimacion = 0;

const velocidadMovimiento = 3;
const quaternionIzquierdo = new THREE.Quaternion();
const quaternionDerecho = new THREE.Quaternion();
let pechoBone;
let rotacionBasePecho;
let blinkTimer = 0;
let blinking = false;
let blinkProgress = 0;

const container = document.getElementById("canci-avatar");
const canvas = document.getElementById("canci-avatar-canvas");
const loading = document.getElementById("canci-avatar-loading");
const panel = document.getElementById("assistant-panel");

// Canci es parte permanente de la interfaz principal, no del ciclo de vida del chat.
// El contenedor está fuera de assistant-panel, así que iniciamos el visor al cargar la página.
if (container && canvas) {
    const iniciarAvatarIndependiente = () => {
        requestAnimationFrame(() => {
            if (!canciIniciada && !canciIniciando) {
                iniciarCanci();
            }
        });
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciarAvatarIndependiente, { once: true });
    } else {
        iniciarAvatarIndependiente();
    }
}


function iniciarCanci() {
    if (canciIniciada || canciIniciando) return;

    canciIniciando = true;

    try {
        if (!clock) {
            clock = new THREE.Clock();
        }

        // Crear el escenario y el renderizador solamente una vez.
        if (!renderer) {
            scene = new THREE.Scene();
            scene.background = null;

            camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
            camera.position.set(0, 1.35, 2.8);

            renderer = new THREE.WebGLRenderer({
                canvas,
                alpha: true,
                antialias: true
            });

            renderer.setPixelRatio(
                Math.min(window.devicePixelRatio || 1, 2)
            );

            renderer.outputColorSpace = THREE.SRGBColorSpace;
            renderer.setClearColor(0x000000, 0);

            scene.add(
                new THREE.HemisphereLight(0xffffff, 0x8794b0, 2)
            );

            const luzPrincipal = new THREE.DirectionalLight(0xffffff, 2);
            luzPrincipal.position.set(1, 2, 3);
            scene.add(luzPrincipal);

            const luzRelleno = new THREE.DirectionalLight(0xffffff, 0.8);
            luzRelleno.position.set(-2, 1, -2);
            scene.add(luzRelleno);
        }

        // Observar el tamaño del visor una sola vez.
        if (!resizeObserver) {
            resizeObserver = new ResizeObserver(ajustarTamano);
            resizeObserver.observe(container);
        }

        const loader = new GLTFLoader();

        loader.register(parser => new VRMLoaderPlugin(parser));
        loader.register(parser => new VRMAnimationLoaderPlugin(parser));

        loader.load(
            "/static/models/Canci.vrm",

            (gltf) => {
                try {
                    const modelo = gltf.userData.vrm;

                    if (!modelo) {
                        throw new Error("No se pudo interpretar el modelo VRM.");
                    }

                    vrm = modelo;

                    VRMUtils.removeUnnecessaryVertices(gltf.scene);
                    scene.add(vrm.scene);

                    // Centrar el avatar.
                    const bounds = new THREE.Box3().setFromObject(vrm.scene);
                    const center = bounds.getCenter(new THREE.Vector3());

                    vrm.scene.position.x -= center.x;
                    vrm.scene.position.z -= center.z;

                    // Ajustar la distancia según la altura real del modelo para mostrarlo completo.
                    const modelSize = bounds.getSize(new THREE.Vector3());
                    const modelHeight = Math.max(modelSize.y, 1.0);
                    const halfFov = THREE.MathUtils.degToRad(camera.fov / 2);
                    const distanciaCamara = (modelHeight / (2 * Math.tan(halfFov))) * 1.05;
                    camera.position.set(0, center.y, Math.max(distanciaCamara, 3.2));
                    camera.lookAt(0, center.y, 0);

                    // Obtener huesos.
                    headBone = vrm.humanoid.getNormalizedBoneNode(
                        VRMHumanBoneName.Head
                    );

                    brazoIzquierdo = vrm.humanoid.getRawBoneNode(
                        VRMHumanBoneName.LeftUpperArm
                    );

                    brazoDerecho = vrm.humanoid.getRawBoneNode(
                        VRMHumanBoneName.RightUpperArm
                    );

                    antebrazoDerecho = vrm.humanoid.getRawBoneNode(
                        VRMHumanBoneName.RightLowerArm
                    );

                    manoDerecha = vrm.humanoid.getRawBoneNode(
                        VRMHumanBoneName.RightHand
                    );

                    // Guardar rotaciones originales.
                    if (brazoIzquierdo) {
                        rotacionBaseIzquierda = brazoIzquierdo.quaternion.clone();
                    }

                    if (brazoDerecho) {
                        rotacionBaseDerecha = brazoDerecho.quaternion.clone();
                    }

                    if (antebrazoDerecho) {
                        rotacionBaseAntebrazoDerecho =
                            antebrazoDerecho.quaternion.clone();
                    }

                    if (manoDerecha) {
                        rotacionBaseManoDerecha =
                            manoDerecha.quaternion.clone();
                    }

                    diagnosticoCanci(
                        "Brazo derecho encontrado: " + !!brazoDerecho
                    );

                    diagnosticoCanci(
                        "Antebrazo derecho encontrado: " + !!antebrazoDerecho
                    );

                    diagnosticoCanci(
                        "Mano derecha encontrada: " + !!manoDerecha
                    );

                    // Obtener el pecho.
                    pechoBone = vrm.humanoid.getRawBoneNode(
                        VRMHumanBoneName.Chest
                    );

                    if (pechoBone) {
                        rotacionBasePecho = pechoBone.quaternion.clone();
                    }

                    ajustarTamano();

                    // Marcar como iniciada solamente después de preparar el modelo.
                    canciIniciada = true;
                    canciIniciando = false;

                    if (loading) {
                        loading.hidden = true;
                    }

                    // Evitar iniciar varios bucles de animación.
                    if (!bucleAnimacionIniciado) {
                        bucleAnimacionIniciado = true;
                        animar();
                    }

                    cargarAnimacionesCanci(loader);

                } catch (error) {
                    console.error("Error iniciando el visor de Canci:", error);

                    diagnosticoCanci(
                        "ERROR DE INICIALIZACIÓN: " +
                        (error.message || String(error))
                    );

                    canciIniciada = false;
                    canciIniciando = false;

                    mostrarError(
                        "Error al iniciar Canci: " +
                        (error.message || String(error))
                    );
                }
            },

            undefined,

            (error) => {
                console.error("Error al cargar Canci:", error);

                canciIniciada = false;
                canciIniciando = false;

                mostrarError(
                    "No se pudo cargar Canci.vrm. Cierra y vuelve a abrir el asistente."
                );
            }
        );

    } catch (error) {
        console.error("Error iniciando el visor de Canci:", error);

        canciIniciada = false;
        canciIniciando = false;

        mostrarError(
            "No se pudo iniciar el visor 3D de Canci. Intenta abrirlo nuevamente."
        );
    }
}

async function cargarAnimacionesCanci(loader) {
    try {
        diagnosticoCanci("Cargando animaciones de Canci...");

        // Preparar el control de mirada.
        if (vrm.lookAt) {
            const lookAtProxy = new VRMLookAtQuaternionProxy(vrm.lookAt);
            lookAtProxy.name = "lookAtQuaternionProxy";
            vrm.scene.add(lookAtProxy);
        }

        mixer = new THREE.AnimationMixer(vrm.scene);

        // Archivos y nombres de las animaciones.
        const definiciones = {
            reposo: "canci-normal.vrma",
            saludar: "canci-prueba.vrma",
            atenta: "canci-atenta.vrma",
            escuchar: "canci-escuchar.vrma",
            explicar: "explicando.vrma",
            si: "canci-si.vrma",
            no: "canci-no.vrma"
        };

        // Animaciones que deben repetirse.
        const repetibles = [
            "reposo",
            "escuchar",
            "explicar",
        ];

        // Cargar todos los archivos VRMA.
        await Promise.all(
            Object.entries(definiciones).map(
                async ([nombre, archivo]) => {
                    try {
                        const gltf = await loader.loadAsync(
                            `/static/animations/${archivo}`
                        );

                        const vrmAnimation =
                            gltf.userData.vrmAnimations?.[0];

                        if (!vrmAnimation) {
                            throw new Error(
                                "No se encontró una animación VRMA."
                            );
                        }

                        const clip = createVRMAnimationClip(
                            vrmAnimation,
                            vrm
                        );

                        const action = mixer.clipAction(clip);

                        const repetir = repetibles.includes(nombre);

                        action.setLoop(
                            repetir ? THREE.LoopRepeat : THREE.LoopOnce,
                            repetir ? Infinity : 1
                        );

                        action.clampWhenFinished = nombre === "atenta";

                        accionesCanci[nombre] = action;

                        diagnosticoCanci(
                            `Animación cargada: ${nombre}`
                        );

                    } catch (error) {
                        console.error(
                            `Error cargando ${archivo}:`,
                            error
                        );

                        diagnosticoCanci(
                            `No se pudo cargar ${archivo}: ${error.message}`
                        );
                    }
                }
            )
        );

        if (!accionesCanci.reposo) {
            throw new Error(
                "No se pudo cargar la animación normal de Canci."
            );
        }

        // Detectar cuándo termina una animación de una sola ejecución.
        mixer.addEventListener("finished", (event) => {

            // Ignorar animaciones que ya fueron reemplazadas.
            if (event.action !== accionActual) return;

            const nombre = Object.entries(accionesCanci)
                .find(([clave, accion]) => accion === event.action)?.[0];

            if (nombre === "saludar") {

                // Liberar la última pose de la animación.
                event.action.stop();

                // Regresar a la posición normal.
                cambiarAnimacion("reposo");

            } else if (nombre === "si" || nombre === "no") {

                cambiarAnimacion("atenta");
            }
        });

        diagnosticoCanci(
            "Animaciones de Canci preparadas correctamente."
        );

        // Iniciar en reposo o ejecutar la última petición pendiente.
        const siguiente = animacionPendiente || "reposo";
        animacionPendiente = null;

        cambiarAnimacion(siguiente);

    } catch (error) {
        console.error("Error preparando animaciones:", error);

        diagnosticoCanci(
            "Error al preparar animaciones: " + error.message
        );
    }
}


function ajustarTamano() {
    if (!renderer || !container || !camera) return;

    const width = container.clientWidth;
    const height = container.clientHeight;

    if (!width || !height) return;

    renderer.setSize(width, height, false);

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
}

function animar() {
    animationFrame = requestAnimationFrame(animar);

    const delta = Math.min(clock.getDelta(), 0.05);
    const elapsed = clock.elapsedTime;

    if (vrm) {

        // Actualizar las animaciones VRMA.
        if (mixer) {
            mixer.update(delta);
        }

        vrm.update(delta);
        
        // Las animaciones VRMA controlan el cuerpo de Canci.
        // Evitamos que los movimientos manuales sobrescriban sus poses.

        // Parpadeo automático si el modelo tiene esa expresión.
        const expressionManager = vrm.expressionManager;

        if (expressionManager) {
            // La boca se controla desde los eventos de voz de canci.js.
            // Si no hay voz activa, se desvanece suavemente a neutral.
            if (window.canciMouthTarget === undefined) window.canciMouthTarget = null;
            if (window.canciMouthTarget === null) {
                ["aa", "ih", "ou", "ee", "oh"].forEach((nombre) => {
                    const actual = expressionManager.getValue(nombre) || 0;
                    expressionManager.setValue(nombre, Math.max(0, actual - delta * 8));
                });
            }

            blinkTimer += delta;

            if (!blinking && blinkTimer > 3 + Math.random() * 3) {
                blinking = true;
                blinkProgress = 0;
                blinkTimer = 0;
            }

            if (blinking) {
                blinkProgress += delta * 8;

                const value = blinkProgress < 1
                    ? Math.sin(blinkProgress * Math.PI)
                    : 0;

                expressionManager.setValue("blink", value);

                if (blinkProgress >= 1) {
                    expressionManager.setValue("blink", 0);
                    blinking = false;
                }
            }
        }
    }

    renderer.render(scene, camera);
}

function mostrarError(mensaje) {
    if (loading) {
        loading.hidden = false;
        loading.textContent = mensaje;
    }

    console.error(mensaje);
}


function cambiarAnimacion(nombre) {

    const permitidas = [
        "reposo",
        "saludar",
        "atenta",
        "escuchar",
        "explicar",
        "si",
        "no"
    ];

    if (!permitidas.includes(nombre)) {
        diagnosticoCanci(
            "Animación no reconocida: " + nombre
        );
        return;
    }

    const nuevaAccion = accionesCanci[nombre];

    // Si todavía se están cargando las animaciones,
    // guardar la última petición.
    if (!nuevaAccion) {
        animacionPendiente = nombre;
        diagnosticoCanci(
            "Esperando animación: " + nombre
        );
        return;
    }

    // Evitar mezclar dos animaciones.
    if (accionActual === nuevaAccion && animacionCanci === nombre) {
        return;
    }

    // Transición suave entre animaciones.
    if (accionActual && accionActual !== nuevaAccion) {
        accionActual.fadeOut(0.35);
    }
    nuevaAccion.reset();
    nuevaAccion.setEffectiveTimeScale(1);
    nuevaAccion.setEffectiveWeight(1);
    nuevaAccion.fadeIn(0.35);
    nuevaAccion.play();
    accionActual = nuevaAccion;
    animacionCanci = nombre;
    tiempoAnimacion = 0;

    diagnosticoCanci(
        "Reproduciendo animación: " + nombre
    );
}

// Control facial de labios mediante expresiones VRM existentes en Canci.vrm.
window.canciBoca = function (vocal) {
    if (!vrm?.expressionManager) return;
    const nombres = ["aa", "ih", "ou", "ee", "oh"];
    const objetivo = { a: "aa", e: "ee", i: "ih", o: "oh", u: "ou" }[
        String(vocal || "").toLowerCase()
    ] || "aa";
    window.canciMouthTarget = objetivo;
    nombres.forEach((nombre) => {
        vrm.expressionManager.setValue(nombre, nombre === objetivo ? 0.72 : 0);
    });
};
window.canciBocaCerrar = function () {
    window.canciMouthTarget = null;
};

// Permitir controlar a Canci desde otras partes del sistema.
window.canciAnimacion = cambiarAnimacion;



function actualizarBrazos(delta, elapsed) {
    if (!brazoIzquierdo || !brazoDerecho) return;

    tiempoAnimacion += delta;

    let izquierdaZ = -1.05;
    let derechaZ = 1.05;

    let izquierdaX = 0;
    let derechaX = 0;

    let flexionAntebrazo = 0;
    let movimientoMano = 0;

    const limitar = (valor) => Math.max(0, Math.min(1, valor));

    const suavizar = (valor) => {
        valor = limitar(valor);
        return valor * valor * (3 - 2 * valor);
    };

    switch (animacionCanci) {

        case "reposo":
            break;

        case "hablar":
            izquierdaZ += Math.sin(elapsed * 2.5) * 0.08;
            derechaZ += Math.sin(elapsed * 2.5 + 1) * 0.08;
            izquierdaX = Math.sin(elapsed * 2) * 0.06;
            derechaX = Math.sin(elapsed * 2 + 1) * 0.06;
            break;

        case "saludar": {
            const t = tiempoAnimacion;

            // 1. Levantar el brazo.
            const levantar = suavizar(t / 0.7);

            // 2. Doblar el antebrazo.
            const doblar = suavizar((t - 0.5) / 0.6);

            // 3. Mover la mano para saludar.
            const saludar = limitar((t - 1.1) / 0.2);

            // 4. Bajar el brazo.
            const regresar = suavizar((t - 2.5) / 0.7);

            derechaZ = THREE.MathUtils.lerp(
                1.05,
                0.15,
                levantar
            );

            flexionAntebrazo = -1.3 * doblar;

            movimientoMano = Math.sin(t * 9) * 0.3 * saludar;

            // Recuperar la postura original.
            derechaZ = THREE.MathUtils.lerp(
                derechaZ,
                1.05,
                regresar
            );

            flexionAntebrazo *= (1 - regresar);
            movimientoMano *= (1 - regresar);

            // Terminar automáticamente el saludo.
            if (t >= 3.2) {
                animacionCanci = "reposo";
                tiempoAnimacion = 0;
                diagnosticoCanci("Saludo terminado. Canci vuelve al reposo.");
            }

            break;
        }

        case "escuchar":
            izquierdaZ = -1.05;
            derechaZ = 1.05;
            break;

        case "pensar":
            izquierdaZ = -1.05;
            derechaZ = 0.85;
            break;
    }

    // Rotación del brazo izquierdo.
    quaternionIzquierdo.setFromAxisAngle(
        new THREE.Vector3(0, 0, 1),
        izquierdaZ
    );

    const objetivoIzquierdo = rotacionBaseIzquierda.clone()
        .multiply(quaternionIzquierdo);

    brazoIzquierdo.quaternion.copy(objetivoIzquierdo);

    // Rotación del brazo derecho.
    quaternionDerecho.setFromAxisAngle(
        new THREE.Vector3(0, 0, 1),
        derechaZ
    );

    const objetivoDerecho = rotacionBaseDerecha.clone()
        .multiply(quaternionDerecho);

    brazoDerecho.quaternion.copy(objetivoDerecho);

    // Movimiento del antebrazo derecho.
    if (antebrazoDerecho && rotacionBaseAntebrazoDerecho) {
        const giroAntebrazo = new THREE.Quaternion()
            .setFromAxisAngle(
                new THREE.Vector3(0, 0, 1),
                flexionAntebrazo
            );

        antebrazoDerecho.quaternion
            .copy(rotacionBaseAntebrazoDerecho)
            .multiply(giroAntebrazo);
    }

    // Movimiento de la muñeca y la mano derecha.
    if (manoDerecha && rotacionBaseManoDerecha) {
        const giroMano = new THREE.Quaternion()
            .setFromAxisAngle(
                new THREE.Vector3(0, 0, 1),
                movimientoMano
            );

        manoDerecha.quaternion
            .copy(rotacionBaseManoDerecha)
            .multiply(giroMano);
    }
    
}
