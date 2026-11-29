# NEXUS — ROADMAP V1

**Actualización documental:** 28/11/2026
**Referencia de integración:** `integration/nexus-v1-consolidation`
**Base registrada:** `323cce6`

## 1. Visión

NEXUS es un asistente cognitivo local y adaptable para personas y organizaciones.

Su objetivo es comprender cómo trabaja una persona o empresa, mantener el contexto de su actividad, recordar información relevante, asistir procesos, ejecutar acciones permitidas, verificar resultados y aprender conocimiento reutilizable para maximizar el tiempo de trabajo.

NEXUS no es:

- Solamente una IA local.
- Solamente un chatbot.
- Solamente un agente de PC.
- Solamente un sistema de automatización.
- Un producto rígido igual para todas las empresas.

La IA local es una capacidad tecnológica fundamental para permitir que la información sensible pueda permanecer dentro de la infraestructura de la organización.

## 2. Arquitectura objetivo

La arquitectura conceptual de V1 conserva la separación entre Cognitive Core, Assistant Layer, Memory, Runtime, Local System y Presence.

```text
                         NEXUS
                           |
              +------------+------------+
              |                         |
        COGNITIVE CORE             ASSISTANT LAYER
              |                         |
         Understand                   User
         Context                      Organization
         Decide                       Projects
         Objective                    Documents
         Plan                         Tasks
         Execute                      Processes
         Verify                       Rules
         Learn                        Preferences
              |                       Policies
              +------------+------------+
                           |
                          MEMORY
                           |
              +------------+------------+
              |            |            |
           Working      Episodic      Semantic
              |            |            |
              +------------+------------+
                           |
                          RUNTIME
                           |
              +------------+------------+
              |            |            |
            Tools       Providers     Adapters
              |            |            |
              +------------+------------+
                           |
                      LOCAL SYSTEM
                           |
                         PRESENCE
                    Reactive + Proactive
```

Este diagrama expresa la arquitectura objetivo y sus responsabilidades conceptuales. No sustituye los contratos técnicos de cada paquete ni certifica por sí solo que cada capacidad esté completa.

## 3. Ruta modular de ejecución

La ruta de desarrollo de referencia documentada para V1 es:

- `server.py`: runtime/API.
- `apps/console`: consola React.
- `electron`: contenedor de escritorio.

`backend/`, `dashboard/` y `desktop/` son rutas distintas o legadas y no se fusionan con la ruta modular en esta etapa.

## 4. Estado de integración V1 — 27/11/2026

### 4.1 Resultado de regresión

Se informó la siguiente ejecución en Windows desde la raíz del repositorio:

```text
uv run pytest -q --ignore=backups --ignore=dist --ignore=build

1123 passed, 1 skipped in 57.27s
```

**Estado registrado: PASS**, de acuerdo con el resultado comunicado por el usuario. La prueba específica de `ReminderResolver` informó `4 passed in 0.58s`. Estas ejecuciones fueron realizadas por el usuario en su entorno local y no se repitieron durante esta actualización documental.

### 4.2 Contexto y aislamiento

La integración registrada contempla:

- Selección de usuario, organización y proyecto activo.
- Aislamiento de operaciones según el contexto correspondiente.
- Uso de `project_id`, `organization_id` y `user_id` en las operaciones integradas.
- Scope de proyecto activo aplicado a Tasks, Processes, Rules y Reminders mediante `project_ids_for_context(context)`.
- Restauración del contexto persistido al iniciar.
- Reconciliación de referencias de contexto inválidas o eliminadas.
- Sincronización del contexto operativo entre `ContextStore` y `Engine`.
- Protección de operaciones de activación mediante `engine_lock`.

### 4.3 Seguridad y autorización

La integración registrada contempla:

- Separación entre la identidad del actor de seguridad y el contexto operativo.
- Preservación del actor `local-console`.
- Confirmación explícita para operaciones cognitivas protegidas.
- Tokens de confirmación de un solo uso con vencimiento.

### 4.4 Persistencia y ciclo de vida

Se registraron validaciones de:

- Restauración del contexto activo.
- Persistencia de tareas y documentos.
- Persistencia de conversaciones y ejecuciones.
- Persistencia de memoria semántica y recordatorios.
- Cierre ordenado de componentes de persistencia.

### 4.5 Reinicio real

Se informó una prueba con dos arranques del servidor que incluyó creación y activación de contexto, persistencia de tarea y conversación, apagado ordenado, segundo arranque, restauración de datos, invalidación de la sesión anterior y liberación del puerto.

**Resultado registrado: PASS.**

### 4.6 Persistencia extendida

Se informaron 15 verificaciones de persistencia que incluyeron contexto activo, tareas, documentos y metadatos, memoria semántica, recordatorios pendientes, conversaciones, ejecuciones, sesiones de navegador, restauración tras reinicio y cierre ordenado.

