"""Verifica tiempos del transporte HTTP real contra un servidor local de pruebas."""

import asyncio
import time
from contextlib import asynccontextmanager

import httpx2
import pytest

from schemas import ErrorType
from test_audit_offline import CONFIG, MESSAGES, PROVIDERS, event, openai_chunk, stream_prefix, OpenAIClient


@asynccontextmanager
async def local_server(handler):
    handlers = set()

    async def serve(reader, writer):
        task = asyncio.current_task()
        handlers.add(task)
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            length = next((int(line.split(b":", 1)[1]) for line in headers.split(b"\r\n")
                           if line.lower().startswith(b"content-length:")), 0)
            if length:
                await reader.readexactly(length)
            await handler(writer)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            handlers.discard(task)

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    finally:
        server.close()
        await server.wait_closed()
        pending = list(handlers)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


def local_client(cls, address, timeout):
    return cls(CONFIG, api_key="audit-fake-key", max_retries=0,
               timeout=timeout, base_url=address, http_client=httpx2.AsyncClient(trust_env=False))


@pytest.mark.parametrize("cls", PROVIDERS)
def test_real_transport_read_timeout(cls):
    async def run():
        received = asyncio.Event()

        async def handler(writer):
            received.set()
            await asyncio.sleep(2)

        async with local_server(handler) as address:
            async with local_client(cls, address, timeout=0.2) as client:
                start = time.perf_counter()
                response = await asyncio.wait_for(client.generate(MESSAGES), 3)
                elapsed = time.perf_counter() - start
        print(f"{cls.provider} timeout real: {elapsed:.3f}s")
        assert received.is_set() and response.error.type == ErrorType.TIMEOUT and 0.15 <= elapsed < 2

    asyncio.run(run())


@pytest.mark.parametrize("cls", PROVIDERS)
def test_stream_read_timeout_is_not_total_deadline(cls):
    async def run():
        timeout = 0.25

        async def handler(writer):
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
            writer.write(stream_prefix(cls))
            await writer.drain()
            for _ in range(7):
                await asyncio.sleep(0.07)
                if cls is OpenAIClient:
                    writer.write(openai_chunk({"content": "x"}))
                else:
                    writer.write(event({"type": "content_block_delta", "index": 0,
                                        "delta": {"type": "text_delta", "text": "x"}}, "content_block_delta"))
                await writer.drain()
            if cls is OpenAIClient:
                writer.write(openai_chunk({}, "stop") + b"data: [DONE]\n\n")
            else:
                writer.write(event({"type": "content_block_stop", "index": 0}, "content_block_stop"))
                writer.write(event({"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                    "usage": {"output_tokens": 8}}, "message_delta"))
                writer.write(event({"type": "message_stop"}, "message_stop"))
            await writer.drain()

        async with local_server(handler) as address:
            async with local_client(cls, address, timeout=timeout) as client:
                start = time.perf_counter()
                async with asyncio.timeout(3):
                    text = "".join([chunk async for chunk in client.stream(MESSAGES)])
                elapsed = time.perf_counter() - start
        print(f"{cls.provider} stream: {elapsed:.3f}s, read timeout: {timeout}s")
        assert text == "holaxxxxxxx" and elapsed > timeout

    asyncio.run(run())
