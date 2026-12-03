
import os
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")
TERMINAL_ID = "NEWLAND_N950__N950NCD600118610"

if not TOKEN:
    raise SystemExit("No se encontró MP_ACCESS_TOKEN en .env")

print("Terminal:", TERMINAL_ID)
print("Modo actual: STANDALONE")
print("Modo solicitado: PDV")
print("Esto modifica la configuración de la Point real.")

confirmacion = input(
    "Escribe ACTIVAR_PDV para continuar: "
).strip()

if confirmacion != "ACTIVAR_PDV":
    print("Cancelado.")
    raise SystemExit

respuesta = requests.patch(
    "https://api.mercadopago.com/terminals/v1/setup",
    headers={
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json"
    },
    json={
        "terminals": [
            {
                "id": TERMINAL_ID,
                "operating_mode": "PDV"
            }
        ]
    },
    timeout=30
)

print("HTTP:", respuesta.status_code)
print(respuesta.text)
