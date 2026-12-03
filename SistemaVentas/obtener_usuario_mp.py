import os
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")

if not TOKEN:
    print("No se encontró MP_ACCESS_TOKEN")
    raise SystemExit

respuesta = requests.get(
    "https://api.mercadopago.com/users/me",
    headers={
        "Authorization": f"Bearer {TOKEN}"
    },
    timeout=30
)

print("HTTP:", respuesta.status_code)

if respuesta.ok:
    datos = respuesta.json()

    print("USER ID:", datos.get("id"))
    print("NOMBRE:", datos.get("first_name"))
    print("PAÍS:", datos.get("site_id"))
else:
    print(respuesta.text)