# NEXUS V1 — Registro de brechas y decisiones de cierre

**Actualización:** 29-11-2026 — R2

## Estados

- **Resuelta:** corrección implementada y cubierta por pruebas disponibles.
- **Pendiente de validación local:** el código está preparado, pero falta una comprobación real en el Windows del usuario.
- **Aceptada como límite V1:** comportamiento documentado y fuera del cierre operativo inmediato.

## Registro

| ID | Prioridad | Hallazgo | Estado R2 | Decisión / trabajo requerido |
|---|---|---|---|---|
| NEX-V1-001 | Alta | `ReminderResolver` no respetaba proyecto activo | Resuelta en R1 | Mantener regresión de aislamiento por proyecto |
| NEX-V1-002 | Media | Propuestas pendientes no sobreviven a reinicios | Aceptada como límite V1 | Invalidar propuestas temporales al reiniciar; los recursos confirmados sí persisten |
| NEX-V1-003 | Media | `Task.due_at` no crea un Reminder automáticamente | Aceptada como límite V1 | Mantener separados vencimiento y notificación explícita |
| NEX-V1-004 | Media | Flujo API/UI de Reminders incompleto | Resuelta en R1 | Scope, alta, listado y cancelación disponibles |
| NEX-V1-005 | Media | Cobertura de ReminderResolver y recuperación temporal | Resuelta | Mantener pruebas existentes como regresión |
| NEX-V1-006 | Alta | Respaldo y recuperación de las cinco bases y documentos no auditados | Resuelta en código; validación Windows pendiente | Backup SQLite, integrity_check, SHA-256, vista previa, respaldo preventivo, restauración protegida y rollback |
| NEX-V1-006b | Media | No existe framework de migraciones versionadas | Aceptada como límite V1, con requisito para cambios futuros | No hay ALTER TABLE en el código actual; cualquier cambio futuro de esquema debe incorporar migración versionada antes de distribuirse |
| NEX-V1-007 | Baja | Rutas modulares y legacy conviven | Aceptada | Mantener `server.py + apps/console + electron` como ruta V1; no fusionar legacy |
| NEX-V1-008 | Alta | Primer inicio sin perfiles no era guiado | Resuelta en R1 | Alta y activación de perfil local sin datos ficticios |
| NEX-V1-009 | Alta | Creación REST no heredaba contexto activo | Resuelta en R1 | Herencia de ámbito y rechazo de asociaciones ajenas |
| NEX-V1-010 | Alta | API de Reminders no aplicaba scope al listar/cancelar | Resuelta en R1 | Visibilidad contextual y protección de cancelación |
| NEX-V1-011 | Alta | UI invocaba voz, pero Electron no registraba IPC start/stop | Resuelta en código; validación Windows pendiente | Puente IPC, eventos JSON, cierre ordenado y dependencias Vosk/sounddevice |
| NEX-V1-012 | Alta | Distribución portable no tenía activación transaccional ni smoke test real | Resuelta en código; validación Windows pendiente | Staging, swap con rollback, manifiesto SHA-256 y `--smoke-test` |
| NEX-V1-013 | Alta | Inferencia real de Ollama no estaba incluida en la validación de cierre | Resuelta en script; validación local pendiente | Comprobar modelos instalados, reconocimiento de intención y respuesta conversacional real |

## Criterios pendientes de aceptación local

1. Ejecutar `tools/VALIDAR_CIERRE_V1_R2.ps1` con NEXUS cerrado.
2. Confirmar backup ZIP creado y verificado.
3. Confirmar suite completa y build Console.
4. Confirmar inferencia real con los modelos locales configurados.
5. Confirmar modelo Vosk y disponibilidad de micrófono (sin grabar durante el chequeo).
6. Confirmar build portable, hashes y arranque/cierre real mediante smoke test.

La ausencia de micrófono no bloquea el modo de texto; se informa como limitación de hardware. La ausencia de Ollama o de un modelo configurado sí impide certificar la inferencia local.
