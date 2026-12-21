# RUN-003 — Unified Async LLM Client

## Validación independiente de regresión

| Datos | Resultado |
|---|---|
| Fecha | 19 de diciembre de 2026 |
| Proyecto | `emmanuel-jaime/AI-Engineering` — Pre-entrega 1 |
| Revisión de remediación solicitada | `078a0571679fc65309459e2cbd9b9cf3ad3785bf` |
| Revisión publicada y evaluada | `cc9386f2ef7421e403915040a1140372141d6315` |
| Calificación técnica | **7,9/10** (RUN-001, 6,9/10) |
| Dictamen técnico | **CON RESERVAS** |
| Cumplimiento académico según la consigna aportada | **VERIFICADO CON RESERVAS TÉCNICAS** |
| Integración con proveedores remotos | **NO VERIFICADO** |
| Preparación para producción | **NO APROBADO** |
| Recomendación | **Remediación adicional focalizada en cuatro defectos confirmados** |

### 1. Resumen ejecutivo

RUN-002 produjo una mejora material y reproducible. Las **183 pruebas publicadas aprobaron** en un entorno Python 3.12 recién creado y una copia limpia del commit publicado. Los 70 casos independientes de RUN-001, incluidos sus 32 fallos originales, obtuvieron 70/70. Se comprobó además el cierre de conexiones TCP en consumo parcial para los dos adaptadores. El repositorio ya contiene la implementación, las pruebas y los informes, y se verificó que la anonimización conservó exactamente el contenido técnico de las tres evidencias modificadas.

La revisión individual de los 19 hallazgos arroja **11 resueltos, 6 parcialmente resueltos, 1 abierto y 1 diferido justificado**. Las correcciones de los casos originales de negativa, truncamiento parcial, cuota, cierre y saneamiento de mensajes del cuerpo HTTP pasan las pruebas. La validación independiente detectó cuatro defectos adicionales o residuales, agrupados en nueve fallos de una suite dirigida de 16 casos. El más importante invalida la garantía documentada de limitar `Retry-After` a 60 segundos. También se identificaron casos concretos de respuesta vacía o malformada con excepción sin normalizar y una cabecera de identificación que permite repetir un marcador sintético de credencial en el error y el log.

Se recomienda corregir únicamente esos cuatro defectos y ejecutar sus regresiones. Las características productivas diferidas por RUN-002 pueden mantenerse fuera de una entrega académica cuyo alcance oficial sigue sin verificarse.

### 2. Fase 1 — Integridad, anonimización y versionado

Se leyeron íntegramente los informes [RUN-001](../RUN-001/INFORME.md) y [RUN-002](../RUN-002/INFORME.md), las pruebas y salidas pertinentes. Los estados de RUN-002 se trataron como declaraciones a contrastar, mediante comprobaciones de los objetos Git, la consulta de GitHub y la reejecución independiente.

