NEXUS V1 — CIERRE H-04

Contenido del overlay:
- contracts/CONTEXT_AND_SCOPE.md
- docs/DECISION_H04_ORGANIZATION_CONTEXT.md
- tests/test_server_context_activation_api.py
- packages/engine/tests/test_engine_execution_actor.py

Aplicación:
1. Descomprimir en la raíz del repositorio NEXUS, conservando las rutas.
2. Reemplazar los dos archivos de prueba completos por los incluidos.
3. Revisar los dos documentos incluidos.
4. Ejecutar una sola validación dirigida desde la raíz:

   uv run --frozen pytest -q tests/test_server_context_activation_api.py packages/engine/tests/test_engine_execution_actor.py packages/actions/tests/test_action_manager_authorization.py

Alcance:
- No se modifica código de producción.
- No se modifica server.py, ContextStore, Engine ni Security.
- No se agregan membresías, roles ni permisos por organización.
- No se realizan commits ni push.

Decisión funcional:
La Console local puede seleccionar una organización explícita distinta de la asociada al perfil contextual. Esto cambia el ámbito descriptivo y los proyectos incluidos, pero no cambia el perfil del usuario, no cambia el actor de seguridad y no concede permisos. La selección de proyectos sigue limitada a la organización elegida.

Límite:
No habilitar esta política en despliegues multiusuario/remotos sin autorización organizacional específica.

Validación previa aislada del paquete:
13 passed. La reconstrucción utilizó un stub de nexus_http_security exclusivamente para importar server.py, ya que ese módulo no estaba incluido en el material exportado. El stub no está incluido en este ZIP. No se ejecutó la suite global ni el workspace local del usuario.
