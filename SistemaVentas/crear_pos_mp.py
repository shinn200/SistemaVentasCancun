
import os
import uuid
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")
STORE_ID = "82994587"

if not TOKEN:
    print("No se encontró MP_ACCESS_TOKEN en .env")
    raise SystemExit

print("=== CREAR CAJA MERCADO PAGO ===")
print("Cuenta REAL. Esto creará una caja, no realizará cobros.")

nombre = input("Nombre de caja [SistemaVentas POS]: ").strip()
nombre = nombre or "SistemaVentas POS"

print("\nSucursal:", STORE_ID)
print("Caja:", nombre)
print("Identificador externo: SistemaVentasPOS001")

confirmacion = input(
    "\nEscribe CREAR para confirmar: "
).strip()

if confirmacion != "CREAR":
    print("Cancelado.")
    raise SystemExit

payload = {
    "name": nombre,
    "store_id": STORE_ID,
    "external_id": "SistemaVentasPOS001",
    "config": {
        "qr": {
            "operating_mode": "pdv"
        }
    }
}

respuesta = requests.post(
    "https://api.mercadopago.com/v2/pos",
    headers={
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": str(uuid.uuid4())
    },
    json=payload,
    timeout=30
)

print("\nHTTP:", respuesta.status_code)
print(respuesta.text)

if respuesta.status_code == 201:
    datos = respuesta.json()
    print("\nCAJA CREADA CORRECTAMENTE")
    print("POS_ID:", datos.get("id"))
    print("STORE_ID:", datos.get("store_id"))
    print("EXTERNAL_ID:", datos.get("external_id"))
    print("Guarda el POS_ID.")
