# database/repo.py

from database.conexion import conectar



def insertar_producto(data):
    """Guarda un producto nuevo en SQLite y devuelve su ID."""

    conn = conectar()

    try:
        cursor = conn.cursor()

        codigo = data["codigo"].strip()

        cursor.execute(
            "SELECT id FROM productos WHERE codigo = ?",
            (codigo,)
        )

        if cursor.fetchone():
            raise ValueError("Ya existe un producto con ese código.")

        cursor.execute("""
            INSERT INTO productos (
                codigo,
                codigo_barra,
                marca,
                nombre,
                tipo,
                tamano,
                costo_compra,
                precio,
                precio_six,
                cantidad,
                oferta,
                descuento,
                precio_final,
                foto,
                fecha_registro,
                empleado
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            codigo,
            data.get("codigo_barra", "").strip(),
            data["marca"].strip(),
            data["nombre"].strip(),
            data["tipo"].strip(),
            data["tamano"].strip(),
            data.get("costo_compra", 0),
            data["precio"],
            data.get("precio_six", 0),
            data.get("cantidad", 0),
            data.get("oferta", "").strip(),
            data.get("descuento", 0),
            data["precio_final"],
            data.get("foto", ""),
            data.get("fecha_registro", ""),
            data.get("empleado", "")
        ))

        producto_id = cursor.lastrowid
        conn.commit()
        return producto_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()



def obtener_productos():
    """Devuelve todos los productos para el inventario general."""

    conn = conectar()

    try:
        conn.row_factory = __import__("sqlite3").Row
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                id,
                codigo,
                codigo_barra,
                marca,
                nombre,
                tipo,
                tamano,
                costo_compra,
                precio,
                precio_six,
                cantidad,
                oferta,
                descuento,
                precio_final,
                foto,
                fecha_registro,
                empleado
            FROM productos
            ORDER BY CAST(codigo AS INTEGER) ASC
        """)

        return [dict(fila) for fila in cursor.fetchall()]

    finally:
        conn.close()


def obtener_faltantes(limite=5):
    """Devuelve productos con existencias iguales o inferiores al límite."""

    conn = conectar()

    try:
        conn.row_factory = __import__("sqlite3").Row
        cursor = conn.cursor()

        cursor.execute("""
            SELECT codigo, nombre, marca, tamano, cantidad
            FROM productos
            WHERE cantidad <= ?
            ORDER BY cantidad ASC, nombre COLLATE NOCASE
        """, (limite,))

        return [dict(fila) for fila in cursor.fetchall()]

    finally:
        conn.close()
