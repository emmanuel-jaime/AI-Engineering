# Remediación focalizada del Unified Async LLM Client

Actuá como responsable de implementación del repositorio `emmanuel-jaime/AI-Engineering`. La prioridad es mejorar la preentrega 1 de Coderhouse. Implementá las cuatro correcciones confirmadas en RUN-003.

## Punto de partida

1. Revisá `git status --short --branch` y el commit actual. La revisión auditada es `cc9386f2ef7421e403915040a1140372141d6315`. Si tu copia avanzó, revisá el diff pertinente y conservá los cambios que ya estén hechos.
2. Leé las secciones 5, 7 y 9 de `audit/RUN-003/INFORME.md` y revisá `audit/RUN-003/test_independiente.py`. Si tu copia proviene de GitHub, podés necesitar los archivos locales de RUN-003.

## Cambios requeridos

1. **N-01 · Alta · Límite de espera de reintentos.** Hacé efectivo el tope documentado de 60 segundos para cualquier indicación de espera que acepten los SDK instalados de OpenAI y Anthropic. Si el proveedor indica una espera superior al límite, devolvé el error controlado sin reintentar. Preservá el backoff del SDK cuando no haya una indicación válida, el límite de intentos, la cancelación y el tratamiento de cuota permanente. Mantené una sola política de reintentos.
2. **N-02 · Media · Streaming vacío de Anthropic.** Si el stream termina antes de que el SDK pueda ensamblar un mensaje, devolvé un `StreamError` de respuesta incompleta o inválida. Conservá el cierre del stream y la propagación de la cancelación.
3. **N-03 · Media · Saneamiento de identificadores de solicitud.** Aplicá el mismo filtro antes de incluir el identificador tanto en el error estructurado como en el registro. Conservá los identificadores válidos y omití los valores con aspecto de credencial. Usá exclusivamente datos ficticios en las pruebas.
4. **N-04 · Media · Respuesta OpenAI con mensaje nulo.** Tratá una elección sin mensaje utilizable como `invalid_response` y devolvé el `LLMResponse` de error mediante el contrato existente.

## Alcance

Preservá los contratos públicos, el streaming incremental y la demo de `main.py` en los dos modos. Actualizá el README solo si cambia alguna instrucción de uso o garantía observable. CI, lockfile, deadline interno, control de concurrencia integrado y metadatos de streaming quedan fuera de esta intervención. Trabajá con las dependencias existentes y Python 3.12. Ejecutá las pruebas con transportes simulados o HTTP local. Dejame los cambios para revisar antes de publicar y mantené las credenciales fuera del diff y de las salidas.

## Verificación y entrega

Desde la raíz, con el intérprete del entorno virtual, ejecutá las dos suites:

```powershell
python -B -m pytest -p no:cacheprovider -q tests audit/RUN-001/test_audit_offline.py audit/RUN-001/test_audit_loopback.py
python -B -m pytest -p no:cacheprovider -q audit/RUN-003/test_independiente.py
```

Objetivo de cierre **183/183 pruebas publicadas y 16/16 comprobaciones independientes**. Conservá las aserciones existentes. Si alguna verificación falla o falta evidencia, informá el resultado exacto y qué queda pendiente.

Entregá el resumen de los cambios por hallazgo, los archivos modificados, los comandos ejecutados y sus resultados. Dejá la validación de cierre a Codex para conservar una revisión independiente.
