
import os
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")
STORE_ID = "82994587"
POS_ID = "140605433"

respuesta = requests.get(
    "https://api.mercadopago.com/terminals/v1/list",
    headers={"Authorization": f"Bearer {TOKEN}"},
    params={
        "limit": 50,
        "offset": 0,
        "store_id": STORE_ID,
        "pos_id": POS_ID
    },
    timeout=30
)

print("HTTP:", respuesta.status_code)
print(respuesta.text)
