"""Script de validación: una pregunta corta en modo normal y en modo streaming.

Uso:
    python main.py                      # usa LLM_PROVIDER del .env
    python main.py --provider anthropic # sobrescribe el proveedor
"""

import argparse
import asyncio
import logging
import sys
import time

from dotenv import load_dotenv

from manager import AsyncLLMManager, ConfigurationError
from schemas import ChatMessage, StreamError

QUESTION = "¿Qué es la entropía?"


async def main(provider: str | None) -> int:
    load_dotenv()

    try:
        client = AsyncLLMManager(provider).get_client()
    except ConfigurationError as exc:
        print(f"Error de configuración: {exc}", file=sys.stderr)
        return 1

    messages = [
        ChatMessage(role="system", content="Respondé en español, en un párrafo breve y claro."),
        ChatMessage(role="user", content=QUESTION),
    ]

    async with client:
        print(f"Proveedor: {client.provider} | Modelo: {client.config.model}")
        print(f"Pregunta: {QUESTION}\n")

        print("=== Modo normal (generate) ===")
        start = time.perf_counter()
        response = await client.generate(messages)
        elapsed = time.perf_counter() - start
        if response.ok:
            print(response.content)
            if response.usage:
                print(
                    f"\n[{elapsed:.1f}s | tokens entrada={response.usage.input_tokens}"
                    f" salida={response.usage.output_tokens} | fin={response.finish_reason}]"
                )
        else:
            print(response.error.as_text())

        print("\n=== Modo streaming (stream) ===")
        start = time.perf_counter()
        stream_ok = True
        async for text in client.stream(messages):
            # StreamError distingue un error controlado del texto del modelo.
            stream_ok = stream_ok and not isinstance(text, StreamError)
            print(text, end="", flush=True)
        print(f"\n[{time.perf_counter() - start:.1f}s]")

    # Código 0 solo si ambos modos terminaron bien (útil para scripts y CI).
    return 0 if response.ok and stream_ok else 2


if __name__ == "__main__":
    # Evita problemas con tildes y "¿" en consolas de Windows.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")

    parser = argparse.ArgumentParser(description="Prueba del Unified Async LLM Client.")
    parser.add_argument("--provider", choices=sorted(AsyncLLMManager.PROVIDERS), default=None)
    args = parser.parse_args()

    raise SystemExit(asyncio.run(main(args.provider)))
