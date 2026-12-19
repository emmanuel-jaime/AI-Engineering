# RUN-002 — Unified Async LLM Client

## Remediación controlada y cumplimiento académico

| Datos | Resultado |
|---|---|
| Fecha | 19 de diciembre de 2026 |
| Proyecto | `emmanuel-jaime/AI-Engineering` — Pre-entrega 1 (Coderhouse) |
| Base | Informe [RUN-001](../RUN-001/INFORME.md): 0 críticos, 6 altos, 9 medios, 4 bajos |
| Alcance | Corrección de hallazgos, pruebas de regresión, documentación y commit local |
| Hallazgos corregidos | 14 de 19 completos, 4 parciales con justificación, 1 diferido |
| Pruebas | 183/183 aprobadas (antes: 72/104 + 0 regresiones) |
| Consumo de API pagas | Ninguno: 0 solicitudes a OpenAI o Anthropic, 0 tokens |
| Push al remoto | **No realizado** (pendiente de autorización) |

### 1. Resumen ejecutivo

Se corrigieron los seis hallazgos altos de RUN-001. Cinco quedaron completos (A-01, A-02, A-04, A-05 y A-06 en su parte local) y A-03 quedó corregido salvo el deadline interno, que se delega al llamador con un patrón documentado y probado. De los nueve medios, cinco se corrigieron por completo (M-01, M-02, M-03, M-04 y M-09), tres en parte (M-05, M-06 y M-08) y uno se difirió (M-07, propio de producción). Los cuatro bajos quedaron corregidos.

Se conservó la arquitectura: misma clase abstracta, mismos dos adaptadores, mismo manager y misma firma de `stream()` (un `AsyncIterator[str]`, como pide la consigna). No se reemplazó la política de reintentos de los SDK. Se la frena desde la respuesta HTTP con el encabezado `x-should-retry`, mecanismo que ambos SDK obedecen. Así las 20 pruebas de reintento, backoff y jitter de RUN-001 siguen aprobadas.

Cada defecto corregido tiene al menos una prueba nueva que **falla contra el código auditado en RUN-001** (62 fallos más un bloqueo reproducido) y **pasa con el código actual**.

### 2. Fase A — Recuperación y planificación

| Paso | Resultado | Evidencia |
|---|---|---|
| Informe RUN-001 | Localizado y leído completo: `audit/RUN-001/INFORME.md`, pruebas y anexos. | — |
| Consigna oficial | Disponible como texto aportado por el estudiante en la sesión de trabajo. No se pudo contrastar con el sitio de Coderhouse (sin acceso autenticado). No se copió al repositorio por tratarse de material del curso. | Sección 6 |
| Integridad inicial | Los 15 archivos coinciden con `sha256_final` de RUN-001. | Verificación con `hashlib` |
| Git | Rama `master`, único commit `6475518` (solo `README.md`), igual en `origin/master`. Implementación sin seguimiento. | `git status`, `git ls-remote` |
| Línea base | Originales 30/30 · Offline 38/70 (32 fallos) · Loopback 4/4. Idéntica a RUN-001. | [antes-originales](antes-originales.txt), [antes-offline](antes-offline.txt), [antes-loopback](antes-loopback.txt) |
| Reproducción | Los 32 fallos se asignaron a sus hallazgos. Además se confirmaron con los SDK instalados: error SSE de OpenAI como `APIError` con `type`/`code`; de Anthropic como `APIStatusError` con HTTP 200; stream truncado sin excepción en ambos; espera real de 3600 s en Anthropic (cortada a los 15 s). | [regresiones-contra-run001](regresiones-contra-run001.txt) |

#### 2.1 Clasificación de impacto

