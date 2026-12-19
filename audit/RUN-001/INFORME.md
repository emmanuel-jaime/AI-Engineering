# RUN-001 — Unified Async LLM Client

## Informe de auditoría técnica independiente

| Datos de la auditoría | Resultado |
|---|---|
| Fecha | 19 de diciembre de 2026 |
| Proyecto | `emmanuel-jaime/AI-Engineering` — Pre-entrega 1 de Coderhouse |
| Modalidad | Revisión de código, pruebas existentes y pruebas independientes de aceptación |
| Calificación técnica | **6,9/10** |
| Dictamen técnico general | **CON RESERVAS** |
| Dictamen de preparación para producción | **NO APROBADO** |

### 1. Resumen ejecutivo

La entrega local implementa una abstracción funcional para OpenAI y Anthropic mediante sus SDK asíncronos. Se verificaron la selección del proveedor, la generación de texto, el streaming SSE simulado, la validación básica de mensajes, la ejecución concurrente y la delegación de reintentos con backoff exponencial y jitter a ambos SDK. Los identificadores de los tres modelos documentados existen en la documentación oficial.

Las 30 pruebas originales pasan. La auditoría añadió 70 casos de aceptación con transporte simulado y cuatro con transporte HTTP real contra un servidor en `127.0.0.1`. Los resultados revelan limitaciones importantes en la integridad del streaming, la liberación temprana de conexiones de OpenAI, la validación de configuración, la clasificación de errores de cuota y la exposición de mensajes sensibles en errores y logs. Una espera de reintento de una hora fue programada por el SDK de Anthropic en una simulación, incluso con un timeout de transporte de 0,25 segundos.

| Ejecución | Casos | Aprobados | Fallidos | Resultado |
|---|---:|---:|---:|---|
| Suite original | 30 | 30 | 0 | APROBADO |
| Aceptación independiente con HTTP simulado | 70 | 38 | 32 | NO APROBADO |
| Transporte real contra servidor local | 4 | 4 | 0 | APROBADO |
| Total de casos ejecutados | 104 | 72 | 32 | CON RESERVAS |
| Integraciones con OpenAI y Anthropic remotos | 0 | — | — | NO VERIFICADO |

Los 32 fallos corresponden a criterios de robustez adicionales, varios de ellos parametrizados para ambos proveedores. La evaluación ponderada considera seis hallazgos altos, nueve medios y cuatro bajos. No se confirmaron hallazgos críticos.

