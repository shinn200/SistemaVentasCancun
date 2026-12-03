import os
import requests
from dotenv import load_dotenv

load_dotenv()

ACCESS_TOKEN = os.getenv("MP_ACCESS_TOKEN")

if not ACCESS_TOKEN:
    print("ERROR: No se encontró MP_ACCESS_TOKEN en .env")
    raise SystemExit(1)

orden_id = input("Pega el ID de la orden de Mercado Pago: ").strip()

if not orden_id:
    print("No ingresaste un ID de orden.")
    raise SystemExit(1)

url = f"https://api.mercadopago.com/v1/orders/{orden_id}/events"

payload = {
    "status": "processed",
    "payment_method_type": "credit_card",
    "installments": 1,
    "payment_method_id": "visa",
    "status_detail": "accredited"
}

headers = {
    "Authorization": f"Bearer {ACCESS_TOKEN}",
    "Content-Type": "application/json",
    "X-Idempotency-Key": f"simulacion-{orden_id}"
}

respuesta = requests.post(
    url,
    headers=headers,
    json=payload,
    timeout=30
)

print("Código HTTP:", respuesta.status_code)

if respuesta.status_code == 204:
    print("Evento de aprobación enviado correctamente.")
else:
    print("Respuesta:", respuesta.text)
