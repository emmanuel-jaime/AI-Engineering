# Unified Async LLM Client

Pre-entrega 1 de AI Engineering: un cliente asíncrono que habla con **OpenAI** o **Anthropic** a través de una misma interfaz, con respuesta completa, streaming de tokens, validación con Pydantic y manejo controlado de errores.

## Qué incluye

| Archivo | Qué contiene |
|---|---|
| `schemas.py` | Modelos de Pydantic: `ChatMessage` (role, content), `ModelConfig` (model, temperature de 0 a 2, max_tokens > 0), `ClientOptions` (reintentos y timeout) y la respuesta unificada `LLMResponse` / `LLMError` / `StreamError`. |
| `clients/base.py` | `BaseLLMClient`: clase abstracta con `async def generate()` y `stream()` (un generador asíncrono: las subclases lo implementan con `async def` + `yield`), y la traducción de excepciones del SDK a errores controlados. |
| `clients/openai_client.py` | `OpenAIClient`, sobre `AsyncOpenAI` (Chat Completions). |
| `clients/anthropic_client.py` | `AnthropicClient`, sobre `AsyncAnthropic` (Messages API). |
| `manager.py` | `AsyncLLMManager`: lee `LLM_PROVIDER` de las variables de entorno y devuelve el cliente que corresponde. No carga el `.env`: eso lo hace quien lo usa (`main.py` llama a `load_dotenv()`). |
| `main.py` | Script de validación: pregunta "¿Qué es la entropía?" en modo normal y en streaming. |
| `tests/` | Tests sin red (respuestas HTTP simuladas): no gastan tokens ni necesitan API keys. |
| `audit/` | Informes de auditoría (RUN-001, RUN-003 y RUN-004) y remediación (RUN-002), con sus pruebas y evidencias. Cada informe describe el código en su fecha: los defectos R-01 a R-03 de RUN-004 se corrigieron después (ver `tests/test_regressions_run004.py`). |

## Requisitos

- Python 3.12
- Una API key de OpenAI o de Anthropic

## Instalación

```bash
python3.12 -m venv .venv          # en Windows: py -3.12 -m venv .venv

# Activar el entorno
source .venv/bin/activate         # Linux / macOS
.venv\Scripts\activate            # Windows

pip install -r requirements.txt   # openai, anthropic, pydantic, python-dotenv, httpx2
```

