# Sistema de Ventas Cancún v1.0

## 1. Descripción del proyecto

Sistema de Ventas Cancún es una aplicación de punto de venta desarrollada para licorerías. Permite administrar las ventas, el inventario y las finanzas del negocio, facilitando el control de sus operaciones.

El sistema incorpora un asistente virtual basado en inteligencia artificial llamado **Canci**, diseñado para apoyar al usuario en sus consultas.

**Modalidad de ejecución:** aplicación ejecutada localmente en Windows.

## 2. Funcionalidades principales

- Inicio de sesión y acceso de usuarios.
- Administración de productos e inventario.
- Registro de ventas en efectivo y tarjeta.
- Cierre de caja.
- Control de mermas y productos faltantes.
- Descuentos y promociones.
- Gestión de impuestos.
- Consulta de estadísticas y reportes.
- Administración de gastos fijos y datos financieros.
- Asistente virtual Canci mediante inteligencia artificial.

## 3. Tecnologías utilizadas

- Python
- HTML
- CSS
- JavaScript
- Java
- SQLite
- Flask
- PyWebView
- Node.js y npm
- Three.js y VRM
- API de Mercado Pago
- API de Gemini

## 4. Requisitos previos

Para instalar y ejecutar el proyecto se necesita:

- Windows.
- Python instalado y disponible desde PowerShell.
- Node.js y npm instalados.
- Git, si se desea clonar el repositorio.
- Conexión a Internet para las funciones que utilizan servicios externos.
- Credenciales de los servicios externos que estén habilitados.

Las dependencias se encuentran documentadas en:

- `SistemaVentas/requirements.txt`
- `SistemaVentas/package.json`

## 5. Descargar el proyecto

**Repositorio de GitHub:**

https://github.com/shinn200/SistemaVentasCancun

**Versión publicada v1.0:**

https://github.com/shinn200/SistemaVentasCancun/releases/tag/v1.0

Para clonar el repositorio, abre PowerShell y ejecuta:

```powershell
git clone https://github.com/shinn200/SistemaVentasCancun.git
```

Entra a la carpeta del proyecto:

```powershell
cd SistemaVentasCancun
```

## 6. Instalación de dependencias

### 6.1 Configurar Python

Desde la carpeta principal del repositorio, crea un entorno virtual:

```powershell
python -m venv .venv
```

Activa el entorno virtual:

```powershell
.\.venv\Scripts\Activate.ps1
```

Entra a la carpeta de la aplicación:

```powershell
cd SistemaVentas
```

Instala las dependencias de Python:

```powershell
python -m pip install -r requirements.txt
```

### 6.2 Configurar Node.js

Comprueba que Node.js y npm estén instalados:

```powershell
node -v
npm -v
```

Instala las dependencias de JavaScript:

```powershell
npm install
```

### 6.3 Generar el recurso del avatar de Canci

El proyecto incluye un script para generar el recurso del avatar:

```powershell
npm run build:avatar
```

## 7. Configuración de servicios externos

El sistema utiliza servicios externos como Gemini y Mercado Pago.

Para utilizar las funciones que dependen de estos servicios:

1. Verifica que las credenciales necesarias estén configuradas.
2. Consulta los archivos de configuración del proyecto.
3. Solicita al administrador las credenciales correspondientes.
4. Mantén las claves API y contraseñas fuera del repositorio público.

**Importante:** no publiques archivos `.env` que contengan información privada ni credenciales reales.

## 8. Ejecución del sistema

Asegúrate de encontrarte dentro de la carpeta `SistemaVentas` y de tener activado el entorno virtual de Python.

Ejecuta la aplicación:

```powershell
python app.py
```

La aplicación debe iniciar localmente en el equipo.

## 9. Base de datos

El sistema utiliza SQLite para almacenar la información de la aplicación.

La base de datos se administra localmente. Se recomienda realizar copias de seguridad antes de efectuar modificaciones o pruebas importantes.

## 10. Estructura general del repositorio

```text
SistemaVentasCancun/
│
├── SistemaVentas/
│   ├── database/
│   ├── static/
│   ├── templates/
│   ├── app.py
│   ├── requirements.txt
│   ├── package.json
│   └── package-lock.json
│
├── documentacion/
│   ├── Producto_Final.pdf
│   └── README.md
│
├── .gitignore
├── README.md
├── requirements.txt
└── logo.ico
```

Esta estructura representa los archivos y carpetas principales del repositorio.

## 11. Documentación adicional

El documento de entrega del producto se encuentra en:

`documentacion/Producto_Final.pdf`

## 12. Estado de la versión

**Proyecto:** Sistema de Ventas Cancún

**Versión:** v1.0

**Estado:** versión final del producto. Se contemplan mejoras visuales para la interfaz.

**Modalidad:** ejecución local.

**Repositorio:**

https://github.com/shinn200/SistemaVentasCancun

**Release:**

https://github.com/shinn200/SistemaVentasCancun/releases/tag/v1.0

## 13. Seguridad

- No compartir contraseñas de usuarios.
- No publicar claves API ni credenciales privadas.
- No subir bases de datos que contengan información real o sensible.
- Mantener protegidos los archivos de configuración.
- Utilizar credenciales de prueba para las demostraciones del sistema.

---

**Sistema de Ventas Cancún v1.0**

Proyecto de desarrollo de software.
