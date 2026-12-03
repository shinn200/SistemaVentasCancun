
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    print("ERROR: No se encontró GEMINI_API_KEY")
    raise SystemExit(1)

cliente = genai.Client(api_key=api_key)

print("\n--- MODELOS DISPONIBLES ---")

try:
    for modelo in cliente.models.list():
        nombre = modelo.name or ""

        if "transcribe" in nombre.lower() or "flash" in nombre.lower():
            print(nombre)

except Exception as error:
    print("ERROR AL CONSULTAR MODELOS:")
    print(type(error).__name__, str(error))
