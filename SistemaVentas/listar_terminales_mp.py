import os
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("MP_ACCESS_TOKEN")

headers = {
    "Authorization": f"Bearer {TOKEN}"
}

for endpoint in [
    "https://api.mercadopago.com/terminals/v1/list?limit=50&offset=0",
    "https://api.mercadopago.com/pos"
]:
    r = requests.get(endpoint, headers=headers, timeout=30)

    print("\nURL:", endpoint)
    print("HTTP:", r.status_code)
    print(r.text)