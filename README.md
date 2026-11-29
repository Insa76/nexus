# NEXUS V1 — Corrección consolidada del resultado cognitivo (R2)

## Importante
Este paquete **reemplaza** al paquete `NEXUS_V1_COGNITIVE_RESULT_OPERATION_FIX` anterior. No vuelvas a aplicar el paquete anterior.

## Causa de la regresión
La primera entrega reemplazó `engine.py` con una versión base anterior a la corrección de fidelidad conversacional que ya estaba integrada. Esa versión había perdido el enrutamiento de `conversation.respond` hacia el circuito conversacional, por lo que la prueba `test_engine_preserves_explicit_output_instruction_after_greeting` terminaba en `NEXUS decidió no ejecutar la acción solicitada`.

## Corrección consolidada
Se parte de la versión de `engine.py` del paquete `NEXUS_V1_CONVERSATION_INTENT` (2045 líneas), que conserva el manejo de `conversation.respond` y la lógica conversacional previa, y se modifica únicamente el argumento del resumen cognitivo para enviar el identificador cualificado:

`capability.operation` — por ejemplo, `processes.list` en lugar de `list`.

No se modifican resolvers, scope, permisos, persistencia ni operaciones de escritura.

## Archivos
Copiar `overlay/` sobre la raíz del repositorio `C:\Users\cdi40\Desktop\nexus` y aceptar reemplazo:
- `packages/engine/src/engine/engine.py`
- `packages/engine/tests/test_cognitive_capability_invocation.py`
- `packages/engine/tests/test_engine_cognitive_capability_summary_context.py`

No copiar este README sobre el README principal. No hay scripts, commits ni push.

## Validación aislada
En reconstrucción de fuente se ejecutaron las pruebas de resumen/operación cognitiva y ciclo Processes: 9 passed. La prueba conversacional de extremo a extremo depende de Ollama en ejecución y debe volver a validarse en el entorno local del usuario; la corrección restaura el bloque conversacional que había sido eliminado por la primera entrega.