| ID | Severidad RUN-001 | Impacto académico | Impacto técnico | Impacto productivo |
|---|---|---|---|---|
| A-01 | Alta | Medio: la consigna pide manejo de errores | Alto: resultados parciales como válidos | Alto |
| A-02 | Alta | Bajo | Medio: conexiones retenidas | Alto |
| A-03 | Alta | Bajo | Alto: configuración inválida aceptada; espera de 1 h | Alto |
| A-04 | Alta | Medio: la consigna menciona «límite de cuota» | Medio | Alto: reintentos inútiles |
| A-05 | Alta | Bajo | Medio | Alto: exposición de datos |
| A-06 | Alta | **Crítico**: el repositorio es el entregable | Bajo | Medio |
| M-01 | Media | Bajo | Medio | Medio |
| M-02 | Media | Medio: `main.py` es el script de validación | Medio | Medio |
| M-03 | Media | Medio: «sin que se corte el programa» | Medio | Medio |
| M-04 | Media | Bajo | Bajo: mensaje engañoso | Medio |
| M-05 | Media | Bajo | Medio | Medio |
| M-06 | Media | Medio: instalación reproducible | Medio | Alto |
| M-07 | Media | Nulo: fuera de la consigna | Bajo | Alto |
| M-08 | Media | Bajo | Bajo | Medio |
| M-09 | Media | Bajo | Medio: cobertura de ciclo de vida | Medio |
| B-01 a B-04 | Baja | Bajo: claridad del README | Bajo | Bajo |

### 3. Fase B — Remediación

#### 3.1 Decisiones de diseño

1. **Una sola política de reintentos (la del SDK).** RUN-001 pidió no duplicar reintentos. Un bucle propio habría dejado sin efecto las 20 pruebas de backoff/jitter aprobadas. Se instaló un *hook* de respuesta en el cliente HTTP (`clients/base.py`, `install_retry_guard`) que marca `x-should-retry: false` en dos casos: errores 429 de cuota permanente y `Retry-After` mayor que 60 s. Ambos SDK obedecen ese encabezado antes de reintentar.
2. **Conteo real de reintentos.** Los SDK anotan `x-stainless-retry-count` en cada solicitud. El cliente lo lee de la última solicitud para informar cuántos reintentos hubo, en lugar del máximo configurado.
3. **Errores de stream tipados sin cambiar la interfaz.** `StreamError` es una subclase de `str`. Un consumidor que solo imprime sigue funcionando, y uno programático lo distingue con `isinstance` y lee `.error` (un `LLMError`). Se mantiene `stream() -> AsyncIterator[str]`, como pide la consigna.
4. **Completitud del stream.** Se exige la señal de finalización documentada de cada proveedor: `finish_reason` en OpenAI, `stop_reason` en Anthropic. El SDK de OpenAI consume `[DONE]` internamente y no lo expone, así que `finish_reason` es la única señal pública.
5. **Mensajes de error propios.** `LLMError.message` y el log contienen solo textos del proyecto y campos controlados: proveedor, tipo, estado, reintentos y `request_id` validado con una expresión regular. Nunca el texto devuelto por el proveedor.

#### 3.2 Archivos modificados

| Archivo | Cambio |
|---|---|
| `schemas.py` | `ClientOptions` (reintentos 0–10; timeout >0, ≤600, finito); `StreamError`; `ErrorType` con `conflict`, `incomplete`, `invalid_response`; `LLMError` con `retries`, `retry_after`, `request_id`; `ModelConfig` inmutable. |
| `clients/base.py` | Clasificación por estado HTTP y tipo/código del proveedor; separación entre HTTP 200 y error lógico del stream; conteo real de reintentos; saneamiento de mensajes y logs; hook `install_retry_guard`; validación de opciones en el constructor. |
| `clients/openai_client.py` | `async with` sobre el stream; negativas (`message.refusal`, `delta.refusal`) y `content_filter`; stream sin `finish_reason` → `incomplete`; `choices=[]` → `invalid_response`. |
| `clients/anthropic_client.py` | Stream sin `stop_reason` → `incomplete`; errores de stream como `StreamError`; hook de reintentos. |
| `manager.py` | Validación de `LLM_MAX_RETRIES`/`LLM_TIMEOUT` con `ClientOptions`; construcción del cliente dentro del `try`; docstring sobre `.env` y ciclo de vida. |
| `main.py` | Código de salida distinto de cero si falla `generate()` **o** `stream()`. |
| `tests/test_regressions_run002.py` | **Nuevo**: 79 casos de regresión. |
| `tests/test_clients.py` | Solo el fixture `openai_stream`: se agregó el chunk final con `finish_reason="stop"` que envía el protocolo real. La aserción no cambió (ver 3.3). |
| `requirements.txt`, `requirements-dev.txt`, `pyproject.toml` | Versiones fijadas (`==`) y `httpx2` declarado como dependencia directa. |
| `.gitignore` | `.env.*` ignorado, `.env.example` versionable. |
| `README.md` | Correcciones B-01/B-03/B-04; documentación de `StreamError`, deadline con `asyncio.timeout`, `aclosing`, código de salida, ciclo de vida y límites conocidos. |

