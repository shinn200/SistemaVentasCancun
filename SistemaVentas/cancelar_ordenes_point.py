import os
import uuid
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")

ordenes = [
    "ORDTST01M6ZBRNG7GNZZRM6GWW09X3DX",
    "ORDTST01M6ZARNPZMMVNW4RBB8G7DCYG",
]

for orden_id in ordenes:
    print(f"\nCancelando orden: {orden_id}")

    respuesta = requests.post(
        f"https://api.mercadopago.com/v1/orders/{orden_id}/cancel",
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "X-Idempotency-Key": str(uuid.uuid4())
        },
        timeout=30
    )

    print("HTTP:", respuesta.status_code)
    print(respuesta.text)