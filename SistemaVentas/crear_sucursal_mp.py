
import os
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")
USER_ID = "2230707889"

if not TOKEN:
    print("No se encontró MP_ACCESS_TOKEN en .env")
    raise SystemExit

print("=== CREAR SUCURSAL MERCADO PAGO ===")
print("Esta operación creará una sucursal en tu cuenta REAL.")
print("Usa la dirección real que elegiste como referencia.")

nombre = input("Nombre de sucursal [SistemaVentas Ambulante]: ").strip()
nombre = nombre or "SistemaVentas Ambulante"

calle = input("Calle: ").strip()
numero = input("Número exterior: ").strip()
ciudad = input("Ciudad: ").strip()
estado = input("Estado: ").strip()
referencia = input("Referencia (opcional): ").strip()

try:
    latitud = float(input("Latitud decimal: ").strip())
    longitud = float(input("Longitud decimal: ").strip())
except ValueError:
    print("Latitud/longitud inválidas.")
    raise SystemExit

if not all([calle, numero, ciudad, estado]):
    print("Faltan datos obligatorios.")
    raise SystemExit

print("\nConfirma que la ubicación sea correcta.")
confirmacion = input("Escribe CREAR para continuar: ").strip()

if confirmacion != "CREAR":
    print("Cancelado. No se creó la sucursal.")
    raise SystemExit

payload = {
    "name": nombre,
    "external_id": "SISTEMAVENTAS_AMBULANTE",
    "location": {
        "street_name": calle,
        "street_number": numero,
        "city_name": ciudad,
        "state_name": estado,
        "latitude": latitud,
        "longitude": longitud,
        "reference": referencia or "Domicilio administrativo"
    }
}

respuesta = requests.post(
    f"https://api.mercadopago.com/users/{USER_ID}/stores",
    headers={
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json"
    },
    json=payload,
    timeout=30
)

print("\nHTTP:", respuesta.status_code)
print(respuesta.text)

if respuesta.status_code == 201:
    datos = respuesta.json()
    print("\nSUCURSAL CREADA")
    print("STORE_ID:", datos.get("id"))
    print("Guarda este ID. Lo necesitaremos para crear la caja.")