#### 3.3 Modificación de una prueba original (transparencia)

`tests/test_clients.py::test_openai_stream_yields_chunks_in_order` simulaba un stream de OpenAI que terminaba con `[DONE]` sin ningún chunk con `finish_reason`. El protocolo real siempre envía ese chunk. Con la corrección de A-01, ese stream se informa ahora como incompleto, que es el comportamiento buscado. Se agregó el chunk faltante al fixture **sin tocar la aserción** (el texto debe llegar completo y en orden). Además, `test_a01_openai_done_without_finish_reason_is_incomplete` fija explícitamente la decisión. La prueba modificada también pasa contra el código RUN-001, así que el cambio no debilita el criterio. Las otras 29 pruebas originales no se modificaron.

#### 3.4 Dependencias

No se incorporaron dependencias nuevas. `httpx2` ya estaba instalado como transporte de ambos SDK; ahora se declara porque `clients/base.py` lo importa directamente para el hook.

### 4. Fase C — Validación

#### 4.1 Pruebas antes y después

| Suite | Antes (RUN-001) | Después (RUN-002) | Evidencia |
|---|---:|---:|---|
| Originales (`tests/test_clients.py`, `tests/test_schemas_and_manager.py`) | 30/30 | 30/30 | [antes](antes-originales.txt) · [después](despues-originales.txt) |
| Aceptación RUN-001 offline | 38/70 | **70/70** | [antes](antes-offline.txt) · [después](despues-offline.txt) |
| Aceptación RUN-001 loopback (`127.0.0.1`) | 4/4 | 4/4 | [antes](antes-loopback.txt) · [después](despues-loopback.txt) |
| Regresiones RUN-002 contra código RUN-001 | — | 16/79 (+1 bloqueo de 3600 s) | [regresiones-contra-run001](regresiones-contra-run001.txt) |
| Regresiones RUN-002 contra código actual | — | **79/79** | [después](despues-regresiones.txt) |
| **Total** | **72/104** | **183/183** | — |

- **Estabilidad:** tres repeticiones consecutivas de originales + regresiones + offline dieron 179/179 cada una ([repeticiones](repeticiones.txt)).
- **Evidencia del «antes»:** el código RUN-001 no estaba versionado. Se reconstruyó en un directorio temporal y se verificó **byte a byte** con las huellas `sha256_inicial` de RUN-001: 12 de 12 archivos de código y configuración coinciden ([reconstruccion-run001](reconstruccion-run001.txt)).
- **Pruebas que ya pasaban antes:** las 16 regresiones que pasan contra RUN-001 son pruebas de no-regresión intencionales. Cubren el stream completo sin error, el cierre en Anthropic, valores como `abc`/`2.5` que `int()` ya rechazaba, los reintentos cortos y transitorios que deben seguir ocurriendo, el patrón de deadline del llamador, el 402 de Anthropic y la CLI exitosa.
- **CLI:** contra un puerto cerrado devuelve `exit=2` con `network (tras 1 reintento)` en ambos modos y proveedores. Con `LLM_TIMEOUT=0` devuelve `exit=1` con `ConfigurationError`, sin traceback ([cli](cli.txt)).
- **Instalación limpia:** en un venv nuevo con Python 3.12, `uv pip install --offline -r requirements-dev.txt` desde la caché local y `uv pip check` dieron «All installed packages are compatible». Falta verificar una instalación con descarga desde PyPI en otra máquina.

#### 4.2 Matriz de remediación

