import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash

# Ruta de la base de datos: SistemaVentas/database/data.db
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data.db"


def conectar():
    """Abre una conexión con la base de datos SQLite."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def inicializar_bd():
    """Crea las tablas necesarias para el inventario."""

    with conectar() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS productos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL UNIQUE,
                codigo_barra TEXT,
                marca TEXT NOT NULL,
                nombre TEXT NOT NULL,
                tipo TEXT NOT NULL,
                tamano TEXT NOT NULL,
                precio REAL NOT NULL DEFAULT 0,
                precio_six REAL NOT NULL DEFAULT 0,
                cantidad INTEGER NOT NULL DEFAULT 0,
                oferta TEXT,
                descuento REAL NOT NULL DEFAULT 0,
                precio_final REAL NOT NULL DEFAULT 0,
                foto TEXT,
                fecha_registro TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                empleado TEXT
            );

            CREATE TABLE IF NOT EXISTS inventario (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                producto_id INTEGER NOT NULL UNIQUE,
                cantidad INTEGER NOT NULL DEFAULT 0,
                fecha TEXT,
                empleado TEXT,
                FOREIGN KEY (producto_id)
                    REFERENCES productos(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS empleados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL UNIQUE,
                nombre TEXT NOT NULL,
                password TEXT NOT NULL,
                rol TEXT NOT NULL DEFAULT 'cajero'
            );

            CREATE TABLE IF NOT EXISTS configuracion_financiera (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inversion_inicial REAL NOT NULL DEFAULT 0,
                fecha_registro TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS ordenes_point (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                orden_mp_id TEXT NOT NULL UNIQUE,
                estado TEXT NOT NULL DEFAULT 'created',
                estado_detalle TEXT,
                total REAL NOT NULL DEFAULT 0,
                productos_json TEXT NOT NULL,
                empleado TEXT,
                caja_id INTEGER,
                venta_id INTEGER,
                fecha_creacion TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                fecha_actualizacion TEXT
            );
        """)

        # Usuario provisional para las pruebas.
        # Crear administrador provisional si todavía no existe.
        conn.execute("""
            INSERT OR IGNORE INTO empleados
                (usuario, nombre, password, rol)
            VALUES (?, ?, ?, ?)
        """, (
            "admin",
            "Administrador",
            generate_password_hash("1234"),
            "admin"
        ))

        # Convertir la contraseña provisional antigua a hash.
        admin = conn.execute("""
            SELECT password
            FROM empleados
            WHERE usuario = 'admin'
        """).fetchone()

        if admin and admin["password"] == "1234":
            conn.execute("""
                UPDATE empleados
                SET password = ?
                WHERE usuario = 'admin'
            """, (generate_password_hash("1234"),))


if __name__ == "__main__":
    inicializar_bd()
    print(f"Base de datos creada correctamente en: {DB_PATH}")

