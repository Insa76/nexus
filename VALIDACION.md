# Informe de validación del paquete

## Resultados ejecutados en entorno aislado

La validación se hizo sobre una reconstrucción de trabajo, no sobre el repositorio local del usuario. Se utilizó el snapshot de código `NEXUS_ASSISTANT_LAYER_AUDIT_SOURCE_20261127.zip`, el `IntentRecognizer` extraído del export de auditoría del 28/11 (coincide byte por byte con el snapshot del 27/11), y la versión de `HybridIntentProvider` incluida en `NEXUS_V1_CONVERSATION_INTENT.zip`.

| Comprobación | Resultado |
|---|---:|
| Suite `packages/planner/tests` | **58 passed** |
| Tests de `apiClient.test.mjs` con Node Test Runner | **6 passed** |
| TypeScript `apiClient.ts` (`tsc --noEmit`) | **PASS** |
| `compileall` de `intent_recognizer.py` | **PASS** |

### Cobertura nueva de intención

- La solicitud exacta usada en `console(6).html` resuelve a `processes.list`.
- Variantes de consulta de procesos visibles/disponibles/registrados en el contexto resuelven a `processes.list`.
- La consulta no se representa como dos sub-intenciones repetidas.
- `system.process_list` sigue identificando procesos del sistema operativo.
- `tasks.list` sigue identificando consultas de tareas.
- Una lectura `processes.list` seguida de una acción distinta conserva el plan compuesto.
- `HybridIntentProvider` resuelve la lectura sin llamar a Ollama.

### Cobertura nueva de API client

- Bootstrap previo a la primera solicitud de negocio.
- Bootstrap único para solicitudes iniciales concurrentes.
- Renovación y reintento ante sesión expirada (HTTP 401).
- Renovación única ante múltiples respuestas 401 concurrentes.
- Normalización entre `localhost` y `127.0.0.1`.
- Recuperación de un intento posterior después de fallar el bootstrap.

## Límites de la validación

Se intentó recolectar la suite global del snapshot aislado, pero la colección quedó bloqueada porque ese archivo de auditoría no contiene `nexus_http_security.py`, requerido por `server.py` y por las pruebas HTTP. No se usó un stub para ocultar esa ausencia.

Tampoco se ejecutó `npm run build` en el snapshot aislado porque el ZIP de auditoría no incluye el manifiesto `apps/console/package.json` ni sus dependencias. La compilación de `apiClient.ts` sí fue comprobada con `tsc --noEmit`.

Por lo tanto, los resultados anteriores validan los módulos y pruebas incluidos, pero no equivalen a una nueva ejecución de la suite global ni del build de la consola sobre el checkout local actual.
