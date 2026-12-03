import os
import requests
from dotenv import load_dotenv

load_dotenv()

orden_id = "ORDTST01M6ZARNPZMMVNW4BB8G7DCYG"
token = os.getenv("MP_ACCESS_TOKEN")

respuesta = requests.get(
    f"https://api.mercadopago.com/v1/orders/{orden_id}",
    headers={
        "Authorization": f"Bearer {token}"
    },
    timeout=30
)

print("HTTP:", respuesta.status_code)
print(respuesta.text)
