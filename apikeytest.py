"""Minimal smoke test for Gemini connectivity using the official google-genai SDK."""
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.lower() == "your_api_key_here":
        print("Gemini API key is not configured in .env; skipping live request.")
        return 0

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000))
    response = client.models.generate_content(
        model=model,
        contents="Respond with OK.",
    )
    print(f"Model ({model}) responded: {(response.text or '').strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
