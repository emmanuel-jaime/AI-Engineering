# RUN-004 — Unified Async LLM Client

## Validación independiente de la remediación

| Dato | Resultado |
|---|---|
| Fecha | 20 de diciembre de 2026 |
| Proyecto | Pre-entrega 1 de Coderhouse · `emmanuel-jaime/AI-Engineering` |
| Revisión base | `cc9386f2ef7421e403915040a1140372141d6315` |
| Revisión evaluada | Árbol de trabajo local en `master`, con los cuatro cambios versionados pendientes y `tests/test_regressions_run003.py` sin seguimiento |
| Entorno | Python 3.12.14, OpenAI 3.74.1, Anthropic 2.23.0, httpx2 2.18.1 |
| Calificación técnica | **8,4/10** frente a **7,9/10** en RUN-003 |
| Dictamen técnico | **CON RESERVAS** |
| Cumplimiento de la consigna | **CON RESERVAS**. Los componentes exigidos están presentes y las pruebas de la demo pasan con transporte simulado. |
| Integración local | **APROBADO** para los escenarios simulados y de HTTP local observados |
| Integración real con proveedores | **NO VERIFICADO** |
| Preparación para producción | **NO APROBADO** |
| Publicación como cierre de la remediación | **NO APROBADO** |

### 1. Resumen ejecutivo

La remediación supera el objetivo original de RUN-003 de **199/199** entre las pruebas publicadas y las comprobaciones independientes de esa auditoría. Además, pasan las **83 regresiones** nuevas de Claude. Se reproduce el cierre de N-02 y N-04. N-01 y N-03 avanzan, pero conservan reservas verificadas en **5 de las 14 comprobaciones adicionales de RUN-004**. Esos cinco fallos corresponden a tres defectos descritos en la sección 5. El peor resultado temporal, una espera de 90 segundos, se observó con el reloj simulado en 2070.

El estado inicial coincide con el pedido. Había cambios en `README.md`, `clients/base.py`, `clients/anthropic_client.py` y `clients/openai_client.py`. Los nuevos archivos previos a la auditoría eran la suite de regresión y los artefactos de RUN-003. El diff de pruebas existentes y evidencias RUN-001/RUN-002 está vacío y `git diff --check` termina con código cero. El escaneo heurístico de la remediación, las pruebas nuevas y las evidencias no encontró patrones de credenciales reales ni rutas de perfiles. Se registraron los hashes de los cinco archivos evaluados sin leer el archivo `.env`. [Evidencia de integridad](integridad-run004.txt).

### 2. Matriz de los cuatro defectos

| ID | Dictamen | Evidencia y conclusión |
|---|---|---|
| **N-01** · Alta | **CON RESERVAS** | `clients/base.py:256–271,308–356`. Pasan las cinco reproducciones de demora excesiva de RUN-003 y los controles originales con fecha estándar. Las 46 regresiones nuevas de N-01 pasan, incluidas fechas HTTP, indicaciones inválidas, conflictos, desbordes y el límite exacto. RUN-004 confirma cancelación en plena espera con ambos SDK y constata dos reservas: con una señal infinita y otra finita se pierde el valor informativo finito, y el cálculo de fechas de año abreviado diverge en el calendario futuro simulado. |
| **N-02** · Media | **APROBADO** | `clients/anthropic_client.py:74–100`. El SSE vacío produce un `StreamError(incomplete, retryable=True)`. Se comprobó cierre del cuerpo, propagación de cancelación y retorno controlado en ejecución optimizada. Los casos propios con inicio o delta de contenido antes de `message_start` terminan con error controlado y respuesta cerrada, también con `python -O`. |
| **N-03** · Media | **CON RESERVAS** | `clients/base.py:205–220,360–376`. Los marcadores ficticios de los casos originales y de la nueva suite quedan fuera del error y del log del proyecto. Los IDs habituales `req_…` de control se conservan. El filtro por subcadenas también descarta en ambos proveedores un ID opaco sintético bien formado con coincidencia accidental. El defecto residual afecta diagnóstico. |
| **N-04** · Media | **APROBADO** | `clients/openai_client.py:48–69`. La elección con `message: null` devuelve `LLMResponse` con `invalid_response` en las dos suites que reproducen el fallo original. El caso vecino con objeto mensaje presente, `content: null` y sin negativa mantiene el comportamiento previo de éxito con texto vacío. Queda como decisión de contrato opcional, fuera de N-04. |

#### Compatibilidad del límite de espera

