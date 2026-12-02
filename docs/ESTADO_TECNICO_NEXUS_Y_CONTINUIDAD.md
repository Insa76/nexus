# NEXUS — Estado técnico y continuidad

Fecha: 2 de diciembre de 2026
Rama: integration/nexus-v1-consolidation
Commit base: 7e498c2

## Portable vigente

Ubicación: dist/NEXUS-Portable
Build ID: nexus6-v1-20261201-updater-isolation-r1
Manifiesto: NEXUS_BUILD_MANIFEST.json
Archivos registrados: 347

La compilación React/Vite y la generación y activación del Portable terminaron correctamente.
Se verificó la presencia de NEXUS.exe, manifiesto, NEXUS-DATOS.ps1, runtime Python,
gestor de datos, uv.exe y consola.

RUNTIME_BUILD_ID coincide entre electron/main.js y server.py.

Pendiente: verificar individualmente los 347 hashes SHA-256.

## Aislamiento del smoke test

electron/main.js utiliza NEXUS_USER_DATA_DIR durante --smoke-test.
Configura userData, sessionData y crashDumps en el directorio temporal y comprueba
que Electron utilice el perfil aislado.

Build ID:
nexus6-v1-20261201-updater-isolation-r1

## Actualizador manual

Archivo:
electron/update-portable-legacy-compatible.ps1

SHA-256:
333CB76051B8286D52076B86C78EB01F6FC7CB244AC3A9C9C4CCAD9776407EC6

El parser PowerShell confirmó sintaxis válida.

Incluye validación estricta del manifiesto de la nueva distribución, compatibilidad
limitada con el Portable histórico nexus6-v1-20261113-secure-r3, backup preventivo,
staging, activación, smoke test aislado y rollback.

No se ejecutó el actualizador. Su comportamiento aún no está certificado.

## Backup y recuperación

Gestor: tools/nexus_data_manager.py
Pruebas: tests/test_nexus_data_manager.py

Se realizó un backup con cinco bases SQLite y tres archivos de workspace.
La verificación y el restore-preview finalizaron correctamente.

Pendiente: probar restore_apply en entorno aislado.

## Validaciones anteriores

La validación de cierre V1 R2 registró 1191 pruebas aprobadas y una omitida.
Es un resultado histórico; no sustituye una nueva ejecución sobre el estado actual.

## Pendientes, en orden

1. Verificar los 347 hashes del manifiesto.
2. Probar compatibilidad con el Portable histórico en laboratorio.
3. Comprobar rechazo de distribuciones nuevas sin manifiesto o con manifiesto inválido.
4. Probar backup preventivo en entorno aislado.
5. Verificar que el smoke test no toque el perfil real de Electron.
6. Probar activación y rollback en laboratorio.
7. Probar restore_apply en instalación aislada.
8. Realizar actualización real controlada solo después de aprobar las pruebas.
9. Probar instalación limpia en otro equipo.

## Restricciones

- No cambiar arquitectura ni ubicaciones de persistencia.
- No ejecutar el actualizador sobre la instalación habitual antes de completar el laboratorio.
- No borrar automáticamente la distribución anterior.
- No declarar certificado rollback ni restore_apply sin pruebas reales.

## Punto de reanudación

El Portable nuevo está construido. El actualizador está preparado y su sintaxis
fue validada. El próximo paso es verificar hashes y comenzar las pruebas aisladas.
