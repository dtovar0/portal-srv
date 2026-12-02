# FNC-230 — Scripts de respaldo y restauración (`utils/`)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | infra |
| **Fase** | 8 |
| **Estatus** | Hecha (sin probar en servidor) |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (pedido del dueño: «en utils, respaldar y restaurar la db, configuración, conectores y demás archivos importantes») |

## Cambios
- `utils/respaldar.sh`, `utils/restaurar.sh` y `utils/respaldo_comun.sh` (nuevos; `utils/` se había retirado en FNC-028). Reutilizan `deploy/actualizar.sh`, `propiedad.sh`, `env_seguro.sh` y la detección de nombre, motor y unidades.
- `docs/operacion/RESPALDOS.md`: qué se respalda, uso, restauración y registro de pruebas.
- Pruebas `tests/deploy/test_respaldo_sh.py` (21) con comandos simulados (mysqldump, pg_dump, systemctl, gpg) y SQLite real.

## Decisiones
- **Solo `utils/`** (decisión del dueño, 2026-12-02): sin integración con el instalador ni temporizador systemd; programarlo es opcional (cron, documentado).
- Respaldos 600 en carpeta 700 de root (llevan secretos); cifrado GPG opcional con frase en archivo; retención 14 días.
- Restaurar respalda antes el estado actual y se niega si el motor de BD no coincide.
- Corrección durante el desarrollo: el archivo temporal de credenciales se creaba en un subshell y no se borraba; prueba de regresión.

## No verificado
- Nada en un servidor real (MySQL, PostgreSQL, GPG, systemd, nginx, root). `shellcheck` no se corrió (no instalado). La primera restauración de prueba queda en `RESPALDOS.md`.