| ID | Sev. | Reproducción | Corrección implementada | Archivos | Evidencia de validación | Estado final |
|---|---|---|---|---|---|---|
| A-01 | Alta | REPRODUCIDO (4 casos offline + probe SDK) | Negativas y `content_filter` → `refusal`; stream sin señal de fin → `incomplete` (StreamError, reintentable) | `openai_client.py`, `anthropic_client.py`, `schemas.py`, `base.py` | `test_a01_*` (8): 6 fallan antes, 8/8 después; offline `truncated`/`refusal` 5/5 | **CORREGIDO** |
| A-02 | Alta | REPRODUCIDO (`closed=False` en OpenAI) | `async with` sobre `AsyncStream` | `openai_client.py` | `test_a02_*` (4): OpenAI falla antes, 4/4 después; offline `early_aclose` 2/2 | **CORREGIDO** |
| A-03 | Alta | REPRODUCIDO (10 config + espera de 3600 s) | `ClientOptions` valida reintentos y timeout en manager y constructor; `Retry-After` > 60 s no se reintenta y se informa en `retry_after`; deadline total con `asyncio.timeout` documentado y probado | `schemas.py`, `base.py`, `manager.py`, `README.md` | `test_a03_*` (32): 23 fallan antes + 1 bloqueo, 32/32 después; offline 11/11 | **CORREGIDO PARCIALMENTE**: sin deadline interno (ver 5) |
| A-04 | Alta | REPRODUCIDO (3 intentos; 5 códigos como `rate_limit`) | Hook `x-should-retry: false` para 6 códigos de cuota y `billing_error`; clasificación `quota` no reintentable | `base.py` | `test_a04_*` (9): 6 fallan antes, 9/9 después; offline 6/6 | **CORREGIDO** |
| A-05 | Alta | REPRODUCIDO (marcador en mensaje y log) | Mensajes propios por categoría; log con campos permitidos; `request_id` validado | `base.py` | `test_a05_*` (12): 12 fallan antes, 12/12 después; offline 2/2 | **CORREGIDO** (alcance: logs del proyecto; ver 5) |
| A-06 | Alta | REPRODUCIDO (`HEAD` = solo README) | Commit local con toda la entrega; verificación de checkout limpio | todos | Sección 7 | **CORREGIDO LOCALMENTE**: push pendiente de autorización |
| M-01 | Media | REPRODUCIDO | 408 → `timeout`, 409 → `conflict` (reintentables); sobrecarga SSE → `server`; error de stream con `status_code=None` | `base.py`, `schemas.py` | `test_m01_*` (6): 6 fallan antes, 6/6 después; offline `error_event`/408 4/4 | **CORREGIDO** |
| M-02 | Media | REPRODUCIDO (exit 0) | Exit ≠ 0 si falla cualquiera de los dos modos | `main.py` | `test_m02_*` (2); offline `cli` 1/1; [cli](cli.txt) | **CORREGIDO** |
| M-03 | Media | REPRODUCIDO (`IndexError`) | `choices=[]` → `invalid_response` | `openai_client.py` | `test_m03_*`; offline `empty_choices` 1/1 | **CORREGIDO** |
| M-04 | Media | REPRODUCIDO («tras 2 reintentos» con 1 intento) | Conteo desde `x-stainless-retry-count`; campo `retries` | `base.py`, `schemas.py` | `test_m04_*` (4): 4 fallan antes, 4/4 después; offline 2/2 | **CORREGIDO** |
| M-05 | Media | CONFIRMADO por inspección | `StreamError` tipado (`isinstance`, `.error`) sin cambiar la firma de `stream()` | `schemas.py`, adaptadores, `main.py`, `README.md` | `test_a01_*`, `test_m01_*` verifican `isinstance` y `.error` | **CORREGIDO PARCIALMENTE**: `finish_reason`/uso no se exponen durante el stream |
| M-06 | Media | CONFIRMADO por inspección | Versiones fijadas `==`; `httpx2` declarado; rangos acotados en `pyproject` | `requirements*.txt`, `pyproject.toml` | Instalación limpia offline + `uv pip check` | **CORREGIDO PARCIALMENTE**: sin lockfile transitivo ni CI |
| M-07 | Media | CONFIRMADO por inspección | Documentado: un cliente por aplicación y `asyncio.Semaphore` para limitar concurrencia | `manager.py` (docstring), `README.md` | Offline `concurrent_generate` 2/2 | **DIFERIDO** (producción, fuera de la consigna) |
| M-08 | Media | CONFIRMADO por inspección | `ModelConfig` inmutable; orden de mensajes `system` documentado; limitación por modelo documentada | `schemas.py`, `anthropic_client.py`, `README.md` | `test_m08_*` falla antes, pasa después | **CORREGIDO PARCIALMENTE**: sin validación por modelo |
| M-09 | Media | CONFIRMADO por inspección | Nuevas pruebas con `async with`, streams incrementales, `aclose`, `break`, cancelación y timeout | `tests/test_regressions_run002.py` | 79/79 | **CORREGIDO** (suite original preservada) |
| B-01 | Baja | CONFIRMADO | README y docstring: el manager no carga `.env` | `README.md`, `manager.py` | Inspección | **CORREGIDO** |
| B-02 | Baja | REPRODUCIDO (`.env.local` no ignorado) | `.env.*` + `!.env.example` | `.gitignore` | `git check-ignore`: `.env`, `.env.local` y `.env.production` ignorados; `.env.example` no | **CORREGIDO** |
| B-03 | Baja | CONFIRMADO | Redacción de `stream()` como generador asíncrono | `README.md` | Inspección | **CORREGIDO** |
| B-04 | Baja | CONFIRMADO | La afirmación de no bloqueo se limita al I/O de los SDK | `README.md` | Inspección | **CORREGIDO** |