**Resultado registrado: PASS.**

**Límite conocido:** la prueba determinista no generó un episodio verificable de memoria episódica. Esto no demuestra un fallo de persistencia, pero deja pendiente una prueba específica de generación y recuperación episódica.

### 4.7 Aislamiento de Reminders por proyecto activo

Se corrigió `ReminderResolver` para utilizar `project_ids_for_context(context)`, aplicando la misma política de scope que Tasks, Processes y Rules.

**Prueba específica informada:** 4 passed in 0.58s.

La corrección cierra el aislamiento por proyecto de este resolver. No implica que exista un flujo cognitivo/API/UI completo para crear, consultar, modificar y cancelar reminders, ni certifica la recuperación integral del scheduler.

## 5. Validaciones históricas de capacidades

Las siguientes entradas se conservan como historial de validaciones anteriores; no representan por sí solas el estado global actual.

### 5.1 Consulta de hora local (`system.get_time`)

**Fecha registrada:** 15/10/2026.
**Estado registrado:** implementada y validada mediante pruebas unitarias y de integración.

Comportamiento documentado:

- Reconocimiento de consultas de hora en español.
- Registro de la hora local en formato HH:MM.
- Generación de respuesta mediante el formateador.
- Ejecución de extremo a extremo a través de `engine.execute(...)`.

Resultado de regresión relacionada registrado: 43 pruebas aprobadas, 3 warnings y 0 fallos.

El cierre de esta capacidad no implica el cierre global de NEXUS V1.

### 5.2 Lanzamiento de aplicaciones de Windows

**Fecha registrada:** 19/10/2026.
**Archivo documentado:** `packages/adapters/src/adapters/windows/app_launcher.py`.

Se documentó una corrección para esperar el proceso en un hilo en segundo plano, mantener la apertura no bloqueante y evitar cerrar automáticamente las aplicaciones.

Resultado registrado:

- 7 pruebas específicas del lanzador aprobadas.
- Prueba de regresión de apertura aprobada con `-W error::ResourceWarning`.
- Suite global de aquella ejecución: 929 pruebas aprobadas en 6,55 segundos.

La validación no implica que todos los alias de aplicaciones se hayan comprobado mediante aperturas reales.

### 5.3 Captura de pantalla

**Fecha registrada:** 19/10/2026.
**Archivo documentado:** `packages/adapters/src/adapters/windows/screen_capture.py`.

Se documentó el reemplazo de `mss()` por `MSS()` para eliminar la advertencia de obsolescencia.

Resultado global de aquella ejecución: 929 pruebas aprobadas en 6,55 segundos.

## 6. Pendientes y límites de certificación

Los resultados de integración y pruebas automatizadas no certifican automáticamente todas las dimensiones del producto.

Permanecen sin certificar, según el registro de cierre del 27/11/2026:

1. Empaquetado final Electron/Portable.
2. Instalación limpia en otro equipo.
3. Actualización y desinstalación.
4. Recuperación de la distribución instalada.
5. Experiencia completa de inferencia real contra los modelos locales.
6. Generación y recuperación episódica mediante una prueba dedicada.

La siguiente etapa de producto debe abordar la distribución y su validación en un entorno independiente, sin reabrir componentes ya validados salvo que aparezca evidencia reproducible de un defecto.

## 7. Contratos y mantenimiento arquitectónico

Las nuevas modificaciones deben preservar los contratos existentes y mantener la separación entre Cognitive Core, Assistant Layer, Runtime, Providers y Adapters.

Los contratos de dominio deben describir la implementación real. En particular, los documentos `contracts/CORE_CONTRACTS.md` y `contracts/PLAN.md` requieren contraste con los modelos, servicios y pruebas actuales antes de ser completados o declarados aprobados.

No se deben inferir atributos, estados, transiciones o responsabilidades únicamente a partir de nombres conceptuales.

## 8. Restricciones de evolución

- Preservar las funcionalidades ya validadas.
- No fusionar rutas legadas con la ruta modular sin decisión explícita.
- No realizar refactorizaciones generales como consecuencia de una actualización documental.
- No modificar `ToolRegistry` sin aprobación específica.
- Mantener la ejecución local y el runtime enlazado a loopback.
- No publicar el servidor sin diseñar y validar seguridad de producción.
- No modificar `main`, generar commits ni hacer push como parte de esta consolidación documental.
- No modificar `dist/NEXUS-Portable` durante esta etapa.

## 9. Criterio de estado V1

De acuerdo con el registro de cierre del 27/11/2026, NEXUS V1 quedó validado a nivel de integración y pruebas automatizadas en la rama de integración indicada.

Esta declaración debe interpretarse dentro de sus límites: no equivale a certificación de distribución comercial, instalación limpia, inferencia local integral ni memoria episódica completa.

La preparación de una distribución final constituye una etapa posterior y separada.