- OpenAI calcula la espera en `openai/_base_client.py:1139–1158`. La señal numérica procede de las dos cabeceras y la única ruta adicional interpreta la fecha HTTP. El centinela de desborde es 121 segundos y el SDK lo usa para denegar el reintento. El hook de la aplicación también corta ante el infinito positivo. `planned_delay` conserva para observadores la espera calculada y **no la sustituye** durante el reintento (`openai/_base_client.py:1179–1198)).
- Anthropic lee primero milisegundos, luego segundos o fecha, y acota toda espera positiva a 4.294.967 segundos (`anthropic/_base_client.py:979–1036`). El máximo conservador de la aplicación cubre esas lecturas bajo el mismo calendario y el backoff nativo queda acotado a 8 segundos. La cancelación, el límite de intentos y el corte por cuota se preservan en las pruebas. Solo el SDK programa las esperas.
- El argumento de completitud del cambio requiere que ambas capas interpreten igual una fecha. OpenAI ajusta el año abreviado con una ventana móvil (`openai/_base_client.py:1096–1116`), mientras el cliente usa la interpretación fija de la biblioteca estándar. La prueba de RUN-004 registra la salida de `_calculate_retry_timeout` y la contrasta con lo recibido por la espera asíncrona. La comparación del año 2026 pasa y la de 2070 devuelve 90 segundos. No se durmió esa espera en la prueba.
- El costo de tomar la mayor señal contradictoria es aceptable para el presupuesto de espera de esta pre-entrega. Los casos de señales coherentes muestran que el SDK vuelve a intentar con su demora esperada. `README.md:114` describe el criterio conservador, pero su garantía universal necesita el ajuste de calendario o un alcance explícito. `README.md:122` describe la omisión de IDs con forma de credencial y omite el posible descarte de IDs válidos por coincidencias del filtro.

#### Manejo del SDK de streaming

La captura de `AssertionError` está localizada en `get_final_message()`, después de consumir `text_stream`. Es razonable con la versión instalada. El método del SDK termina en una comprobación de snapshot y devuelve `None` con optimización si falta ese snapshot (`anthropic/lib/streaming/_messages.py:267–273`). El bloque no captura errores del iterador ni cancelaciones. En esta versión los eventos previos al inicio pueden entregarse al consumidor antes de terminar en `StreamError`. Un delta de texto conserva el fragmento recibido y el error final, conforme al contrato incremental actual.

### 3. Hallazgos originales afectados

| ID | Estado actualizado | Motivo |
|---|---|---|
| A-01 | **RESUELTO** | Se cubren negativa, EOF parcial y SSE vacío, con señal de error controlada y cierre. |
| A-03 | **PARCIALMENTE RESUELTO** | Casos originales y demoras probadas con calendario de 2026 corregidos. Persiste una divergencia en fecha futura simulada y falta el valor finito informativo en una combinación de señales. El presupuesto externo sigue como diferimiento justificado. |
| A-05 | **PARCIALMENTE RESUELTO** | La redacción en error y logging pasa con marcadores sintéticos. Sigue pendiente preservar IDs opacos plausibles que contienen coincidencias accidentales. La validación de los logs se limita al logger del proyecto. |
| M-03 | **RESUELTO** | Las elecciones vacías y con mensaje nulo devuelven el error esperado. |

### 4. Regresión reproducible

| Suite | Resultado | Evidencia |
|---|---:|---|
| Pruebas de la revisión publicada | **183/183** | [publicadas.txt](publicadas.txt) |
| Publicadas más regresiones nuevas de Claude | **266/266** | [regresion.txt](regresion.txt) |
| Independientes de RUN-003 | **16/16** | [independientes-run003.txt](independientes-run003.txt) |
| Regresiones N-01 sobre copia base | **23 pasan, 23 fallan** | [comparacion-base.txt](comparacion-base.txt) |
| Las mismas regresiones N-01 sobre el árbol local | **46/46** | [comparacion-base.txt](comparacion-base.txt) |
| Independientes nuevos RUN-004 | **9/14** | [cierre.txt](cierre.txt) |
| SSE vacío y cierre con `python -O` | **3/3** | [anthropic-optimizado.txt](anthropic-optimizado.txt) |
| Eventos antes del inicio con `python -O` | **2/2** | [anthropic-orden-optimizado.txt](anthropic-orden-optimizado.txt) |

Las suites se superponen. Los controles de RUN-004 usan `MockTransport` y bloquean el transporte HTTP real. Los casos TCP de las suites previas usan únicamente loopback. La demo de `main.py` se ejecutó con el SDK de OpenAI y configuración simulada, comprobando la pregunta de la consigna, dos operaciones HTTP simuladas, salida normal e incremental, y código de salida cero. Los contratos de `generate()`, `stream()`, `StreamError` y `LLMError` se preservan. El comparador extrae la revisión base completa a una copia temporal, superpone únicamente la suite nueva y usa el mismo intérprete en ambas ejecuciones. Se reutilizó el entorno comprobado porque el diff no cambia dependencias. No se repitió una instalación limpia.

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py --ignore=tests/test_regressions_run003.py
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q audit/RUN-003/test_independiente.py
.venv/Scripts/python.exe -B audit/RUN-004/comparar_base.py
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q --tb=short audit/RUN-004/test_cierre.py
.venv/Scripts/python.exe -O -B -m pytest -p no:cacheprovider -q tests/test_regressions_run003.py -k "empty_sse_body_is_incomplete_stream_error or anthropic_empty_stream_closes_response"
.venv/Scripts/python.exe -O -B -m pytest -p no:cacheprovider -q --tb=short audit/RUN-004/test_cierre.py -k anthropic_content_before_start
```

### 5. Defectos residuales confirmados

| ID | Severidad | Reproducción local y resultado | Remediación mínima |
|---|---|---|---|
| R-01 | Media | `test_maximum_finite_hint_is_reported_with_nonfinite_candidate`. Las señales no finita y finita combinadas cortan el reintento en ambos SDK, pero `retry_after` es `None` en vez de la mayor finita positiva. | Seleccionar por separado el máximo que activa el guard y el máximo finito positivo que se devuelve en el error. |
| R-02 | Baja en el horizonte de la pre-entrega | `test_rfc850_century_uses_sdk_calendar`. Con reloj simulado en 2070, la espera efectiva calculada es 90 s. El control equivalente en 2026 pasa. | Alinear el cálculo de año abreviado con el de OpenAI o resolver la discrepancia de forma conservadora. Conservar la prueba con reloj fijo. |
| R-03 | Baja | `test_opaque_request_id_is_preserved`. Dos adaptadores omiten un valor sintético con prefijo de solicitud válido y coincidencia incidental con una palabra del filtro. | Aplicar reglas de formato y delimitación a patrones de credenciales. Conservar las pruebas de omisión de credenciales ficticias y agregar controles de IDs opacos. Si el filtrado conservador se mantiene por decisión del proyecto, describir el descarte de IDs válidos en el README. |

### 6. Calificación técnica

| Dimensión | Peso | RUN-003 | RUN-004 | Fundamento |
|---|---:|---:|---:|---|
| Arquitectura y abstracción | 15% | 8,5 | 8,5 | Contratos intactos. |
| Asincronía y concurrencia | 10% | 8,5 | 8,5 | Concurrencia y streaming sin regresiones. |
| Timeouts, cancelación y recursos | 15% | 7,0 | 8,0 | Cierre ante EOF y cancelación, con reserva de calendario. |
| Reintentos, backoff y jitter | 10% | 7,5 | 8,0 | Política única y recuperación de los casos originales. |
| Normalización de errores | 15% | 7,5 | 8,5 | Respuestas vacías y nulas controladas. |
| Seguridad y credenciales | 10% | 7,5 | 8,5 | Redacción comprobada y pérdida parcial de diagnóstico. |
| Compatibilidad SDK y modelos | 10% | 8,0 | 8,0 | Versiones instaladas verificadas y ejecución remota pendiente. |
| Pruebas y reproducibilidad | 10% | 8,5 | 9,0 | 83 regresiones nuevas y comparación con la base. |
| Documentación e instalación | 5% | 8,5 | 8,5 | Guía de uso vigente con reservas de precisión en el README. |
| **Ponderado** | **100%** | **7,875 → 7,9** | **8,375 → 8,4** | **CON RESERVAS** |

### 7. Recomendación de cierre

La revisión es apta para revisión del responsable del repositorio. Antes del commit y la publicación como cierre de la pre-entrega, conviene resolver R-01 a R-03 y volver a ejecutar los cinco controles fallidos y la regresión general. El alcance académico se mantiene en los requisitos de la consigna y la integración remota queda pendiente.

Los artefactos se guardaron en `audit/RUN-004/`. La validación se realizó sin modificar la implementación, las pruebas existentes ni las evidencias de RUN-001 a RUN-003. Hubo cero llamadas a APIs pagas.