**Alcance material de la entrega.** La auditoría se realizó sobre el árbol de trabajo local. Al inicio, `README.md` estaba modificado y los módulos Python, configuración y pruebas estaban sin seguimiento por Git. El único commit local y remoto visible era [`6475518` (Primer commit)](https://github.com/emmanuel-jaime/AI-Engineering/commit/6475518a1bca4e67b5dd2fda1b2fdac4516577cb), cuyo árbol contiene únicamente `README.md`. Un evaluador que clone esa revisión no recibe la implementación auditada. La consigna oficial y su rúbrica no fueron encontradas en el repositorio ni en la búsqueda pública del sitio de Coderhouse.

**Integridad.** Se compararon las huellas SHA-256 de 15 archivos preexistentes antes y después de la revisión. Las 15 coincidieron. Los artefactos de la auditoría se encuentran en `audit/RUN-001/`. No se utilizaron claves reales deliberadamente, no se realizaron llamadas a las API remotas de los proveedores y no se generó consumo de tokens. Véase [manifiesto de integridad](integridad.json).

### 2. Metodología y entorno

- Inspección de `schemas.py`, `manager.py`, `main.py`, los dos adaptadores, la clase abstracta, las pruebas, requisitos, documentación, `.gitignore` y `.env.example`.
- Ejecución con Windows, Python 3.12.14, `openai==3.74.1`, `anthropic==2.23.0`, `pydantic==2.14.4`, `python-dotenv==1.2.4`, `pytest==9.2.0`, `httpx2==2.18.1` y `anyio==4.16.0`. La comprobación de dependencias `uv --no-cache pip check --python .\.venv\Scripts\python.exe` confirmó 24 paquetes compatibles. [Inventario del entorno](entorno.txt).
- Pruebas simuladas con los SDK instalados y `httpx2.MockTransport`, bloqueando el transporte HTTP por defecto en las pruebas adicionales. Se utilizaron respuestas de prueba, errores de transporte inyectados, SSE y claves ficticias. Para comprobar tiempos programados de backoff se sustituyó la espera por una función asíncrona en la suite independiente y se controló el valor aleatorio; se ejecutó también la prueba original de reintento con una espera real corta.
- Pruebas HTTP de loopback con servidor temporal, demoras controladas, URL local explícita y proxies del entorno desactivados. Esto ejercita sockets y el timeout efectivo de los SDK en un entorno simulado del proveedor.
- Consulta de documentación oficial de los proveedores y del código de los SDK instalados. La compatibilidad de cuenta, permisos, región, facturación, respuesta de cada modelo remoto y estabilidad bajo carga real requieren una integración autorizada.

#### 2.1 Criterios de evaluación

| Clasificación | Significado |
|---|---|
| APROBADO | Evidencia reproducible positiva para el alcance indicado. |
| CON RESERVAS | Implementación funcional, con limitaciones, inconsistencias o garantías parciales. |
| NO APROBADO | Prueba de aceptación incumplida o incumplimiento demostrado mediante inspección. |
| NO VERIFICADO | Evidencia insuficiente o comprobación fuera del alcance autorizado. |

Las referencias `archivo:línea` corresponden a la versión local auditada. Las expectativas independientes de operación fiable y producción se indican explícitamente. Su inclusión no implica que todas sean requisitos de Coderhouse.

### 3. Matriz de funcionalidades verificadas

| Área / funcionalidad | OpenAI | Anthropic | Evidencia y alcance |
|---|---|---|---|
| Interfaz `generate`, `stream`, `close`, contexto asíncrono | APROBADO | APROBADO | `clients/base.py:45–68`; generación y streaming simulados, contexto y cierre comprobados. |
| Selección de proveedor por entorno y override explícito | APROBADO | APROBADO | `manager.py:28–62`; pruebas de manager y CLI `--help`. |
| Validación básica Pydantic, roles, contenido, temperatura y tokens | APROBADO | APROBADO | `schemas.py:12–43`; suite original. La lista vacía genera `ValueError`. |
| Configuración por llamada y serialización de mensajes | APROBADO | APROBADO | `clients/openai_client.py:34–45`; `clients/anthropic_client.py:37–55`; prueba independiente de override. |
| Adaptación inicial del mensaje de sistema | APROBADO | APROBADO | OpenAI conserva el mensaje y Anthropic lo pasa como parámetro `system`. Tests originales `test_clients.py:50–80`, `:117–140`. |
| Generación de respuesta, contenido, uso de tokens y motivo de finalización | APROBADO | APROBADO | `openai_client.py:47–61`; `anthropic_client.py:57–73`; JSON de éxito simulado. |
| Streaming incremental y orden de fragmentos | APROBADO | APROBADO | `openai_client.py:63–79`; `anthropic_client.py:75–90`; SSE simulado y loopback. |
| Concurrencia de tres `generate()` sobre un cliente compartido | APROBADO | APROBADO | `test_audit_offline.py:121–139`; barrera, tres operaciones simultáneas bajo `asyncio.gather`. |
| Ausencia absoluta de operaciones bloqueantes | CON RESERVAS | CON RESERVAS | Camino I/O con SDK async. `main.py:23,37–58` realiza lectura dotenv y escritura de consola síncronas; `base.py:131` usa logging síncrono. |
| Timeout configurado y timeout de lectura real en loopback | APROBADO | APROBADO | `manager.py:58–62`; constructores de adaptadores; `test_audit_loopback.py:54–70`. |
| Timeout total incluyendo streaming, reintentos y espera | NO APROBADO | NO APROBADO | No hay deadline de operación; loopback supera 0,25 s con actividad periódica. Criterio de producción. |
| Cancelación en generación, backoff y lectura del próximo fragmento | APROBADO | APROBADO | `test_audit_offline.py:143–160,236–259,314–327`. `CancelledError` se propaga. |
| Cierre de respuesta en agotamiento o error de transporte | APROBADO | APROBADO | `test_audit_offline.py:280–298,331–339`; `ProbeStream.closed` observado. |
| Cierre temprano mediante `aclose()` del generador público | NO APROBADO | APROBADO | OpenAI carece de contexto de stream; Anthropic lo usa. `openai_client.py:68–79`; `anthropic_client.py:80–90`. |
| Reintentos ante 429, 503, 408, 409, conexión, timeout | APROBADO | APROBADO | `test_audit_offline.py:164–190`; segundo intento exitoso en los 12 casos simulados. |
| Backoff exponencial, jitter y máximo de intentos | APROBADO | APROBADO | `test_audit_offline.py:194–216`; 3 reintentos, 4 intentos, demoras de 0,5, 0,9 y 1,6 s programadas. |
| `Retry-After` (2 s) y `retry-after-ms` (150 ms) | APROBADO | APROBADO | Cuatro casos simulados en `test_audit_offline.py:220–232`. |
| Presupuesto de espera de reintento | CON RESERVAS | NO APROBADO | OpenAI SDK limita señal del servidor a 120 s; Anthropic programó 3.600 s; ausencia de presupuesto total en ambos. |
| Normalización de 400, 401, 429, 500 y fallo de conexión | APROBADO | APROBADO | `clients/base.py:85–129`; diez casos parametrizados originales verifican ambos modos. |
| Timeout de transporte antes y después de comenzar SSE | APROBADO | APROBADO | Casos independientes de `ReadTimeout` y `ReadError` en ambos proveedores. |
| HTTP 402 y 408 | CON RESERVAS | CON RESERVAS | 402 se clasifica como `quota`; 408 se clasifica como `bad_request`, `retryable=False`. |
| Errores SSE de sobrecarga | NO APROBADO | NO APROBADO | `unknown` en ambos; en Anthropic aparece además `HTTP 200` como estado de envoltura. |
| Manejo de negativa del modelo | NO APROBADO | APROBADO | OpenAI ignora `message.refusal` y `delta.refusal`; Anthropic procesa `stop_reason == "refusal"`. |
| Detección de stream truncado sin evento de cierre | NO APROBADO | NO APROBADO | Con cuerpo SSE de prueba incompleto, ambos finalizan con `['hola']` sin expresar el fallo. |
| Cuota y facturación definitivas | NO APROBADO | CON RESERVAS | OpenAI reconoce un código histórico y HTTP 402, pero no cinco códigos documentados. Ambos mapean 402; pago real no probado. |
| Configuración de robustez inválida rechazada coherentemente | NO APROBADO | NO APROBADO | 10 casos fallidos de timeout y reintentos inválidos; `manager.py:52–62`. |
| Gestión básica de credenciales | APROBADO | APROBADO | Variables de entorno, claves ficticias en ejemplo y tests, `.env` ignorado. |
| Saneamiento de errores y logs | NO APROBADO | NO APROBADO | Marcador sintético de secreto aparece en mensaje devuelto y warning. `base.py:119–147`. |
| Compatibilidad con SDK instalado y payload configurado | APROBADO | APROBADO | SDK reales usados en todo el procesamiento simulado y local. SDK Anthropic emite versión API `2026-10-21`. |
| Validez documental de los modelos configurados | APROBADO | APROBADO | Catálogos oficiales: `gpt-4o-mini`, `claude-opus-5-5`, `claude-haiku-5-5`. |
| Acceso efectivo y respuesta de los modelos remotos | NO VERIFICADO | NO VERIFICADO | Sin llamadas a endpoints de pago. |
| Exit status de la CLI en fallos de streaming | NO APROBADO | CON RESERVAS | Se reprodujo el código 0 con OpenAI y stream 503; `main.py:54–60` aplica idéntica decisión para ambos. |
| Límites de concurrencia / rate limiting local bajo carga | CON RESERVAS | CON RESERVAS | Sin mecanismo propio de backpressure o límite de tareas; capacidad real NO VERIFICADA. |

### 4. Análisis técnico y hallazgos

La severidad considera impacto y probabilidad bajo uso de producción. Un hallazgo con severidad alta puede coexistir con una implementación académica funcional. Se observaron **0 hallazgos críticos confirmados**. No hay evidencia de una credencial real expuesta, de corrupción permanente o de gasto real; dichos escenarios quedan fuera de la evidencia del RUN-001.

#### 4.1 Hallazgos altos

**A-01 — NO APROBADO | Falsa finalización exitosa de streaming incompleto y negativas de OpenAI.**

- Evidencia: `clients/openai_client.py:51–61,69–76`; `clients/anthropic_client.py:81–87`; `schemas.py:87–89`. En OpenAI una negativa en `message.refusal` produce `ok=True`, contenido `''`, `error=None`. Con `delta.refusal` se obtuvieron cero fragmentos. El EOF después de un fragmento, sin `[DONE]` ni evento normal de finalización de Anthropic, produjo `['hola']` para ambos.
- Impacto: una respuesta rechazada o parcial podría persistirse como resultado válido. No debe inferirse completitud a partir de terminar `async for`.
- Remediación: interpretar campos de negativa y filtros documentados, verificar señales de terminación, devolver un evento de error distinguible y marcar el estado de completitud. Añadir casos de EOF, negativas, truncamiento por longitud y filtrado de contenido. Evidencia adicional: `test_audit_offline.py:331–369`.

**A-02 — NO APROBADO | Cierre temprano de streaming de OpenAI.**

- Evidencia: `clients/openai_client.py:68–79` obtiene el stream sin un `async with` ni `finally`; `clients/anthropic_client.py:81–85` sí utiliza contexto. Tras leer un fragmento y ejecutar `aclose()` sobre el generador público, la respuesta HTTP simulada de OpenAI permaneció abierta en ese instante (`closed=False`). Anthropic la cerró. La cancelación durante la lectura del siguiente evento cerró correctamente ambos en los casos ejecutados.
- Impacto: retención de recursos cuando el consumidor termina voluntariamente y conserva o reutiliza el cliente. No se midió acumulación de sockets reales.
- Remediación: usar el contexto asíncrono del stream del SDK o un `try/finally` con cierre explícito; documentar `contextlib.aclosing` para consumo parcial y probar cierre, errores, cancelación y `break`. Evidencia adicional: `test_audit_offline.py:302–327`.

**A-03 — NO APROBADO | Validación incompleta de robustez y ausencia de deadline global.**

- Evidencia: `manager.py:52–62` transforma valores con `int` y `float`, luego instancia fuera del `try`. Para `LLM_MAX_RETRIES=-1`, OpenAI lanzó `ValueError` sin normalizar y Anthropic aceptó la configuración. Los dos aceptaron `LLM_TIMEOUT=0`, `-1`, `nan` e `inf`. `main.py:25–29` solo captura `ConfigurationError`. Se verificó que un timeout de lectura de 0,25 s permite un stream de 0,561 s (OpenAI) y 0,541 s (Anthropic), debido a la recepción periódica de bytes.
- Impacto: configuración inválida y tiempo total de espera impredecible. Un header `Retry-After: 3600` provocó una demora programada de 3.600 s en Anthropic 2.23.0, con un reintento y `timeout=0.25`; la espera se interceptó y no se durmió una hora. En OpenAI 3.74.1 el SDK aplica un límite de 120 s a indicaciones del servidor.
- Remediación: validar `max_retries` no negativo y acotado; `timeout` positivo, finito y acotado. Diferenciar timeout de transporte y deadline global, propagar el presupuesto restante a cada intento y limitar esperas. Para un `Retry-After` superior al presupuesto, terminar con un error transitorio cuya política indique cuándo reintentar; preservar cancelación. Evidencia: `test_audit_offline.py:375–392,479–497` y `test_audit_loopback.py:74–108`. Véanse las políticas de los [SDK OpenAI](https://github.com/openai/openai-python#timeouts) y [SDK Anthropic](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python).

**A-04 — NO APROBADO | Política de cuota permanente incongruente con los reintentos.**

- Evidencia: `clients/base.py:93–104,117–124` reconoce `insufficient_quota` solo como código exacto y 402. Con el primero, el resultado fue `quota`, `retryable=False`, después de tres solicitudes simuladas con `max_retries=2`. Cinco códigos documentados devolvieron `rate_limit`, `retryable=True`: `credit_balance_exhausted`, `organization_spend_limit_exceeded`, `project_spend_limit_exceeded`, `api_key_spend_limit_exceeded` y `organization_usage_limit_exceeded`.
- Impacto: solicitudes inútiles, espera adicional y posibilidad de reintentos por capas superiores ante un problema de facturación que requiere intervención. La lógica de normalización actúa después de que el SDK agota su política.
- Remediación: distinguir errores permanentes por `error.code` y tipo del proveedor. Seleccionar una sola política de reintento con control de la respuesta (o mecanismos del SDK que permitan detenerla); evitar duplicación y no reejecutar streams parciales. Probar toda la taxonomía y contabilizar intentos. [Códigos oficiales de OpenAI](https://developers.openai.com/api/docs/guides/error-codes), [rate limits](https://developers.openai.com/api/docs/guides/rate-limits). Evidencia: `test_audit_offline.py:406–424,447–454`.

**A-05 — NO APROBADO | Datos del proveedor sin saneamiento en errores y registros.**

- Evidencia: `clients/base.py:119–131,145–147`: `_short(exc)` conserva hasta 200 caracteres y el logger usa `%r` sobre la excepción completa. Los dos SDK devolvieron y registraron `AUDIT_FAKE_SECRET_MARKER` que figuraba en el mensaje HTTP 400 simulado. `main.py:52,57` imprime los errores.
- Impacto: si el proveedor o proxy devuelve contenido sensible, este puede aparecer en consola, respuesta de cliente y logs. Solo se ensayó una cadena sintética, sin determinar exposición de secretos reales.
- Remediación: emitir mensajes públicos controlados, registrar campos permitidos (proveedor, categoría, status, identificador de solicitud, intentos), aplicar redacción a diagnósticos y usar logging estructurado con acceso y retención definidos. Añadir pruebas con marcadores de secretos y datos personales sintéticos. Evidencia: `test_audit_offline.py:501–510`.

**A-06 — NO APROBADO | Entrega no reproducible desde la revisión de GitHub.**

- Evidencia: `git status --short`, `git ls-tree -r --name-only HEAD`, historial de `origin/master` y consulta remota. `HEAD` y `origin/master` apuntan a `6475518`; solo `README.md` está versionado. La implementación evaluada está localmente sin seguimiento. No se hizo ningún commit ni push durante esta fase.
- Impacto: la entrega por enlace al repositorio y su instalación por terceros fallarían por archivos ausentes.
- Remediación: tras la fase de correcciones, comprobar el diff y el contenido staged, excluir credenciales y entorno, versionar la entrega y verificar un checkout limpio de la revisión a presentar. [Commit remoto](https://github.com/emmanuel-jaime/AI-Engineering/commit/6475518a1bca4e67b5dd2fda1b2fdac4516577cb).

#### 4.2 Hallazgos medios

| ID | Resultado | Hallazgo y evidencia | Impacto y remediación |
|---|---|---|---|
| M-01 | NO APROBADO | El HTTP 408 agotado se devuelve como `bad_request`, `retryable=False`, aunque los SDK reintentan 408 y 409. Los eventos de sobrecarga SSE de ambos se mapean a `unknown`. `base.py:85–129`; pruebas independientes `:280–298,396–402`. | Normalizar 408 como timeout, 409 según causa y sobrecarga por el tipo del evento. Separar estado de HTTP del error lógico del stream. |
| M-02 | NO APROBADO | `main.py:54–60` decide el exit code solo por `response.ok` de `generate`. Prueba con `generate` exitoso y `stream` HTTP 503 devuelve 0. | Un script o CI recibe falso éxito. Usar estado tipado de streaming y marcar error de cualquiera de los dos modos. |
| M-03 | NO APROBADO | `openai_client.py:51` lee `completion.choices[0]` fuera del `try`; HTTP 200 simulado con `choices=[]` genera `IndexError`. | Manejar respuesta sin opciones y errores de parseo controlados, reservar excepciones de entrada/programación y cancelación. Validar payloads anómalos. |
| M-04 | NO APROBADO | `base.py:81–82` comunica el máximo configurado como intentos reales. Con `x-should-retry: false`, ambos hicieron un solo intento y mostraron `tras 2 reintentos`. | Reportar conteo observado mediante metadatos/callbacks disponibles o expresar el límite configurado sin afirmar ejecución. |
| M-05 | CON RESERVAS | `stream()` mezcla texto del modelo y mensajes `[ERROR ...]` en el mismo `AsyncIterator[str]` (`base.py:51–58`, adaptadores). El motivo, uso y `retryable` no están expuestos como campos durante streaming. | El consumidor debe interpretar un prefijo de texto que también podría generar un modelo. Introducir eventos tipados de contenido, error y finalización; mantener un adaptador textual para la CLI. |
| M-06 | CON RESERVAS | Dependencias con mínimos `>=` en `requirements.txt:1–4`, `requirements-dev.txt:1–2` y `pyproject.toml:6–14`; no hay lockfile. Las pruebas importan `httpx2` como dependencia transitiva, `tests/test_clients.py:11`. | La resolución futura puede cambiar la API o las clases de error. Declarar dependencias directas de tests, fijar versiones reproducibles con lock y ejecutar CI con Python 3.12. |
| M-07 | CON RESERVAS | `AsyncLLMManager` no provee semáforo, control de tasa ni presupuesto concurrente. `manager.py:45–62` crea un nuevo cliente en cada llamada. `main.py:36` reutiliza correctamente uno. | En producción definir ciclo de vida por aplicación, concurrencia limitada y comportamiento ante saturación. Prueba de tres solicitudes aprobada; límites de escala NO VERIFICADOS. |
| M-08 | CON RESERVAS | `schemas.py:36–43` acepta un modelo arbitrario y configuración mutable; `openai_client.py:34–40` siempre envía temperatura, `anthropic_client.py:37–50` la omite y agrupa todos los mensajes system. | La interfaz común tiene capacidades diferentes según modelo. Validar compatibilidad de parámetros/modelos, proteger configuración contra asignaciones inválidas y definir orden de instrucciones de sistema. Anthropic no admite prefill en modelos recientes. [Guía de migración de Opus 5.5](https://platform.claude.com/docs/en/models/opus-5-5/migration-guide). |
| M-09 | CON RESERVAS | Las pruebas originales instancian clientes y llaman `asyncio.run` sin cerrarlos (`tests/test_clients.py:117–197`, `tests/test_schemas_and_manager.py:48–64`). El stream simulado original está materializado de antemano. | El 100% de pruebas originales pasa, pero el ciclo de vida real y los errores a mitad de iteración quedan sin cubrir. Usar contextos async y pruebas de streaming incremental, cancelación y controles de tiempo. |

#### 4.3 Hallazgos bajos

| ID | Resultado | Evidencia y propuesta |
|---|---|---|
| B-01 | CON RESERVAS | `README.md:13` atribuye lectura de `.env` al manager; este usa `os.getenv` y la carga se realiza en `main.py:23` y el ejemplo de `README.md:88`. Explicitar que el llamador debe cargar las variables antes de construir el manager. |
| B-02 | CON RESERVAS | `.gitignore:1–4` cubre `.env` y entornos virtuales; `git check-ignore` confirmó `.env`, pero no `.env.local` ni `.env.production`. Si se usan variantes, ignorarlas y conservar `.env.example`. Verificar `.env` y los archivos staged antes de publicar. |
| B-03 | CON RESERVAS | `README.md:10` describe `stream` abstracto como `async def`; `base.py:51–58` lo declara no asíncrono con retorno `AsyncIterator`, forma válida para representar el generador asíncrono. Ajustar redacción. |
| B-04 | CON RESERVAS | `main.py:31–58` realiza operaciones síncronas de consola (incluido `flush=True`) y `load_dotenv` dentro de `main`; `base.py:131` emite logs síncronos. Es razonable para una demo CLI, y debe acotarse la afirmación sobre ausencia de bloqueo al I/O de los SDK. |

### 5. Resultados detallados de pruebas

#### 5.1 Suite original

Comando ejecutado desde la raíz con el entorno existente:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -vv
```

Resultado inicial **30/30 APROBADO** en 5,41 s. La repetición con trazado de líneas produjo 30/30 en 8,75 s. [Salida de la repetición y medición](resultados-originales.txt).

Las 17 instancias de `test_clients.py` cubren respuesta normal (dos), streaming (dos), negativa de Anthropic (una), cinco categorías de error en ambos proveedores (diez), reintento 429 de OpenAI (una) y cuota histórica de OpenAI (una). Las 13 de `test_schemas_and_manager.py` cubren límites y selección/configuración del proveedor. Las pruebas ejercitan la capa de deserialización y el manejo de excepciones de los SDK reales con respuestas HTTP simuladas.

Medición independiente aproximada con `sys.settrace` y las líneas ejecutables detectadas por el módulo estándar `trace` de Python, excluyendo la línea artificial cero. Se incluye `main.py`. No se evaluó cobertura de ramas.

| Módulo | Ejecutadas / consideradas | Aproximación |
|---|---:|---:|
| `schemas.py` | 52 / 53 | 98,1% |
| `manager.py` | 34 / 34 | 100,0% |
| `main.py` | 0 / 47 | 0,0% |
| `clients/__init__.py` | 4 / 4 | 100,0% |
| `clients/base.py` | 83 / 88 | 94,3% |
| `clients/openai_client.py` | 60 / 62 | 96,8% |
| `clients/anthropic_client.py` | 68 / 70 | 97,1% |
| **Total** | **301 / 358** | **84,1%** |

**Calidad de cobertura CON RESERVAS.** La ejecución de líneas es alta en la biblioteca, pero este indicador incluye código de definición y no verifica todas las ramas o combinaciones de respuesta. El CLI no se cubre en la suite original. La auditoría detectó fallos en líneas que sí fueron ejecutadas, como la validación del manager y la clasificación genérica de errores. Herramienta reproducible en [measure_original_lines.py](measure_original_lines.py).

#### 5.2 Pruebas de aceptación adicionales (sin APIs de pago)

| Grupo | Aprobados / total | Resultado | Observación |
|---|---:|---|---|
| Concurrencia y cancelación de `generate` | 4/4 | APROBADO | Tres llamadas simultáneas y cancelación propagada. |
| Recuperación, backoff/jitter, `Retry-After`, cancelación de espera | 20/20 | APROBADO | Ambos SDK reintentan como se esperaba. Demoras inspeccionadas sin dormir. |
| Timeout previo al stream | 2/2 | APROBADO | Timeout propagado al transporte y error normalizado. |
| Error a mitad del stream | 4/6 | CON RESERVAS | Timeout y red se normalizan; los eventos de sobrecarga resultan `unknown`. |
| `aclose` temprano y cancelación durante stream | 3/4 | CON RESERVAS | Fallo en cierre temprano OpenAI. |
| EOF truncado | 0/2 | NO APROBADO | Ninguno marca el resultado parcial. |
| Negativas en generación y streaming de OpenAI | 1/3 | CON RESERVAS | Anthropic aprobado en generación; dos casos OpenAI fallan. |
| Respuesta OpenAI con `choices=[]` | 0/1 | NO APROBADO | `IndexError`. |
| Configuración de robustez inválida | 0/10 | NO APROBADO | Valores aceptados o excepción de SDK sin normalizar. |
| HTTP 402/408 | 2/4 | CON RESERVAS | 402 aprobado, 408 mal clasificado. |
| Cuota permanente y códigos de facturación OpenAI | 0/6 | NO APROBADO | Intentos inútiles y cinco categorías sin reconocer. |
| Exactitud de cantidad de reintentos | 0/2 | NO APROBADO | Un intento observado, mensaje de dos reintentos. |
| Override individual y payload del modelo por defecto | 2/2 | APROBADO | Modelos y parámetros serializados correctamente en mocks. |
| `Retry-After` largo de Anthropic | 0/1 | NO APROBADO | Espera programada 3.600 s; criterio de prueba de máximo 120 s elegido para producción. |
| Saneamiento de mensajes y logs | 0/2 | NO APROBADO | Marcador sintético visible. |
| Exit status CLI con error en stream | 0/1 | NO APROBADO | Exit code 0. |
| **Total** | **38/70** | **NO APROBADO** | 32 fallos de criterios de aceptación. |

Comando y evidencia completa (el exit code 1 es esperado en la revisión actual):

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -vv --tb=short audit/RUN-001/test_audit_offline.py
```

[Pruebas independientes](test_audit_offline.py) · [Salida completa](resultados-offline.txt).

#### 5.3 Transporte real en loopback

| Proveedor | Experimento | Configurado | Observado | Resultado |
|---|---|---:|---:|---|
| OpenAI | Servidor demora la respuesta | 0,20 s | 0,367 s, `timeout` | APROBADO |
| Anthropic | Servidor demora la respuesta | 0,20 s | 0,215 s, `timeout` | APROBADO |
| OpenAI | SSE activo con pausas de 0,07 s | 0,25 s | 0,561 s, stream completo | APROBADO para timeout de lectura, NO APROBADO como deadline total |
| Anthropic | SSE activo con pausas de 0,07 s | 0,25 s | 0,541 s, stream completo | APROBADO para timeout de lectura, NO APROBADO como deadline total |

Los tiempos de pared incluyen inicialización del transporte y procesamiento; la prueba verifica la categoría de timeout y el límite operativo amplio de la ejecución. El resultado demuestra semántica de inactividad de lectura, y no valida tiempos de respuesta de modelos reales.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -v -s --tb=short audit/RUN-001/test_audit_loopback.py
```

[Pruebas loopback](test_audit_loopback.py) · [Salida de los cuatro casos](resultados-loopback.txt).

### 6. Compatibilidad, instalación y documentación

| Comprobación | Resultado | Evidencia |
|---|---|---|
| Python 3.12 y dependencias en entorno existente | APROBADO | Python 3.12.14, importaciones, suite y `uv pip check` positivos. |
| Resolución e instalación desde cero | NO VERIFICADO | La auditoría usó `.venv` preexistente, sin instalar dependencias. El entorno usa `uv` y no tiene módulo `pip`; el README indica crear un venv convencional con Python 3.12. |
| Reproducibilidad con versiones exactas | CON RESERVAS | Requisitos de mínimos sin lockfile; se registró [freeze](entorno.txt) del entorno auditado para reproducir versiones. |
| Compatibilidad OpenAI | APROBADO | `gpt-4o-mini` figura en el catálogo y Chat Completions admite `max_completion_tokens`; la firma instalada y el payload simulado funcionan. [Modelo](https://developers.openai.com/api/docs/models/gpt-4o-mini), [API Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create). |
| Compatibilidad Anthropic | APROBADO | El SDK instalado usa el header API `2026-10-21`; en esa versión se eliminan parámetros de muestreo como `temperature`. Opus 5.5 y Haiku 5.5 están documentados. [Messages API](https://platform.claude.com/docs/en/build-with-claude/working-with-messages), [Opus 5.5](https://platform.claude.com/docs/en/models/opus-5-5/overview), [Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview). |
| Uso real, disponibilidad y permisos de modelos | NO VERIFICADO | Los modelos documentados y la aceptación local del SDK no prueban acceso de una cuenta o clave específica. |
| Seguridad de secretos estáticos | APROBADO | `.env` ignorado, ejemplos ficticios, búsqueda de patrones de claves en archivos del proyecto sin coincidencias. No se inspeccionaron secretos del entorno. |
| Vulnerabilidades de dependencias y seguridad integral | NO VERIFICADO | Comprobación de coherencia del entorno realizada, sin análisis de CVE ni pruebas de penetración. |

#### 6.1 Afirmaciones del README contrastadas con evidencia

| Afirmación / referencia | Dictamen | Observación |
|---|---|---|
| Interfaz unificada para ambos proveedores, normal y streaming (`README.md:3,9–15`) | APROBADO | Suite original y pruebas independientes confirman las operaciones en simulación. |
| El manager lee `.env` (`:13`) | CON RESERVAS | Manager lee variables de entorno; la CLI y el ejemplo llaman a `load_dotenv` explícitamente. |
| Parámetros validados con Pydantic al crear el cliente (`:49–54`) | CON RESERVAS | Campos de `ModelConfig` validados; `max_retries` y `timeout` usan conversión de tipo sin restricciones de valor. |
| Las claves no se suben porque `.env` está ignorado (`:54`) | CON RESERVAS | El archivo `.env` sí está ignorado; esto no cubre variantes ni otros archivos. |
| Ningún error de API o red corta el programa (`:106`) | NO APROBADO | Manejo de excepciones del SDK correcto en casos comunes. Un payload 200 anómalo de OpenAI levanta `IndexError`. |
| Reintentos con backoff exponencial y respeto a `retry-after` (`:108`) | CON RESERVAS | Comprobado para ambos SDK con esperas cortas; difieren en límites de espera y no discriminan automáticamente toda la cuota permanente. |
| `generate` y `stream` expresan negativas y errores controlados (`:109–113`) | NO APROBADO | Negativa OpenAI ignorada y fallos de integridad de SSE; errores después de 429 normalizados parcialmente. |
| Configuración inválida genera `ConfigurationError` y CLI sin traceback (`:115`) | NO APROBADO | OpenAI `max_retries=-1` lanza `ValueError` desde el constructor y escapa del `try` del manager. |
| Roles desconocidos o contenido vacío producen `ValidationError` (`:116`) | APROBADO | Prueba original verifica ambos; caso especial de lista vacía devuelve `ValueError`. |
| Tests sin red, SDK real, parseo JSON y SSE (`:124–131`) | APROBADO | Se inspeccionó el transporte `MockTransport` y se ejecutaron 30 pruebas originales exitosas. El caso de negativa original corresponde solo a Anthropic y el de cuota solo a OpenAI. |
| Sin bloqueo del event loop (`:135`) | CON RESERVAS | Concurrencia y cancelación demostradas en los escenarios I/O; consola, logging y dotenv pueden realizar trabajo síncrono. |
| Diferencia de mensajes system y temperatura (`:136–137`) | APROBADO | Los payloads y documentación de la versión Anthropic lo confirman para la conversación de prueba. |
| `max_completion_tokens` para OpenAI (`:138`) | APROBADO | Firma instalada y documentación oficial de Chat Completions coinciden. |
| Agregar proveedor mediante subclase y registro (`:139`) | CON RESERVAS | Existe registro y clase abstracta. La clasificación base asume una jerarquía de excepciones semejante y la clase debe exponer los metadatos requeridos. Adición de un tercer SDK NO VERIFICADA. |
| Salida ilustrativa del CLI (`:63–77`) | NO VERIFICADO | La salida se presenta expresamente como ilustrativa. No se midieron esos tiempos ni se obtuvieron respuestas de proveedores reales en esta auditoría. |

### 7. Propuesta de remediación y criterios de cierre

| Prioridad | Acción | Criterio de aceptación |
|---|---|---|
| P0 | Corregir integridad del stream (A-01), cierre explícito (A-02) y manejo de respuestas anómalas (M-03). | Las negativas, EOF incompleto y `choices=[]` producen error controlado; cierre inmediato al `aclose`, sin perder propagación de cancelación. |
| P0 | Consolidar clasificación de errores y política de reintentos (A-03/A-04, M-01, M-04). | Timeouts positivos y finitos; presupuesto global; 408, 409 y sobrecarga normalizados; cuota permanente sin nuevos intentos; conteo real; backoff/jitter sin duplicación. |
| P0 | Redactar mensajes de error y logging (A-05). | Marcadores sintéticos de secretos ausentes de mensajes y logs, con diagnóstico mínimo estructurado. |
| P1 | Separar eventos tipados de streaming, corregir exit status y preservar el uso actual por CLI (M-02/M-05). | Estado final consultable por programa; código de salida distinto de cero si falla cualquier modo. |
| P1 | Incorporar regresiones de los hallazgos y requisitos determinísticos (M-06/M-09). | Suite original y casos de aceptación pertinentes pasan; instalación limpia reproducida; trazabilidad de versiones y cobertura de ramas de rutas de error. |
| P1 | Definir ciclo de vida y presupuesto de concurrencia (M-07/M-08). | Pruebas de carga local, saturación, cancelación y cierre concurrente; parámetros acordes al modelo. |
| P1 | Actualizar README, verificar archivos incluidos y publicar revisión de entrega (A-06, B-01 a B-04). | Un tercero puede clonar e instalar la revisión identificada; comportamiento documentado coincide con pruebas. |
| P2 | Ejecutar una integración remota mínima de ambos proveedores bajo autorización y presupuesto explícitos. | Evidencia del modelo, generación y SSE real, estado de error y cierre, con métricas no sensibles. |

### 8. Calificación técnica

Ponderación propia de la auditoría, enfocada en el objetivo técnico del cliente. La consigna académica se deja fuera del cálculo por falta de evidencia. El puntaje no es una calificación oficial de Coderhouse.

| Dimensión | Peso | Nota / 10 | Resultado |
|---|---:|---:|---|
| Arquitectura y abstracción | 15% | 8,5 | APROBADO |
| Asincronía y concurrencia | 10% | 8,0 | CON RESERVAS |
| Timeouts, cancelación y recursos | 15% | 5,5 | CON RESERVAS |
| Reintentos, backoff y jitter | 10% | 7,0 | CON RESERVAS |
| Clasificación y normalización de errores | 15% | 5,5 | CON RESERVAS |
| Seguridad y credenciales | 10% | 6,5 | CON RESERVAS |
| Compatibilidad SDK y modelos | 10% | 8,0 | CON RESERVAS |
| Calidad, cobertura y reproducibilidad de pruebas | 10% | 7,0 | CON RESERVAS |
| Documentación e instalación | 5% | 6,0 | CON RESERVAS |
| **Total ponderado** | **100%** | **6,875 → 6,9** | **CON RESERVAS** |

La arquitectura y los SDK utilizados son apropiados para el alcance declarado. La nota incorpora las garantías insuficientes de terminación, errores asimétricos, configuración de robustez y reproducibilidad de la entrega. El código puede funcionar como demostración controlada, con resultados positivos reproducibles en escenarios simulados y locales.

### 9. Dictamen académico

**CON RESERVAS (provisional respecto al objetivo descrito por el proyecto).** Hay evidencia funcional de una biblioteca asíncrona con dos proveedores, abstracción común, modelos Pydantic, selección configurable, generación normal, streaming, tratamiento de errores básicos, reintentos y pruebas. Estos elementos constituyen una base razonable para una pre-entrega.

**Cumplimiento de la consigna oficial: NO VERIFICADO.** No se dispuso del enunciado y la rúbrica originales. No es posible determinar qué fallos detectados son obligatorios para la evaluación de Coderhouse. Para una presentación por enlace al repositorio, el estado remoto actual es **NO APROBADO**, pues falta la implementación en la revisión publicada. Se requiere incorporar el enunciado y contrastar criterio por criterio en una evaluación posterior.

### 10. Dictamen de preparación para producción

**NO APROBADO.** Los hallazgos A-01 a A-05 impiden garantizar resultados completos, liberación temprana de recursos, presupuesto temporal, tratamiento de facturación y saneamiento de errores. La publicación de una revisión reproducible (A-06), una prueba de instalación desde cero y una integración remota autorizada son condiciones adicionales de verificación.

La siguiente puerta de aceptación requiere corregir los hallazgos altos, ejecutar las regresiones de los casos fallidos, verificar cierre y cancelación con transporte real local, y demostrar funcionamiento documentado de los dos proveedores configurados cuando se autorice una integración real. La ausencia de hallazgos críticos confirmados no modifica este dictamen.

### Anexos y trazabilidad

- [Pruebas de aceptación offline](test_audit_offline.py)
- [Pruebas de transporte HTTP local](test_audit_loopback.py)
- [Medición de líneas de la suite original](measure_original_lines.py)
- [Resultados de suite original](resultados-originales.txt)
- [Resultados de pruebas offline](resultados-offline.txt)
- [Resultados de transporte loopback](resultados-loopback.txt)
- [Versiones del entorno](entorno.txt)
- [Huellas SHA-256 iniciales/finales](integridad.json)

**Estado de cierre de RUN-001 — APROBADO.** Se completó la auditoría y se documentaron los criterios de aceptación de las correcciones.
