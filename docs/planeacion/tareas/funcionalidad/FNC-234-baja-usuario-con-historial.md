# FNC-234 — Baja de usuario con historial: 409 en lugar de 500

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (reporte del dueño) |

## Causa
- `DELETE /users/<id>` borraba la cuenta aunque tuviera accesos o solicitudes; PostgreSQL rechaza la llave foránea (`IntegrityError`) → 500 en el toast.
- Las pruebas usan SQLite sin llaves foráneas, por eso no se detectó.

## Cambios
- `app/modules/users/historial.py` (nuevo): `tiene_historial` (accesos o solicitudes a nombre del usuario) y el error `USUARIO_CON_HISTORIAL`.
- `delete_user`: con historial → `409 usuario_con_historial` («desactívalo en lugar de eliminarlo»); cualquier otra llave foránea → rollback y el mismo 409, nunca 500.
- Decisión del dueño: no se borra el historial; se sugiere desactivar.
- Contrato `usuarios-directorio` 3.5.

## Pruebas
- `tests/users/test_baja_con_dependencias.py` (llaves foráneas activas en SQLite): fallan 3 de 4 sin la corrección; con ella, 4 passed.
