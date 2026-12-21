# Validación de cierre de la remediación RUN-003

Actuá como validador independiente del repositorio `emmanuel-jaime/AI-Engineering` (Pre-entrega 1 de Coderhouse, *Unified Async LLM Client*). Claude implementó la remediación de los cuatro defectos confirmados en RUN-003 (N-01 a N-04). Tu tarea es decidir, con evidencia reproducible, si esa remediación cierra los hallazgos y si la revisión está lista para commit y publicación.

Tratá las afirmaciones de este prompt y del resumen de Claude como declaraciones a contrastar, no como hechos. No modifiques el código fuente, las pruebas existentes ni las evidencias de RUN-001 a RUN-003. Guardá todos tus artefactos en `audit/RUN-004/`. No hagas commit ni push: eso queda para el responsable del repositorio.

## Punto de partida

1. La base es el commit `cc9386f2ef7421e403915040a1140372141d6315`. La remediación **no está commiteada**: evaluá el árbol de trabajo local, no GitHub.
2. Corré `git status --short --branch` y `git diff cc9386f --stat`. Lo esperado es:
   - modificados: `README.md`, `clients/base.py`, `clients/anthropic_client.py`, `clients/openai_client.py`;
   - nuevos: `tests/test_regressions_run003.py` y los artefactos de `audit/RUN-003/`.
   Si encontrás otro cambio, informalo antes de seguir.
3. Leé las secciones 5, 6, 7 y 9 de `audit/RUN-003/INFORME.md`, el pedido de remediación `audit/RUN-003/PROMPT-CLAUDE.md` y `audit/RUN-003/test_independiente.py`.

## Qué validar

### 1. Cada hallazgo, por separado

Para cada uno, leé el diff, reproducí el caso original de RUN-003 e intentá romper la corrección con casos propios.

**N-01 · Alta · Tope de 60 s de `Retry-After`.**
`_retry_guard` ya no aplica una precedencia única. `_retry_after_candidates` (`clients/base.py`) junta todas las interpretaciones posibles de las cabeceras: `retry-after-ms`, `retry-after` en segundos y `retry-after` como fecha HTTP (solo si no es un número). El guard corta los reintentos (`x-should-retry: false`) si la mayor supera 60 s.

El motivo declarado: durante la revisión se comprobó que los SDK instalados no coinciden en la precedencia. `openai` 3.74.1 (`_base_client.py`, `_retry_hint`) descarta un `retry-after-ms` atípico y pasa a `retry-after`. Atípico incluye `1_000`, dígitos Unicode, un subdesborde negativo como `-1e-400` o `inf` cuando está acompañado de `retry-after`. `anthropic` 2.23.0 (`_parse_retry_after_header`) usa los milisegundos siempre que se puedan convertir a número. La primera versión de la corrección dejaba pasar esperas de 90 s en OpenAI con `retry-after-ms: 1_000`, `１０００` o `-1e-400` junto a `retry-after: 90`.

Validá en particular:
- **El argumento de completitud.** Toda espera que cualquiera de los dos SDK programe sale de una de esas tres lecturas y no la supera. Por lo tanto, si un SDK fuera a esperar más de 60 s, el guard ve un candidato mayor a 60 y corta. Contrastalo leyendo el código instalado de los dos SDK: overflow a `inf`, centinela `MAX_RETRY_AFTER_DELAY + 1`, `planned_delay`, ajuste de año RFC 850 en OpenAI, tope de 4.294.967 s en Anthropic. Buscá contraejemplos midiendo la espera programada real de `_calculate_retry_timeout`, no solo el valor del helper.
- **Que se preserve:** el backoff del SDK sin indicación válida (ausente, NaN, negativo, texto), el límite de intentos, la cancelación, el corte por cuota permanente y una sola política de reintentos.
- **El costo aceptado.** Con cabeceras contradictorias, el guard puede cortar donde un SDK habría reintentado. Ejemplo: `ms: 1_000` + `ra: 90`, donde Anthropic esperaría 1 s. Con cabeceras coherentes (`ms: 500` + `ra: 1`) no debe cortar. Dictaminá si ese costo es aceptable y si el README lo describe con exactitud.
- **El reporte.** `LLMError.retry_after` informa la mayor espera finita y positiva.

**N-02 · Media · Stream vacío de Anthropic.**
`get_final_message()` se envuelve en `except AssertionError`, que es el `assert` del SDK cuando no hubo `message_start`. En ese caso se emite `StreamError(incomplete, retryable=True)`. Verificá el cierre de la respuesta HTTP, la propagación de la cancelación, el comportamiento con `python -O` (el SDK devuelve `None`) y el caso de eventos de contenido anteriores a `message_start`. Dictaminá si capturar `AssertionError` es razonable o enmascara errores legítimos.