| Comprobación | Dictamen | Evidencia |
|---|---|---|
| Existencia de `078a057` | APROBADO | Objeto local disponible; 37 archivos en el árbol. |
| Commit anonimizado | APROBADO | `cc9386f` sustituye `078a057`. Ambos tienen como único padre `6475518`. El primero fue reemplazado en el historial, de modo que `078a057` no es ancestro de `cc9386f`. |
| Sincronización local/GitHub | APROBADO | `HEAD`, `origin/master` y el commit más reciente consultado en la API de GitHub son `cc9386f2ef7421e403915040a1140372141d6315`. La rama remota consultada es `master`. La [comparación de GitHub](https://github.com/emmanuel-jaime/AI-Engineering/compare/cc9386f2ef7421e403915040a1140372141d6315...master) volvió a confirmar la coincidencia, con cero commits de diferencia. |
| Disponibilidad del commit anterior en el remoto | APROBADO dentro del alcance consultado | GitHub respondió HTTP 404 al consultar un archivo mediante el SHA completo `078a057`. No se observó esa revisión en el historial remoto accesible. |
| Identidad del código publicado | APROBADO | El blob de `clients/base.py` en `master` de GitHub es `730e227ea36bdda0b02e7993443326f3895cd886`, idéntico al objeto local. 33 de 37 archivos son idénticos entre `078a057` y `cc9386f`. |
| Integridad de evidencias anonimizadas | APROBADO | Las tres salidas RUN-001 coinciden byte a byte después de sustituir la ruta local del proyecto por `<repo>`. Conservan 18, 760 y 57 líneas respectivamente. |
| Cambios en informe RUN-002 | APROBADO | Exactamente dos líneas nuevas, `INFORME.md:168–169`, que documentan rutas locales y finales de línea. Sin supresión de conclusiones, pruebas o métricas. |
| Patrones de secretos publicados | APROBADO (escaneo heurístico) | 37 archivos de `cc9386f` y el árbol de su padre inspeccionados. Sin patrones de claves OpenAI/Anthropic, GitHub, AWS, claves privadas, tokens bearer literales ni rutas de perfil personal. Un correo de ejemplo en una prueba sintética. |
| Correos de metadatos Git | APROBADO | Autor y committer de las dos revisiones en historial publicado usan correos `noreply`. Se verificó sin imprimir sus valores. |
| Exclusión de configuración sensible | APROBADO | `git check-ignore` confirma `.env`, `.env.local` y `.env.production`; `.env.example` está versionado. |
| Integridad del trabajo auditado | APROBADO | `git diff --exit-code HEAD --` exitoso. Solo se añadieron artefactos en `audit/RUN-003/`, sin commit ni push. |

Los cambios exactos entre revisiones son los tres `audit/RUN-001/resultados-{originales,offline,loopback}.txt` y `audit/RUN-002/INFORME.md`. Las seis apariciones de rutas personales estaban en el objeto local antiguo. El escaneo por patrones tiene alcance heurístico. No se inspeccionaron valores de credenciales del entorno. Todas las pruebas de proveedores emplearon claves ficticias y transporte controlado.

Referencias: [commit publicado](https://github.com/emmanuel-jaime/AI-Engineering/commit/cc9386f2ef7421e403915040a1140372141d6315), [verificación programática](verificar_integridad.py) y [salida de integridad](integridad.txt).

### 3. Fase 2 — Matriz de los 19 hallazgos originales

La matriz conserva las severidades de RUN-001. Un hallazgo queda parcialmente resuelto si se verificó una corrección y subsiste una limitación. A-03 queda abierto por el incumplimiento reproducible del límite de espera. M-07 queda diferido por la justificación documentada en la sección 6.

| ID | Severidad | Estado declarado por RUN-002 | Dictamen RUN-003 | Evidencia independiente y conclusión |
|---|---|---|---|---|
| A-01 | Alta | Corregido | **PARCIALMENTE RESUELTO** | 8/8 `test_a01_*` y casos originales de negativas/EOF parcial pasan. `openai_client.py:64–69,83–101` maneja negativa, filtro y señal final. `anthropic_client.py:80–93` detecta ausencia de motivo final. El nuevo caso HTTP 200 SSE sin eventos produce `AssertionError` en Anthropic, véase N-02. |
| A-02 | Alta | Corregido | **RESUELTO** | `openai_client.py:80–92` usa el contexto async del SDK. Los 4 casos de `test_a02_*`, casos de cancelación y `aclose` de RUN-001 y 2 pruebas nuevas de cierre TCP antes de cerrar el cliente pasan. Se exige al llamador el patrón `aclosing` al interrumpir voluntariamente la iteración (`README.md:134–145`). |
| A-03 | Alta | Parcial (deadline del llamador) | **ABIERTO** | Opciones validadas `schemas.py:47–53`, `manager.py:58–68`; 32/32 `test_a03_*` y el `Retry-After:3600` original pasan. El presupuesto total externo queda justificado. Sin embargo, formatos de cabecera que aceptan los SDK eluden el tope de 60 s (`base.py:253–266,303–324`), reproducido en cinco casos nuevos. N-01. |
| A-04 | Alta | Corregido | **RESUELTO** | `base.py:35–44,151–163,253–266` clasifica siete identificadores permanentes y evita los reintentos de 429 mediante el hook HTTP; los seis códigos OpenAI, HTTP 402 Anthropic y dos límites transitorios en `test_a04_*` (9/9), más seis casos auditados de cuota de RUN-001, pasan. |
| A-05 | Alta | Corregido (logs propios) | **PARCIALMENTE RESUELTO** | Mensajes propios y logging estructurado en `base.py:129–217`; 12/12 `test_a05_*` y dos casos del marcador original pasan. Dos pruebas nuevas demuestran que una cabecera `request-id`/`x-request-id` con formato de clave puede entrar intacta a `.error.request_id` y el log. N-03. Se conserva el diagnóstico con identificadores válidos. |
| A-06 | Alta | Corregido localmente, push pendiente | **RESUELTO** | GitHub ya contiene `cc9386f`, con todos los módulos, configuración y pruebas. Entorno limpio instalado desde `git archive HEAD`, 183 pruebas exitosas. Se cerró la salvedad del remoto. |
| M-01 | Media | Corregido | **RESUELTO** | 408/409 reintentables y SSE de sobrecarga sin status 200, `base.py:132–179`; 6/6 `test_m01_*`, casos originales de 402/408 y SSE reproducidos. |
| M-02 | Media | Corregido | **RESUELTO** | `main.py:54–64` exige éxito de ambos modos. `test_m02_*` 2/2 y caso de CLI de RUN-001 pasan. |
| M-03 | Media | Corregido | **PARCIALMENTE RESUELTO** | `openai_client.py:52–62` controla `choices=[]`; el caso original y `test_m03_*` pasan. Nueva respuesta con `choices[0].message=null` provoca `AttributeError` en línea 65; N-04. |
| M-04 | Media | Corregido | **RESUELTO** | `base.py:139–140,294–300` lee `x-stainless-retry-count`. 4/4 `test_m04_*` confirman cero reintentos con veto del servidor y dos después de tres intentos; dos casos originales también pasan. |
| M-05 | Media | Parcial | **PARCIALMENTE RESUELTO** | `schemas.py:92–105`, `main.py:56–60` hacen distinguible `StreamError` y exponen `LLMError`. La interfaz textual permanece compatible. No se exponen uso ni `finish_reason` estructurados en stream. Diferimiento proporcionado al alcance. |
| M-06 | Media | Parcial | **PARCIALMENTE RESUELTO** | `requirements.txt` y `requirements-dev.txt` fijan dependencias directas, incluyen `httpx2`; `pyproject.toml:6–15` usa rangos acotados. Instalación nueva, 24/24 compatibles y mismos 24 números de versión que RUN-001. Sin lock transitivo ni CI, que se mantienen como mejoras productivas. |
| M-07 | Media | Diferido | **DIFERIDO JUSTIFICADO** | `manager.py:30–31`, `README.md:168` explican reutilización, cierre y semáforo del llamador. Dos casos concurrentes de tres solicitudes pasan. El cliente carece de límite incorporado, pero ese mecanismo requiere carga y arquitectura de despliegue conocidas. Diferimiento justificado. |
| M-08 | Media | Parcial | **PARCIALMENTE RESUELTO** | `schemas.py:36–44` es inmutable, `test_m08_*` aprobado. `anthropic_client.py:35–49` agrupa system en orden y `README.md:164–167` explica limitaciones. Validar toda capacidad por modelo sin catálogo acordado sigue siendo mejora opcional. Los overrides probados pasan. |
| M-09 | Media | Corregido | **RESUELTO** | 79/79 regresiones, 70/70 offline y 4/4 loopback demuestran cobertura de los ciclos de vida ampliada. Dos nuevas pruebas TCP confirman cierre. Los fixtures históricos de `test_clients.py` conservan su ciclo de vida anterior (varios clientes no se cierran explícitamente), mientras la suite nueva usa `async with`. |
| B-01 | Baja | Corregido | **RESUELTO** | `manager.py:15–19`, `README.md:13,90–92` describen quién carga `.env`; `main.py:22–26` lo ejecuta. |
| B-02 | Baja | Corregido | **RESUELTO** | `.gitignore:2–4` ignora variantes y permite ejemplo; comprobado con `git check-ignore` y árboles Git. |
| B-03 | Baja | Corregido | **RESUELTO** | `README.md:10`, `base.py:90–99` describen el método como generador asíncrono. |
| B-04 | Baja | Corregido | **RESUELTO** | `README.md:163` acota la afirmación al I/O de red y reconoce consola, logging y dotenv síncronos. Concurrencia simulada y cancelación reproducidas. |

**Total 19 hallazgos** — 11 resueltos, 6 parcialmente resueltos, 1 abierto y 1 diferido justificado. Entre los seis altos, A-02, A-04 y A-06 quedan resueltos. A-01 y A-05 tienen salvedades técnicas confirmadas, y A-03 incumple la garantía de acotación de espera que introdujo RUN-002.

#### Dos salvedades explícitas del cierre RUN-002

| Salvedad | Validación |
|---|---|
| A-03 — timeout total delegado al llamador | **CON RESERVAS** respecto del deadline interno. `asyncio.timeout` con `aclosing` es un patrón válido y 2/2 `test_a03_caller_deadline_*` demuestran propagación y cierre. En loopback, un stream con actividad periódica supera el timeout de lectura, por diseño. El límite de 60 s de `Retry-After`, garantía separada que sí documenta la implementación, falla en N-01; corregirlo no requiere añadir un nuevo deadline interno. |
| A-06 — publicación pendiente | **APROBADO**. Revisión completa en GitHub, sincronizada y anonimizada. Se creó desde esa revisión un entorno limpio e instalable. |

### 4. Fase 3 — Regresión reproducible

#### 4.1 Instalación limpia

Se creó una copia mediante `git archive` de `cc9386f` en un directorio temporal y un entorno virtual nuevo sin heredar paquetes del `.venv` del proyecto. Se utilizó el intérprete Python 3.12.14 y `uv pip install --offline -r requirements-dev.txt` desde la caché local. El acceso inicial a la caché quedó bloqueado por el sandbox; tras la autorización requerida se instaló correctamente. `uv pip check` comprobó 24 paquetes compatibles y el inventario coincidió exactamente con las 24 versiones de RUN-001. No se descargaron paquetes de un índice público durante esta instalación. La resolución desde PyPI sin caché y en otra máquina sigue NO VERIFICADA.

| Comprobación | Evidencia | Estado |
|---|---|---|
| Instalación limpia de la revisión versionada | 24 paquetes instalados desde caché | APROBADO |
| Coherencia del grafo de dependencias | `All installed packages are compatible` | APROBADO |
| Versiones resueltas frente a RUN-001 | 0 diferencias | APROBADO |
| Instalación con descarga en máquina independiente | Sin prueba de red a PyPI | NO VERIFICADO |

[Transcripción de instalación](instalacion-limpia.txt) · [Inventario limpio](entorno-limpio.txt).

#### 4.2 Reejecución de las suites publicadas

| Suite | RUN-001 | Declarado RUN-002 | Ejecutado RUN-003 | Dictamen |
|---|---:|---:|---:|---|
| Pruebas originales versionadas (fixture corregido) | 30/30 | 30/30 | **30/30** | APROBADO |
| Regresiones RUN-002 | — | 79/79 | **79/79** | APROBADO |
| Aceptación RUN-001 sin red | 38/70 | 70/70 | **70/70** | APROBADO |
| Aceptación RUN-001 HTTP en loopback | 4/4 | 4/4 | **4/4** | APROBADO |
| **Total de la revisión publicada** | **72/104** | **183/183** | **183/183** | **APROBADO** |

Tiempo de ejecución conjunta en entorno limpio, 14,99 s. Comando desde la copia archivada, usando el intérprete del entorno recién instalado:

```powershell
python -B -m pytest -p no:cacheprovider -vv --tb=short tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py
```

Los tests de mocks trabajan con los SDK instalados y verifican serialización, respuestas, eventos SSE, errores y reintentos sin solicitudes a OpenAI o Anthropic. Los casos TCP contactan exclusivamente al servidor local controlado. [Salida conjunta de 183 casos](resultados-regresion.txt).

#### 4.3 Verificación literal de las pruebas RUN-001

Se verificaron las huellas históricas de ambos archivos de tests. `tests/test_schemas_and_manager.py` coincide con la SHA-256 inicial de RUN-001 considerando finales de línea. Al revertir solo el fixture `openai_stream` de `tests/test_clients.py`, el archivo reconstruido coincide también con su SHA-256. Por tanto, no hubo cambios en otras aserciones ni fixtures de la suite original.

Se ejecutaron los 30 tests históricos reconstruidos en la copia temporal. Resultado **29/30**, con una única diferencia intencional. `test_openai_stream_yields_chunks_in_order` original emitía `[DONE]` sin `finish_reason`. Ahora se añade `StreamError(incomplete)` y la concatenación de texto falla frente al antiguo resultado esperado. OpenAI documenta el motivo final de cada elección como señal que el consumidor debe esperar. La suite corregida contiene el chunk terminal y una regresión separada exige reportar ausencia de `finish_reason`.

**Dictamen APROBADO** para la corrección intencional del fixture. Se conserva explícitamente la evidencia de la diferencia histórica. [Salida original literal](resultados-originales-literales.txt), [referencia oficial de streaming de OpenAI](https://developers.openai.com/api/docs/guides/streaming-responses), [estructura de eventos](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events/).

#### 4.4 Pruebas dirigidas nuevas de RUN-003

Los casos se restringieron a A-01, A-02, A-03, A-05 y M-03, debido a cambios de parser, ciclo de vida, guard de reintentos y normalización. No se repitió una auditoría de arquitectura o capacidades no modificadas. Las esperas programadas se interceptaron (sin dormir 90 s o días). El transporte real se limitó por una guarda a `127.0.0.1`.

| Casos | Resultado | Observación |
|---|---|---|
| HTTP-date estándar futuro de aproximadamente 90 s | 2/2 APROBADO | Ambos proveedores retornan el error tras un solo intento. |
| HTTP-date alternativo `asctime` futuro | 0/2 NO APROBADO | Ambos programan aproximadamente 90 s y un segundo intento pese al cap de 60 s. |
| Anthropic con `Retry-After: inf` y `1e309` | 0/2 NO APROBADO | Espera de 4.294.967 s programada en ambos casos. |
| OpenAI fallback de `retry-after-ms: -1` a `retry-after: 90` | 0/1 NO APROBADO | Se programan 90 s. |
| Cuerpo SSE HTTP 200 completamente vacío | 1/2 CON RESERVAS | OpenAI entrega un `StreamError`; Anthropic propaga `AssertionError`. |
| Request ID con forma de clave ficticia | 0/2 NO APROBADO | El marcador sintético figura tanto en `.error` serializado como en el log del proyecto de ambos proveedores. |
| Request ID válido | 2/2 APROBADO | Identidad de diagnóstico conservada y error 400 correctamente clasificado. |
| OpenAI HTTP 200 con `message=null` | 0/1 NO APROBADO | `AttributeError` fuera del bloque de captura. |
| `aclose` temprano con conexión TCP local | 2/2 APROBADO | Servidor observa cierre de la conexión antes del cierre del cliente. |
| **Total** | **7/16 CON RESERVAS** | 9 fallos, agrupados en cuatro defectos. |

Comando (copiando únicamente el archivo independiente a la copia temporal):

```powershell
python -B -m pytest -p no:cacheprovider -v -s --tb=short audit/RUN-003/test_independiente.py
```

[Pruebas RUN-003](test_independiente.py) · [Resultado íntegro](resultados-independientes.txt). Las 183 pruebas publicadas, las 30 literales históricas y estas 16 comprobaciones se informan por separado porque hay casos repetidos entre las suites y criterios deliberadamente distintos.

### 5. Defectos nuevos o residuales confirmados

No se observó exposición de credenciales reales, consumo de tokens ni un incidente de producción. Los desencadenantes son respuestas sintéticas concretas de proveedor, proxy o transporte y unidades de prueba reproducibles. Se clasifican cuatro defectos, uno alto y tres medios. No hay hallazgos críticos confirmados.

#### N-01 — Alta · NO APROBADO · El guard de `Retry-After` permite superar su límite

`clients/base.py:253–266` baja el encabezado `x-should-retry` a `false` solo si `_parse_retry_after` devuelve un número finito positivo superior a 60. En `:303–324` un `asctime` devuelve una fecha sin zona y su resta con la fecha UTC produce `TypeError`, que se traduce a `None`. Los SDK interpretan esa misma fecha como UTC. Un valor no finito positivo se descarta antes de bloquearlo, pero Anthropic lo acepta como demora positiva y aplica su límite de plataforma de 4.294.967 s. OpenAI puede descartar una cabecera de milisegundos negativa y usar el valor de segundos siguiente, mientras el guard no contempla ese fallback.

| Caso | Intento de reintento / demora observada |
|---|---|
| OpenAI, `asctime` | 2 solicitudes, ~89,72 s programados |
| Anthropic, `asctime` | 2 solicitudes, ~89,97 s programados |
| Anthropic, `inf` y `1e309` | 4.294.967 s programados por caso (aprox. 49,7 días) |
| OpenAI, milisegundos negativos con fallback a 90 s | 90,0 s programados |

La espera se sustituyó por un await de prueba. La fecha HTTP alternativa sigue siendo un formato que los receptores de HTTP deben interpretar según RFC 9110. El cap normal funciona para `Retry-After: 3600` y el formato estándar, pero las reglas de parseo de la nueva guarda divergen de las del SDK. [RFC 9110, secciones 5.6.7 y 10.2.3](https://www.rfc-editor.org/rfc/rfc9110.html), SDK instalados `anthropic/_base_client.py:979–1037` y `openai/_base_client.py:1022–1118`.

**Remediación focalizada** — unificar o hacer conservador el tratamiento de todas las señales `Retry-After` que soportan los SDK; ante valores inválidos/no finitos, evitar que el SDK adopte una demora fuera del presupuesto. Conservar el backoff nativo ante ausencia de señal válida, el límite de intentos y la cancelación. Los cinco tests nuevos deben aprobar sin introducir otra capa de reintentos. Un deadline global incorporado es una decisión separada de producción.

#### N-02 — Media · CON RESERVAS · SSE vacío de Anthropic escapa como excepción

`clients/anthropic_client.py:80–87` llama `get_final_message()` después de agotar el iterador. Un HTTP 200 SSE sin `message_start` reproduce `AssertionError` del SDK (versión 2.23.0, `anthropic/lib/streaming/_messages.py:272`), fuera del `except anthropic.AnthropicError`. OpenAI sí devuelve `StreamError(incomplete)` en este caso. La especificación de Anthropic describe un `message_start` inicial y un `message_stop` final; su ausencia por EOF temprano es precisamente el caso anómalo que debe controlarse. [Eventos de streaming Anthropic](https://platform.claude.com/docs/en/build-with-claude/streaming).

**Remediación** — identificar ausencia de snapshot o excepción de respuesta incompleta en el punto de ensamblaje y producir `StreamError(incomplete/invalid_response)`, manteniendo cierre y propagación de cancelación. `test_independiente.py:136–144`. Se trata de una ruta residual del manejo de streaming, no se ha demostrado que RUN-002 la haya introducido.

#### N-03 — Media · CON RESERVAS · Un request ID con forma de credencial puede exponerse

`clients/base.py:52,207,214–217,327–329` comprueba solo longitud y caracteres alfanuméricos, guion o guion bajo. Una cabecera de identificación que contiene una cadena sintética con prefijo `sk-` cumple esa expresión regular. El marcador se devuelve en `LLMError.model_dump_json()` y se registra en `clients.base` para ambos proveedores. El cuerpo HTTP de la prueba tiene una categoría 400 coherente, sin el marcador. Los identificadores válidos de diagnóstico pasan la prueba positiva.

**Remediación** — omitir o redactar identificadores con formato reconocible de credencial, aplicar validación acorde a los formatos de ID documentados para cada SDK y limitar la información que sale del cliente. Conservar identificadores de solicitud válidos. `test_independiente.py:147–174`. El riesgo se reproduce en el campo añadido por RUN-002; el resultado no acredita que un proveedor haya devuelto una clave real.

#### N-04 — Media · CON RESERVAS · Respuesta 200 OpenAI con elección anómala

`clients/openai_client.py:60–65` controla ausencia de elecciones pero accede a `choice.message.content` sin confirmar que existe un mensaje. Se inyectó `choices=[{"index":0,"finish_reason":"stop","message":null}]` dentro de un JSON de éxito. El SDK instalado permitió el payload anómalo y el cliente lanzó `AttributeError` sin devolver `LLMResponse`. Este escenario es una extensión concreta del hallazgo original M-03, cuyo caso `choices=[]` ya pasa.

**Remediación** — comprobar el mensaje/estructura utilizables antes de leerlos, normalizar la respuesta anómala como `invalid_response` y no enmascarar errores del llamador o cancelación. `test_independiente.py:176–186`.

### 6. Evaluación de los diferimientos

| ID | Salvedad restante | Evaluación independiente y alcance de cierre |
|---|---|---|
| A-03 | Deadline interno | **CON RESERVAS**. El patrón externo se ejecutó y funciona. No se exige añadir un deadline al cliente para el objetivo académico reportado; sí corregir N-01, que contradice su límite anunciado. En producción debe acordarse un presupuesto general y quedar efectivamente aplicado. |
| A-05 | Logging de SDK en DEBUG | **CON RESERVAS**. Los tests verifican saneamiento de logs propios. Los logs de terceros dependen de la configuración de la aplicación y el CLI establece ERROR. Una política de producción es pertinente. El defecto confirmado N-03 afecta al logger propio, por lo que se debe resolver ahora. |
| A-06 | Push pendiente | **APROBADO**. Diferimiento cerrado por `cc9386f`. |
| M-05 | Metadatos de terminación y uso en streaming | **CON RESERVAS**. `StreamError` resuelve la ambigüedad de errores conservando `AsyncIterator[str]`. Metadatos de finalización y uso requieren una extensión de interfaz; no bloquean la demostración académica. |
| M-06 | Lock transitivo y CI | **CON RESERVAS**. Instalación desde caché nueva y 24 versiones idénticas verificadas. Lock y CI son prácticas deseables para versiones futuras/despliegue; no hay evidencia de obligatoriedad en la consigna oficial. |
| M-07 | Semáforo/backpressure integrados | **CON RESERVAS**. La concurrencia demostrada funciona y el README documenta el patrón de aplicación. Dimensionamiento y límites son decisiones de carga productiva. Diferimiento justificado. |
| M-08 | Tabla de capacidades por modelo | **CON RESERVAS**. Rango local e inmutabilidad correctos; compatibilidad variable documentada. Se necesita una matriz de modelos acordada para validar estáticamente cada capacidad. No se demanda para esta remediación. |
| Integración remota | Acceso y respuestas efectivas | **NO VERIFICADO**. Restricción expresa de no consumir APIs pagas. Se probaron SDK y transporte local. |

Las evidencias registran los tiempos de las suites. El tiempo total y los tokens del agente no se pudieron medir. Se realizaron cero llamadas a las API de los proveedores.

### 7. Fase 4 — Cumplimiento académico

Se cotejó la revisión `cc9386f` con «Pre-entrega 1: Cliente de LLM robusto y asíncrono», el enunciado de Coderhouse aportado por el estudiante en el archivo de texto adjunto. El dictamen es **VERIFICADO CON RESERVAS TÉCNICAS**. El cotejo se limita a los requisitos escritos y no asigna una nota oficial de Coderhouse.

| Requisito de la consigna | Verificación y evidencia |
|---|---|
| Repositorio de GitHub con Python 3.12 y OpenAI, Anthropic, Pydantic y python-dotenv | Verificado. Revisión publicada en `master`, requisitos en `requirements.txt` e instalación limpia en Python 3.12.14 con caché local. |
| `ChatMessage(role, content)` y `ModelConfig` con temperatura de 0 a 2 y `max_tokens > 0` | Verificado en `schemas.py:12–18,36–44` y las pruebas de esquemas. |
| Interfaz abstracta e intercambiable y SDK oficiales asíncronos | Verificado en `clients/base.py:55,84–100` y ambos adaptadores. La declaración abstracta de `stream` usa `def` con retorno `AsyncIterator[str]`; ambas implementaciones usan `async def` con `yield` y se consumen directamente con `async for`. |
| Selección por `LLM_PROVIDER` desde `.env` | Verificado en el flujo del CLI. `main.py:22–26` carga el archivo y `manager.py:40–48` resuelve el proveedor desde el entorno. El README documenta el mismo flujo para consumidores de la biblioteca. |
| Streaming incremental de fragmentos de texto | Verificado en `clients/openai_client.py:80–92` y `clients/anthropic_client.py:80–83`, con pruebas simuladas y HTTP local. |
| Errores controlados de red, límite de tasa, credencial inválida y cuota | Verificado para los escenarios probados. `tests/test_clients.py:151–195` y las regresiones cubren estos casos. El dictamen conserva reservas por la espera excesiva de N-01 y las excepciones sin normalizar de N-02 y N-04 ante respuestas anómalas. |
| `main.py` con «¿Qué es la entropía?» en modo normal y streaming | Verificado por inspección de `main.py:19–64` y pruebas de CLI con transporte controlado. La ejecución contra las API reales sigue sin verificar. |
| `README.md` con instalación, ejecución y variables, más `.env.example` | Verificado en los archivos publicados. El enlace al repositorio es el entregable académico y el README concentra las instrucciones de uso. |

La consigna no exige CI, lockfile transitivo, un deadline interno, semáforo integrado, catálogo de capacidades por modelo, metadatos de consumo en streaming ni un informe aparte. Para la pre-entrega, se mantiene la recomendación de remediar N-01 a N-04 y validar la regresión. Si se requiere una demostración contra proveedores reales, queda pendiente una ejecución autorizada del CLI.


### 8. Calificación técnica

Se conserva la ponderación de RUN-001 para comparación. La nota refleja evidencia de funcionamiento, correcciones reproducidas, instalación, publicación y garantías parciales; no se obtiene como porcentaje bruto de tests, pues los casos nuevos se orientaron a detectar fallos concretos.

| Dimensión | Peso | RUN-001 /10 | RUN-003 /10 | Justificación |
|---|---:|---:|---:|---|
| Arquitectura y abstracción | 15% | 8,5 | 8,5 | Se conserva contrato y añade error tipado compatible. |
| Asincronía y concurrencia | 10% | 8,0 | 8,5 | Concurrencia y cancelación conservadas, cliente reutilizable. |
| Timeouts, cancelación y recursos | 15% | 5,5 | 7,0 | Configuración válida y TCP liberado; N-01 limita garantía temporal. |
| Reintentos, backoff y jitter | 10% | 7,0 | 7,5 | Política única y cuota permanente, salvo bypass del parser. |
| Normalización de errores | 15% | 5,5 | 7,5 | 408/409, cuota, negativas y SSE reparados; dos respuestas anómalas pendientes. |
| Seguridad y credenciales | 10% | 6,5 | 7,5 | Saneamiento del cuerpo, exclusiones, anonimización; N-03. |
| Compatibilidad SDK y modelos | 10% | 8,0 | 8,0 | Mismas versiones verificadas, integración remota pendiente. |
| Pruebas y reproducibilidad | 10% | 7,0 | 8,5 | 183/183 publicadas, instalación limpia, nuevas pruebas focalizadas. |
| Documentación e instalación | 5% | 6,0 | 8,5 | README mejorado, revisión publicada, versiones reproducibles desde caché. |
| **Ponderado** | **100%** | **6,875 → 6,9** | **7,875 → 7,9** | **CON RESERVAS** |

### 9. Dictámenes y recomendación de cierre

| Dimensión | Dictamen |
|---|---|
| Integridad de código y evidencias publicadas | **APROBADO** |
| Regresión respecto de los escenarios originales previstos | **APROBADO** (183/183 en la versión publicada, con fixture OpenAI corregido de forma justificada) |
| Validación técnica integral RUN-003 | **CON RESERVAS** |
| Cumplimiento académico según la consigna aportada | **VERIFICADO CON RESERVAS TÉCNICAS** |
| Integración local SDK + HTTP/SSE | **APROBADO** dentro de los casos de transporte y simulación ejecutados |
| Integración real con proveedores | **NO VERIFICADO** |
| Preparación para producción | **NO APROBADO** |

**Recomendación de remediación adicional estrictamente acotada.** Prioridad inmediata a N-01 por la garantía documentada y al riesgo de espera extrema. Resolver N-02/N-04 para preservar la promesa de respuesta de error controlado en la entrada anómala de los SDK. Resolver N-03 para evitar exposición de identificadores con forma de credencial. Son defectos de contratos ya existentes, no nuevas funcionalidades. Luego ejecutar de nuevo las 183 pruebas publicadas y 16 independientes de RUN-003, incluida la confirmación de cierre TCP. Se espera 199/199 para esos dos conjuntos; el fixture RUN-001 literal conservará su diferencia intencionada documentada.

El cotejo de la consigna está registrado en la sección 7. Las mejoras diferidas justificadas en la sección 6 quedan para una futura evaluación de producción. La integración remota permanece pendiente de autorización y presupuesto.

### Anexos reproducibles

- [Verificación de integridad y reconstrucción del fixture histórico](verificar_integridad.py)
- [Evidencia de integridad](integridad.txt)
- [Instalación limpia](instalacion-limpia.txt) y [versiones instaladas](entorno-limpio.txt)
- [183 pruebas de la revisión publicada](resultados-regresion.txt)
- [30 casos literales RUN-001 reconstruidos](resultados-originales-literales.txt)
- [Pruebas independientes RUN-003](test_independiente.py) y [sus resultados](resultados-independientes.txt)

**Cierre de la ejecución RUN-003: APROBADO.** La auditoría se completó sobre la revisión publicada sin modificar el código fuente ni utilizar las API remotas de pago. Los defectos pendientes y los criterios de aceptación de su remediación quedan registrados.