### 5. Hallazgos pendientes y justificación

| ID | Pendiente | Justificación | Condición de cierre |
|---|---|---|---|
| A-03 (parcial) | Deadline total interno con presupuesto propagado a cada intento. | La consigna no lo pide y agregarlo es una funcionalidad nueva (restricción de RUN-002). La cancelación ya funciona: RUN-001 la aprobó y `test_a03_caller_deadline_*` demuestra que `asyncio.timeout()` corta el stream y libera la respuesta. La espera más larga sin control (Retry-After) quedó acotada a 60 s. | Autorización para agregar `deadline` a `ClientOptions`. |
| A-05 (alcance) | Logs internos de los SDK en nivel DEBUG. | Son loggers de terceros (`openai`, `anthropic`, `httpx2`), desactivados por defecto; `main.py` usa nivel ERROR. Lo controla el proyecto. | Política de logging de la aplicación que use el cliente. |
| A-06 | Push al remoto. | La instrucción de RUN-002 prohíbe el push sin autorización. | Autorización explícita del responsable. |
| M-05 (parcial) | `finish_reason` y uso de tokens durante el stream. | Exponerlos requiere eventos tipados, lo que cambia la interfaz textual que pide la consigna. | Autorización para un método adicional `stream_events()`. |
| M-06 (parcial) | Lockfile de dependencias transitivas y CI con Python 3.12. | Generar un lock con resolución requiere red y elegir una herramienta (pip-tools/uv); un workflow de CI es infraestructura nueva. Las versiones directas están fijadas y `audit/RUN-001/entorno.txt` registra el freeze completo. | Decisión de herramienta y autorización para el workflow. |
| M-07 | Límites de concurrencia y backpressure. | Requisito de producción, sin relación con la consigna. Se documentó la guía de uso. | Requisitos de carga reales. |
| M-08 (parcial) | Validación de parámetros según el modelo. | Las capacidades cambian por modelo y versión; validarlo localmente exige mantener una tabla que se desactualiza. La API informa el rechazo como `bad_request` controlado. | Lista acordada de modelos soportados. |
| — | Integración real con OpenAI y Anthropic. | Prohibido consumir APIs pagas en RUN-002. | Autorización y presupuesto explícitos (P2 de RUN-001). |

### 6. Cumplimiento de la consigna

Contraste con el texto de la consigna aportado en la sesión. Coderhouse no lo verificó de forma independiente y no se dispuso de rúbrica.

