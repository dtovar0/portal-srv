# FNC-223 — `GET /users` con las plataformas de cada cuenta

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-01 (pedido del dueño: columna Plataformas en Gestión > Usuarios) |
| **Genera →** | DIS-168 (web) |
| **Contrato** | `usuarios-directorio.md` 3.4 |

## Cambios
- `access/consultas.py`: `plataformas_activas(usuario_ids, area_ids)`: una consulta para toda la lista; solo accesos `activo`; por nombre.
- `api/routes.py` (`GET /users`): cada cuenta agrega `platforms: [{id, name, icon, bg_color, level}]`, con el alcance de quien consulta (admin de área: sus áreas).
- Pruebas `tests/users/test_lista_plataformas.py` (fallaron antes del cambio).

## Decisiones
- Solo `activo`: en proceso, fallido o revocando no cuentan como plataforma de la cuenta.
- Solo en la lista, no en `usuario_gestionado` (lo usan las escrituras; sin consultas extra).

## Impacto en elementos compartidos
- `GET /users`: campo nuevo (aditivo); lo consumen Usuarios y los selectores de áreas/accesos, que lo ignoran.
