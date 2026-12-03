
import os
import uuid
import requests
from dotenv import load_dotenv

load_dotenv()

ACCESS_TOKEN = os.getenv("MP_ACCESS_TOKEN")

if not ACCESS_TOKEN:
    print("No se encontró MP_ACCESS_TOKEN")
    raise SystemExit

url = "https://api.mercadopago.com/v1/orders"

headers = {
    "Authorization": f"Bearer {ACCESS_TOKEN}",
    "Content-Type": "application/json",
    "X-Idempotency-Key": str(uuid.uuid4())
}

payload = {
    "type": "point",
    "external_reference": f"prueba-{uuid.uuid4().hex[:12]}",
    "description": "Prueba SistemaVentas Cancun",
    "transactions": {
        "payments": [
            {
                "amount": "10.00"
            }
        ]
    },
    "config": {
        "point": {
            "terminal_id": "NEWLAND_N950__SBX0000001"
        }
    }
}

try:
    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=30
    )

    print("HTTP:", response.status_code)
    print(response.json())

except requests.RequestException as error:
    print("Error de conexión:", error)
