# FNC-237 — Instalador: `PORTADA_ACTIVA`

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | infra |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (detectado al revisar la portada en pegasus) |

## Causa
- `install.sh` llamaba `decidir_portada_instalador "$PREFIX/.env" "$PORTADA_OPCION"` con los argumentos invertidos: la ruta se tomaba como opción → siempre anunciaba «portada ACTIVA».
- `--con-portada`/`--sin-portada`/`--portada` no se escribían en el `.env`, y el build del frontend lee `PORTADA_ACTIVA` de ahí: no tenían efecto.

## Cambios
- `deploy/portada_conf.sh`: `aplicar_portada_instalador opcion env` (con opción la guarda en el `.env`; luego lee el `.env`).
- `install.sh:557` la usa con el orden correcto. `decidir_portada_instalador` no cambia.
- `VARIABLES.md`: el instalador escribe `PORTADA_ACTIVA` con las opciones.

## Pruebas
- `tests/deploy/test_portada_conf_sh.py`: ejecutan la línea real de `install.sh`; fallaban 2 sin la corrección. `tests/deploy`: 308 passed.