| Requisito de la consigna | Estado | Evidencia |
|---|---|---|
| Entorno con Python 3.12; `openai`, `anthropic`, `pydantic`, `python-dotenv` | CUMPLE | `requirements.txt`; venv 3.12.14; instalación limpia |
| `schemas.py` con `ChatMessage` (role, content) y `ModelConfig` (temperatura 0–2, `max_tokens` > 0) | CUMPLE | `schemas.py`; `test_schemas_and_manager.py` |
| `BaseLLMClient` abstracta con `generate()` y `stream()` asíncronos | CUMPLE | `clients/base.py` (`stream` como generador asíncrono) |
| `OpenAIClient` y `AnthropicClient` con `AsyncOpenAI` y `AsyncAnthropic` | CUMPLE | Adaptadores; suites originales y offline |
| `AsyncLLMManager` elige según `LLM_PROVIDER` del `.env` | CUMPLE | `manager.py` + `load_dotenv()` en `main.py` |
| `stream()` con `yield` dentro de `async for` sobre el stream del SDK | CUMPLE | Adaptadores |
| Errores de red y de límite de tasa como mensaje controlado, sin cortar el programa | CUMPLE | `test_errors_do_not_raise`, regresiones, CLI |
| `main.py`: carga `.env`, usa el manager y pregunta «¿Qué es la entropía?» en modo normal y streaming | CUMPLE en simulación | [cli](cli.txt); respuesta real NO VERIFICADA |
| `README.md` con ejecución y variables; `.env.example` | CUMPLE | `README.md`, `.env.example` |
| Errores comunes: cliente síncrono en función async; fuga de excepciones | CUMPLE | Solo clientes async; excepciones del SDK capturadas |
| Repositorio de GitHub con la implementación | **NO CUMPLE TODAVÍA** | Commit local listo; push pendiente de autorización |

### 7. Fase D — Versionado

- **Secretos:** sin coincidencias de patrones de claves (`sk-…`, `sk-ant-…`, AWS, GitHub, claves privadas) fuera de `.venv`. Las API keys solo aparecen como marcadores (`sk-...`, `test-key`, `audit-fake-key`). No hay archivos `.env` presentes ni datos personales en los archivos versionados.
- **Archivos de entorno:** `.env` y sus variantes están ignorados; `.venv/`, `__pycache__/` y `.pytest_cache/` también.
- **Rutas locales:** con autorización del responsable, la ruta absoluta del proyecto (que incluía el usuario de Windows) se reemplazó por `<repo>` en las líneas `platform`/`rootdir` del encabezado de pytest. Se aplicó en las salidas de RUN-002 y en `audit/RUN-001/resultados-{originales,offline,loopback}.txt`. No se modificó ningún otro contenido de la evidencia de RUN-001; `integridad.json` cubre los archivos del proyecto, no estas salidas, así que sus huellas siguen siendo válidas.
- **Finales de línea:** el repositorio guarda LF. En un checkout de Windows con `core.autocrlf=true` los archivos quedan con CRLF y sus SHA-256 difieren de `integridad.json`. Para comparar huellas en RUN-003 conviene clonar con `git -c core.autocrlf=false clone`.
- **Commit:** se preparó un commit local con la implementación, las pruebas, la documentación y los artefactos de `audit/RUN-001` y `audit/RUN-002`. La verificación del checkout limpio y el identificador del commit se informan en el resumen de la entrega. **No se hizo push.**

### 8. Consumo de recursos y tiempo

| Recurso | Medición |
|---|---|
| Solicitudes a APIs pagas / tokens | 0 / 0 |
| Red externa | Ninguna (instalación con `uv --offline` desde la caché local) |
| Línea base (3 suites) | 25,5 s |
| Validación posterior (4 suites) | 35 s; repeticiones de 6,8–7,0 s cada una |
| Regresiones contra RUN-001 | 7,3 s + 15 s del caso de bloqueo cortado |
| Tamaño del código | 1.505 líneas Python (biblioteca, CLI y pruebas del proyecto) |

### 9. Dictamen

**Preparación para auditoría independiente RUN-003: APTO, con una condición.** Los seis altos tienen corrección verificada (A-03 y A-06 con las salvedades de la sección 5). Las 70 pruebas de aceptación de RUN-001 pasan sin cambios y cada corrección tiene regresiones que fallan contra el código auditado. RUN-003 debería auditar la revisión publicada en GitHub. Por eso la condición es autorizar el push de este commit, para que el remoto deje de estar desactualizado.

**Dictamen académico: no se declara aprobado.** La implementación cumple localmente los requisitos de la consigna. Falta la publicación en GitHub (requisito del entregable) y no se dispone de la rúbrica oficial ni de una respuesta real de los modelos.

**Preparación para producción: NO APROBADO.** Quedan pendientes el deadline interno, los límites de concurrencia, el lockfile y CI, la validación por modelo y una integración real autorizada con ambos proveedores.
