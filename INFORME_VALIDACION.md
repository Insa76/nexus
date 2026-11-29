# Informe de validación — Intención conversacional

## Causa

La directiva explícita de salida ya era detectada por `HybridIntentProvider`, pero se devolvía como `system.unknown` con confianza cero. El Engine registraba la decisión desconocida y después agregaba otra decisión para encaminarla a `conversation.respond`. La respuesta era correcta, pero la trazabilidad de intención no.

## Corrección

- `HybridIntentProvider` devuelve `conversation.respond` con confianza `1.0` para la directiva explícita.
- `DecisionEngine` reconoce esa acción como una decisión conversacional válida que no requiere ejecutar una capability.
- `Engine` utiliza el circuito conversacional aislado para `conversation.respond`; no activa herramientas.
- La segunda decisión de fallback se conserva solamente para `system.unknown`.
- La directiva literal se identifica como proveedor `deterministic`, porque `ConversationProvider` devuelve el texto extraído sin llamar a Ollama.
- Se mantienen las pruebas para saludo, preguntas sobre Nexus, intenciones compuestas y fidelidad de la respuesta literal.

## Pruebas ejecutadas en reconstrucción aislada

- `packages/planner/tests` + `packages/engine/tests`: **125 passed**.
- Suite disponible de la reconstrucción: **1061 passed**.
- `compileall` sobre los tres módulos Python modificados y sus pruebas: aprobado.

La suite amplia excluyó diez archivos que no podían validarse fielmente en este entorno reconstruido:

- Siete pruebas que importan `server.py` y dependen del módulo `nexus_http_security`, ausente en este snapshot.
- `tests/test_core_regression.py`, que depende de APIs y paquetes propios de Windows no disponibles en el entorno Linux de validación.
- `tests/test_nexus7_checkpoint.py` y `tests/test_nexus7_workspace_launch.py`, que requieren scripts, archivos de Electron y artefactos del workspace no incluidos en la reconstrucción.

La suite amplia no equivale a ejecutar el repositorio completo de Windows. No se ejecutó Vite build ni se validó el runtime local del usuario en esta intervención.

## Alcance de la entrega

No se modificó el repositorio local del usuario, no se hicieron commits ni push, no se modificó `main` ni `dist/NEXUS-Portable`, y no se tocaron datos persistentes.