**N-03 · Media · Request ID con forma de credencial.**
`_sanitize_request_id` combina `_SAFE_ID` con una regex de prefijos y palabras de credencial (`sk-`, `ghp_`, `AKIA`, `xox*-`, `token`, `secret`, etc.). Se aplica al construir el `LLMError` y otra vez en `_log`. Verificá que no salga en el error ni en el log ningún marcador ficticio con forma de credencial, que los IDs válidos de los dos proveedores (`req_...`) se conserven y que no haya falsos positivos probables. **Usá solo datos ficticios.**

**N-04 · Media · OpenAI con `message: null`.**
Una elección sin mensaje devuelve `LLMResponse` con error `invalid_response`. Hay un caso vecino que **se dejó fuera de alcance a propósito**: `message` presente con `content: null`, sin `refusal` y con `finish_reason: "stop"` devuelve éxito con texto vacío. Dictaminá si debe ser parte de N-04 o si es una mejora opcional.

### 2. Regresión

Desde la raíz, en PowerShell, con el intérprete del entorno virtual (Python 3.12):

```powershell
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py --ignore=tests/test_regressions_run003.py
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q audit/RUN-003/test_independiente.py
```

| Suite | Resultado declarado |
|---|---|
| Pruebas publicadas originales | 183/183 |
| Publicadas + regresiones de RUN-003 (83 casos nuevos) | 266/266 |
| Comprobaciones independientes de RUN-003 | 16/16 |

El criterio de RUN-003 (sección 9) era **199/199** entre las 183 publicadas y las 16 independientes.

Confirmá además que:
- `git diff cc9386f -- tests audit/RUN-001 audit/RUN-002` está vacío, es decir, que no se tocó ninguna aserción existente;
- las regresiones nuevas de N-01 fallan contra `clients/base.py` de `cc9386f` y pasan con el actual. Hacelo en una copia aparte, sin alterar el árbol de trabajo;
- si te parece necesario, la instalación limpia desde una copia del árbol de trabajo funciona.

### 3. Coherencia

- **README.** Las garantías de reintentos y de request ID deben coincidir con el comportamiento observado, sin promesas de más.
- **Contratos públicos.** Verificá que se conservan `generate()`, `stream()`, `StreamError` y `LLMError`, y el streaming incremental.
- **Demo.** `main.py` debe funcionar en los dos modos con transporte simulado.
- **Seguridad.** El diff, las pruebas y tus salidas no deben contener credenciales reales, rutas personales ni datos del entorno. Reemplazá la ruta local del proyecto por `<repo>` en las evidencias.

## Restricciones

- No uses las API remotas de pago. Trabajá solo con transportes simulados (`httpx2.MockTransport`) o HTTP local, con claves ficticias.
- No agregues dependencias. CI, lockfile transitivo, deadline interno, semáforo integrado y metadatos de streaming quedan fuera de alcance, como en RUN-003.
- Si una verificación falla o no se puede ejecutar, informá el resultado exacto y qué queda pendiente. No lo des por aprobado.

## Entregable: `audit/RUN-004/INFORME.md`

Con la misma estructura y escala de dictámenes de RUN-003 (**APROBADO / CON RESERVAS / NO APROBADO**):

1. **Resumen ejecutivo** y tabla de datos: fecha, revisión base, estado del árbol evaluado, calificación y dictámenes.
2. **Matriz N-01 a N-04.** Dictamen, evidencia con `archivo:línea`, casos propios intentados y su resultado.
3. **Estado actualizado de los hallazgos originales que dependían de N-01 a N-04:** A-01, A-03, A-05 y M-03. Indicá si pasan a **RESUELTO**.
4. **Regresión.** Comandos exactos, totales y salidas guardadas en `audit/RUN-004/`.
5. **Defectos nuevos**, si los hay, con severidad, reproducción mínima y remediación propuesta.
6. **Calificación técnica** con la misma ponderación de RUN-001 y RUN-003, comparada contra el 7,9/10 de RUN-003.
7. **Recomendación de cierre.** Si la revisión está lista para commit y publicación como cierre de la Pre-entrega 1 o, si no, qué cambios mínimos faltan.

Guardá también tus pruebas adversariales como script reproducible (por ejemplo `audit/RUN-004/test_cierre.py`) junto con sus resultados.
