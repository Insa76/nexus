# Contrato de contexto y ámbito operativo

**Estado:** documentación de implementación y decisión V1 H-04  
**Base:** `packages/context/src/context/*`, resolvers de dominio y composición de Bootstrap.

## 1. Propósito

El paquete `context` modela el contexto operativo que acompaña una interacción de NEXUS. Representa perfiles de usuario, organización y proyectos, construye un `AssistantContext` y conserva la selección activa en SQLite.

El contexto describe el ámbito de trabajo. **No concede permisos de seguridad**: la autorización de operaciones se realiza mediante el actor y el servicio de autorización.

## 2. Modelos

### `UserProfile`

Campos:
- `id`, `name`
- `role` opcional
- `organization_id` opcional
- `preferences: dict[str, object]`
- `responsibilities: tuple[str, ...]`
- `priorities: tuple[str, ...]`
- `created_at` UTC

La factoría `create` genera UUID y copia el diccionario de preferencias.

### `OrganizationProfile`

Campos:
- `id`, `name`
- `industry`, `description` opcionales
- `areas`, `rules`, `priorities` como tuplas
- `metadata: dict[str, object]`
- `created_at` UTC

### `ProjectContext`

Campos:
- `id`, `name`
- `organization_id` obligatorio
- `description` opcional
- `status` default `active`
- `responsible_user_ids` como tupla
- `metadata: dict[str, object]`
- `created_at` UTC

### `AssistantContext`

Compone:
- `user: UserProfile | None`
- `organization: OrganizationProfile | None`
- `projects: tuple[ProjectContext, ...]`
- `metadata: dict[str, object]`

Incluye `project(project_id)` y `to_dict()`.

## 3. Persistencia: `ContextStore`

`ContextStore` usa cuatro repositorios `SQLiteDataclassStore` sobre la base recibida:

| Tabla | Modelo |
|---|---|
| `context_users` | `UserProfile` |
| `context_organizations` | `OrganizationProfile` |
| `context_projects` | `ProjectContext` |
| `context_settings` | selección activa `_ActiveContextSelection` |

La selección activa se guarda con ID fijo `active` y campos `user_id`, `organization_id`, `project_id`.

Operaciones principales:
- alta, lectura, listado, actualización y eliminación de perfiles;
- proyectos por organización;
- `build_context`;
- `set_active_context`;
- `get_active_context`;
- `get_active_project_id`;
- `build_active_context`;
- `close`.

### Construcción del contexto

`build_context`:
1. carga usuario si se proporciona `user_id`;
2. usa `organization_id` explícito o, en su defecto, la organización asociada al usuario;
3. carga los proyectos de esa organización;
4. si se proporcionó el parámetro `project_id` (incluido `None`), valida que el proyecto pertenezca a los proyectos de la organización y escribe `metadata["active_project_id"]`;
5. devuelve `AssistantContext`.

La distinción entre parámetro omitido y `None` es intencional: `_UNSET` permite distinguir “no se especificó selección de proyecto” de “se especificó que no hay proyecto activo”.

### Selección persistida

`set_active_context` valida que el proyecto, si existe, pertenezca a la organización seleccionada, y persiste la selección.

`get_active_context` devuelve el par `(user_id, organization_id)`; el proyecto se recupera separadamente mediante `get_active_project_id`.

`build_active_context` recompone la selección persistida. Si encuentra referencias obsoletas de usuario, organización o proyecto, las reconcilia en el store y evita conservar un proyecto inexistente o asociado a otra organización.

## 4. Ámbito de proyecto: `project_ids_for_context`

Regla implementada:
- Sin clave `active_project_id`: compatibilidad con contextos antiguos; se consideran todos los proyectos contenidos.
- Clave presente con `None`: ningún proyecto activo.
- Clave con ID válido dentro de `context.projects`: solo ese proyecto.
- Clave inválida o ajena al contexto: conjunto vacío.

Los resolvers de Tasks, Processes y Rules aplican esta función para impedir que un recurso vinculado a un proyecto sea visible por el solo hecho de compartir usuario u organización.

## 5. Resolución: `ContextResolver`

`ContextResolver` delega en `ContextStore.build_context(user_id=..., organization_id=...)`. No almacena perfiles, no conoce el Engine y no decide permisos.

## 6. Sesiones: `AssistantSession` y `AssistantSessionManager`

`AssistantSession` es una estructura inmutable con:
- `session_id` UUID
- `context`
- `created_at` UTC

No resuelve contexto, no accede al store y no contiene memoria cognitiva.

`AssistantSessionManager` mantiene una sola sesión activa en memoria:
- `start(context)`: crea y activa una sesión.
- `get_active()`: devuelve la sesión activa.
- `close()`: la desactiva y devuelve la anterior.

El manager no persiste sesiones. La persistencia de selección de contexto corresponde a `ContextStore`.

## 7. Seguridad: separación entre contexto e identidad

La composición de `build_engine` documenta explícitamente que:
- el contexto puede describir usuario, organización y proyectos;
- el contexto no concede permisos;
- la identidad de seguridad de la instalación local es un `Actor` independiente (`local-console`);
- las operaciones cognitivas se autorizan mediante `AuthorizationService` y permisos de ejecución.

No debe utilizarse `user_id`, `organization_id`, `role` del perfil cognitivo como sustituto del actor autenticado ni como prueba de autorización.

## 8. Restauración al iniciar

En Bootstrap, si no se inyecta `assistant_context` ni `assistant_session`:
1. se consulta la selección persistida;
2. se comprueba que usuario y organización sigan existiendo;
3. si la organización seleccionada quedó obsoleta, se evita caer silenciosamente en otra organización por defecto;
4. se comprueba que el proyecto activo exista y pertenezca a la organización seleccionada;
5. las referencias inválidas se limpian y la selección corregida se vuelve a persistir;
6. se construye `AssistantContext` y se entrega al Engine.

La implementación contiene además una segunda restauración de la selección explícita antes de terminar la composición. Esta secuencia debe preservarse o revisarse deliberadamente en cambios futuros; no se simplifica en este contrato.

## 9. Límites

- `AssistantSession` no es un historial de conversación.
- `ContextStore` persiste perfiles y selección, no memoria semántica/episódica.
- `AssistantContext` no es un objeto de autorización.
- La selección explícita de una organización distinta del perfil del usuario está admitida para la Console local; no implementa membresía ni autorización organizacional.
- No habilitar esta política en un despliegue multiusuario/remoto hasta incorporar autorización organizacional comprobable.
- El estado `ProjectContext.status` es un `str`; el código inspeccionado no define aquí una máquina de estados de proyecto.
- La Console local ofrece una configuración inicial guiada para crear y activar el primer perfil; no crea usuarios, organizaciones ni proyectos ficticios por defecto.
