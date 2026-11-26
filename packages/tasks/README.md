# NEXUS V1 — ejecución y validación

## Ruta modular de desarrollo validada

Desde `C:\Users\cdi40\Desktop\nexus`:

```powershell
uv run python -u .\server.py
```

El runtime modular escucha en `127.0.0.1:8765`. Ejecutar la suite Python:

```powershell
uv run pytest -q --ignore=backups --ignore=dist --ignore=build
uv run python -m compileall -q .\packages .\tests .\server.py .\nexus_http_security.py
```

## Consola React + Electron en desarrollo

Desde la raíz del proyecto, ejecutar:

```powershell
.\start-nexus-desktop-dev.ps1
```

El script comprueba la API en `http://127.0.0.1:8765/api/status`, inicia `apps/console` con Vite en `127.0.0.1:5173` si hace falta y después abre Electron. Los logs quedan en `%TEMP%\NEXUS_V1_DESKTOP_LOGS`.

Para validar Python, las pruebas y la compilación React:

```powershell
.\VERIFICAR_NEXUS_INTEGRACION.ps1
```

El build React no es un instalador comercial. La distribución final todavía requiere empaquetar el runtime Python, verificar instalación limpia, actualización, desinstalación y recuperación.

## Otras líneas del repositorio

`backend/` + `dashboard/` y `desktop/` son rutas distintas/legadas y no se fusionan con el runtime modular en esta fase. El objetivo de este parche es dejar una ruta de desarrollo coherente: `server.py` + `apps/console` + `electron`.

## Seguridad

El runtime debe permanecer en loopback. No exponerlo en una red ni publicar el servidor sin diseñar autenticación, autorización y una política de seguridad de producción.

## Assistant Layer y persistencia local

La gestión de contexto, tareas, documentos, procesos y reglas se encuentra en la consola, en la sección **Assistant Layer**. Los repositorios de estos módulos utilizan SQLite y comparten el archivo `%USERPROFILE%\.nexus\assistant.db` por defecto. El historial de ejecuciones se guarda en `%USERPROFILE%\.nexus\executions.db`; los recordatorios y la seguridad conservan sus bases separadas.

La API local expone colecciones bajo `/api/context/users`, `/api/context/organizations`, `/api/context/projects`, `/api/tasks`, `/api/documents`, `/api/processes`, `/api/rules` y `/api/executions`. Las rutas de escritura siguen limitadas a loopback y a los orígenes permitidos por `nexus_http_security.py`.

La recuperación de ejecuciones interrumpidas es deliberadamente conservadora: NEXUS las marca como `interrupted` y no repite una acción automáticamente. Antes de reintentar, el operador debe verificar el efecto externo.

## Distribución portable de Windows

Con las dependencias de Electron y React instaladas, desde `electron` se puede ejecutar:

```powershell
npm run build:portable
```

El resultado queda en `dist\NEXUS-Portable`. Esta distribución incorpora Electron, la consola compilada, el código del runtime y `uv.exe`. El primer inicio puede necesitar Internet para que `uv` descargue Python 3.12 y las dependencias del workspace si aún no están disponibles. Por eso es una distribución portable de validación, no un instalador comercial autocontenido ni una instalación silenciosa certificada.

Tasks también queda conectado al Cognitive Core mediante `tasks.find_relevant`, `tasks.get` y `tasks.list`; sus transiciones de estado respetan el ciclo de vida definido por el módulo. La selección de un perfil de contexto no asigna roles ni permisos de seguridad.
