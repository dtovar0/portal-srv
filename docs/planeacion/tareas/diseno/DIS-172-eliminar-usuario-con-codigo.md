# DIS-172 — Eliminar usuario: código de confirmación y baja pendiente

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Propuesta |
| **Creada** | 2026-12-03 |
| **Vínculos** | FNC-241 (contrato `usuarios-directorio` 4.0) |

## Alcance
- `DELETE /users/<id>`: `409 confirmacion_requerida` → diálogo con `resumen.accesos_activos`, pide el código con `POST /users/<id>/confirmacion-borrado` y lo escribe el usuario (se muestra en pantalla).
- `422 fields.codigo` → error en el campo; `202` → aviso «eliminación pendiente»; `200` → quitar la fila.
- Avisar que eliminar no quita el acceso por el IdP: quien siga en un grupo de Authelia entra como cuenta nueva (para sacarlo, quitarlo de los grupos o desactivar).
- Admin de área: `404` si la cuenta tiene accesos fuera de sus áreas.
- Lista: `deletion_pending` y `deletion_error` (motivo si una revocación falló).