Las versiones están fijadas (`==`) para que la instalación sea reproducible. Con [uv](https://docs.astral.sh/uv/): `uv venv --python 3.12 .venv` y `uv pip install -r requirements.txt`.

## Configuración

Copiá el ejemplo y completá tu API key:

```bash
cp .env.example .env              # en Windows: copy .env.example .env
```

| Variable | Obligatoria | Descripción |
|---|---|---|
| `LLM_PROVIDER` | Sí | `openai` o `anthropic`. |
| `OPENAI_API_KEY` | Si el proveedor es `openai` | API key de OpenAI. |
| `ANTHROPIC_API_KEY` | Si el proveedor es `anthropic` | API key de Anthropic. |
| `OPENAI_MODEL` | No | Por defecto `gpt-4o-mini`. |
| `ANTHROPIC_MODEL` | No | Por defecto `claude-opus-5-5`. Para gastar menos: `claude-haiku-5-5`. |
| `LLM_TEMPERATURE` | No | De 0 a 2 (por defecto 0.7). Solo aplica a OpenAI (ver notas). |
| `LLM_MAX_TOKENS` | No | Entero mayor que 0 (por defecto 4096). |
| `LLM_MAX_RETRIES` | No | Entero de 0 a 10: reintentos automáticos ante 429, 408, 409, 5xx, timeouts y errores de red (por defecto 2). |
| `LLM_TIMEOUT` | No | Segundos de espera de red por intento, mayor que 0 y hasta 600 (por defecto 60). No es un límite total: ver «Límite de tiempo total». |

Todos los valores se validan con Pydantic al crear el cliente: por ejemplo, `LLM_TEMPERATURE=5`, `LLM_MAX_RETRIES=-1` o `LLM_TIMEOUT=0` muestran un error de configuración claro en lugar de fallar en medio de la llamada. `.env` y sus variantes (`.env.local`, `.env.production`, etc.) están en `.gitignore`; `.env.example` sí se versiona. Antes de publicar, revisá igualmente con `git status` qué archivos vas a subir.

## Ejecución

```bash
python main.py                       # usa LLM_PROVIDER del .env
python main.py --provider anthropic  # cambia de proveedor sin editar el .env
```

Salida de ejemplo (ilustrativa; el texto y los tiempos varían):

```
Proveedor: openai | Modelo: gpt-4o-mini
Pregunta: ¿Qué es la entropía?

=== Modo normal (generate) ===
La entropía es una medida del desorden ...

[1.8s | tokens entrada=31 salida=95 | fin=stop]

=== Modo streaming (stream) ===
La entropía es una magnitud que ...
[1.6s]
```

## Uso desde código

```python
import asyncio
from dotenv import load_dotenv
from manager import AsyncLLMManager
from schemas import ChatMessage, ModelConfig, StreamError

async def demo():
    load_dotenv()
    async with AsyncLLMManager().get_client() as client:
        messages = [ChatMessage(role="user", content="Explicá qué es un LLM en una frase.")]

        response = await client.generate(messages)
        print(response.content if response.ok else response.error.as_text())

        async for token in client.stream(messages):
            if isinstance(token, StreamError):   # error controlado, no texto del modelo
                print(f"\nFalló el stream: {token.error.type}")
                break
            print(token, end="", flush=True)

        # Configuración puntual para una llamada:
        await client.generate(messages, ModelConfig(model="gpt-4o-mini", temperature=0, max_tokens=50))

asyncio.run(demo())
```

## Manejo de errores

Los errores de red y los errores HTTP que devuelve la API (límite de tasa, cuota, API key inválida, fallas del servidor, etc.) no cortan el programa. La excepción conocida son las respuestas malformadas: ver «Limitaciones conocidas».

- **Reintentos:** ante límite de tasa (429), 408, 409, errores 5xx, timeouts o fallas de conexión, el SDK oficial reintenta con backoff exponencial y jitter, respetando el encabezado `retry-after` (configurable con `LLM_MAX_RETRIES`). El cliente frena esos reintentos cuando no sirven: cuota o saldo agotado (`insufficient_quota`, límites de gasto, `billing_error`) y esperas pedidas por el proveedor de más de 60 s, en cualquier formato que acepten los SDK (`retry-after-ms`, `retry-after` en segundos o como fecha HTTP, incluidos valores infinitos). Si las cabeceras se contradicen, cuenta la espera más larga. En ese caso el error trae `retry_after` con los segundos pedidos, si son un valor finito.
- **Error controlado:** si después de los reintentos sigue fallando, `generate()` devuelve un `LLMResponse` con `ok == False` y un `LLMError` con el tipo (`rate_limit`, `quota`, `network`, `timeout`, `authentication`, `bad_request`, `conflict`, `server`, `refusal`, `incomplete`, `invalid_response`), el código HTTP, si conviene reintentar y cuántos reintentos se hicieron realmente. `stream()` termina con un fragmento `StreamError`: es un `str` (se puede imprimir), pero se distingue del texto del modelo con `isinstance(chunk, StreamError)` y trae el error estructurado en `chunk.error`. Por ejemplo:

  ```
  [ERROR openai/rate_limit HTTP 429] Límite de tasa alcanzado (tras 2 reintentos). Esperá unos segundos y volvé a intentar.
  ```

- **Respuestas incompletas o rechazadas:** un stream que se corta sin la señal de finalización del proveedor (`finish_reason` en OpenAI, `stop_reason` en Anthropic) termina con un error `incomplete`; una negativa del modelo o un bloqueo del filtro de contenido es un error `refusal`, también en `generate()`. Terminar el `async for` no basta para suponer que la respuesta está completa.
- **Sin datos del proveedor en errores ni logs:** el mensaje de error y el log (`llm_error provider=... type=... status=... retries=... request_id=...`) solo contienen textos propios del proyecto, nunca el mensaje que devolvió la API, que podría incluir información sensible. Para diagnosticar un caso puntual, usá el `request_id` con el soporte del proveedor. Si ese identificador tiene forma de credencial (un segmento separado por `-` o `_` como `sk-…`, `ghp_…`, `AKIA…` o la palabra `token`), se omite tanto del error como del log. Un ID opaco en el que esas letras aparecen dentro de otra palabra (`req_5ToKen7QA`) se conserva.

- **Configuración:** una variable faltante o inválida (`LLM_PROVIDER`, API key, temperatura, reintentos o timeout fuera de rango) lanza `ConfigurationError` al crear el cliente; `main.py` la muestra y termina sin traceback.
- **Código de salida de `main.py`:** `0` si los dos modos terminaron bien, `1` ante un error de configuración y `2` si falló `generate()` o `stream()`.
- **Mensajes inválidos:** un `role` desconocido o un `content` vacío lanzan `pydantic.ValidationError` antes de llamar a la API, porque es un error de programación y no de red.

Para probar el manejo de errores de red sin gastar tokens, apuntá el SDK a un puerto cerrado:

```bash
OPENAI_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=1 python main.py
```

### Límite de tiempo total y corte anticipado del stream

`LLM_TIMEOUT` limita cada espera de red, no la operación completa: un stream que sigue recibiendo datos, o los reintentos, pueden tardar más. Para un límite total, envolvé la llamada con `asyncio.timeout()`. Si cortás un stream antes de tiempo (`break`, timeout o cancelación), usá `contextlib.aclosing` para que la conexión HTTP se libere en el momento:

```python
from contextlib import aclosing

async with asyncio.timeout(30):                       # límite total de 30 s
    async with aclosing(client.stream(messages)) as stream:
        async for token in stream:
            print(token, end="")
```

### Limitaciones conocidas

- **Respuestas HTTP 200 malformadas (N-05, mejora opcional):** si un proxy o el proveedor responde 200 con un cuerpo que no respeta el formato de la API (HTML, JSON roto o campos obligatorios nulos), algunos casos todavía propagan una excepción de Python (`JSONDecodeError`, `AttributeError` o `TypeError`) en lugar de un error `invalid_response`. No afecta a los errores de red, límite de tasa, cuota o autenticación.
- **Corte por `max_tokens` en streaming:** `stream()` solo emite texto, así que no avisa si la respuesta se cortó por alcanzar `max_tokens`. En `generate()` se puede ver en `finish_reason` (`length` en OpenAI, `max_tokens` en Anthropic).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Los tests reemplazan la capa HTTP de los SDK por respuestas simuladas (`httpx2.MockTransport`). Así comprueban el parseo real de las respuestas, el streaming SSE y el mapeo de errores para los dos proveedores, sin llamar a ninguna API. `tests/test_regressions_run002.py` agrega una prueba por cada defecto corregido en RUN-002 (streams incompletos, negativas, cierre anticipado, validación, cuota, saneamiento de errores, código de salida); `test_regressions_run003.py` y `test_regressions_run004.py` hacen lo mismo con los defectos hallados en esas auditorías. Las pruebas de aceptación de la auditoría se ejecutan aparte:

```bash
pytest audit/RUN-001/test_audit_offline.py
cd audit/RUN-001 && pytest test_audit_loopback.py   # usa un servidor HTTP en 127.0.0.1
```

## Notas de diseño

- **Sin bloqueo del event loop en las llamadas a los modelos:** todo el I/O de red usa `AsyncOpenAI` y `AsyncAnthropic` con `await`. La lectura del `.env`, el `print` de la consola y el `logging` de `main.py` son síncronos; es aceptable en una demo de línea de comandos, pero en un servidor conviene cargar la configuración al iniciar y usar un handler de logging no bloqueante.
- **Mensajes de sistema:** OpenAI los recibe dentro de `messages`. Anthropic los recibe en el parámetro `system`, así que `AnthropicClient` los separa automáticamente y, si hay varios, los une en el orden en que aparecen.
- **Temperatura en Anthropic:** la versión actual de la Messages API ya no acepta `temperature` (responde 400), y el SDK lo quitó de sus parámetros. `ModelConfig` la sigue validando porque OpenAI sí la usa; `AnthropicClient` la ignora.
- **`max_completion_tokens`:** en OpenAI se envía `max_tokens` con este nombre, que reemplazó al antiguo `max_tokens` en Chat Completions.
- **Compatibilidad de parámetros por modelo:** `ModelConfig` valida rangos, pero no si un modelo concreto acepta cada parámetro (por ejemplo, algunos modelos de razonamiento de OpenAI solo admiten la temperatura por defecto). Si la API rechaza un parámetro, `generate()` devuelve un error `bad_request`.
- **Ciclo de vida:** cada `get_client()` crea un cliente con su propio pool de conexiones. Creá uno por aplicación, reutilizalo para todas las llamadas (es seguro con `asyncio.gather`) y cerralo con `async with`. El cliente no limita cuántas solicitudes simultáneas hacés: si lanzás muchas, usá un `asyncio.Semaphore`.
- **Agregar un proveedor:** crear una subclase de `BaseLLMClient` y registrarla en `AsyncLLMManager.PROVIDERS`. La clasificación de errores asume un SDK con la misma jerarquía de excepciones que `openai` y `anthropic`.
