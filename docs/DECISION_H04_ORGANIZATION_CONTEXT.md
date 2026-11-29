# Decisión H-04 — Selección de organización y actor de seguridad

**Proyecto:** NEXUS V1  
**Estado:** decisión de arquitectura V1  
**Alcance:** instalación local / Console local  
**Código de producción:** sin cambios en esta entrega

## Contexto

`ContextStore.build_context()` y `set_active_context()` aceptan un `organization_id` explícito. Cuando está presente, prevalece sobre `UserProfile.organization_id` para construir la organización y los proyectos del `AssistantContext`. El perfil del usuario no se reescribe.

El endpoint `POST /api/context/activate` valida la existencia del usuario y de la organización y delega la validación de pertenencia del proyecto a `ContextStore`. No valida membresía del usuario en la organización seleccionada. La respuesta del endpoint ya advierte que el contexto activo no concede permisos de ejecución.

El bootstrap configura el actor de seguridad local `local-console` y entrega su identidad a `Engine` mediante `default_actor_id` y `default_actor_type`. `Engine.set_assistant_context()` documenta que cambiar el contexto no modifica esa identidad.

## Decisión

Para V1 local, se permite seleccionar una organización explícitamente distinta de la organización asociada al perfil contextual. Esto habilita tareas administrativas y de trabajo entre organizaciones sin confundir el perfil cognitivo con la identidad de seguridad.

La selección de organización:

- determina qué organización y proyectos componen el contexto activo;
- no cambia `UserProfile.organization_id`;
- no cambia el actor de seguridad configurado en Engine;
- no concede permisos ni reemplaza las comprobaciones de `AuthorizationService`;
- no permite activar un proyecto que pertenezca a otra organización distinta de la seleccionada.

## Límite de seguridad

Esta decisión es válida para la instalación local de V1. No debe interpretarse como autorización de un usuario para acceder a cualquier organización. Antes de habilitar selección organizacional en un entorno multiusuario, remoto o no confiable, debe implementarse y probarse una autorización que relacione actor, organización y operación. Esa capacidad queda fuera del alcance de esta corrección.

## Evidencia y pruebas

| Invariante | Evidencia / prueba |
|---|---|
| La organización explícita prevalece sobre la del perfil | `tests/test_server_context_activation_api.py::test_context_activation_allows_explicit_organization_different_from_user_home_org` |
| El usuario conserva su organización de perfil | La misma prueba verifica `context.user.organization_id` y `context.organization.id` por separado |
| Solo se cargan proyectos de la organización seleccionada | La misma prueba comprueba el conjunto de proyectos del contexto |
| Proyecto de otra organización rechazado | `tests/test_server_context_activation_api.py::test_context_activation_rejects_project_from_another_organization` |
| Cambiar el contexto no cambia el actor de seguridad configurado | `packages/engine/tests/test_engine_execution_actor.py::test_context_switch_does_not_change_configured_security_actor` |
| Actor configurado prevalece sobre usuario contextual | `packages/engine/tests/test_engine_execution_actor.py::test_configured_security_actor_takes_precedence_over_profile_user` |
| Una operación sin permiso sigue denegada | `packages/actions/tests/test_action_manager_authorization.py::test_denied_action_is_not_executed` |

## No incluido

- No se agrega membresía usuario-organización.
- No se agregan roles ni permisos por organización.
- No se cambia el actor local ni el flujo de autorización existente.
- No se cambia el endpoint ni el código de producción.
- No se realizan commits, push ni modificaciones en el repositorio del usuario.

## Validación de esta entrega

En una reconstrucción aislada del workspace, ejecuté los tests de activación de contexto, identidad del actor y autorización de acciones: **13 passed**. La reconstrucción usó el `server.py` completo aportado para la auditoría, las fuentes de Context/Engine disponibles y un stub local de `nexus_http_security` porque ese módulo no estaba incluido en los archivos exportados. El stub no forma parte del paquete ni se usó para probar la lógica de autorización.

Esta validación no equivale a ejecutar el repositorio local completo ni la suite global de Nexus. La validación final integrada debe ejecutarse en el workspace real después de copiar los archivos.
