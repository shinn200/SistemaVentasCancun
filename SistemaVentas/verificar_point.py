import os
import requests
from dotenv import load_dotenv

# Cargar variables del archivo .env
load_dotenv()

ACCESS_TOKEN = os.getenv("MP_ACCESS_TOKEN")

if not ACCESS_TOKEN:
    print("Falta configurar MP_ACCESS_TOKEN en el archivo .env")
    exit()

url = "https://api.mercadopago.com/terminals/v1/list"

headers = {
    "Authorization": f"Bearer {ACCESS_TOKEN}",
    "Content-Type": "application/json"
}

try:
    response = requests.get(
        url,
        headers=headers,
        params={"limit": 50, "offset": 0},
        timeout=30
    )

    print("Código HTTP:", response.status_code)

    if response.ok:
        data = response.json()
        terminals = data.get("data", {}).get("terminals", [])

        if not terminals:
            print("No se encontraron terminales.")

        for terminal in terminals:
            print("-----------------------------")
            print("Terminal:", terminal.get("id"))
            print("Sucursal:", terminal.get("store_id"))
            print("Caja:", terminal.get("pos_id"))
            print("Modo:", terminal.get("operating_mode"))

    else:
        print("Error al consultar terminales:")
        print(response.text)

except requests.exceptions.RequestException as error:
    print("Error de conexión:", error)