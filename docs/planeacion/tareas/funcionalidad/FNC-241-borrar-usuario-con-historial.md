# FNC-241 — Eliminar usuarios con historial (código de confirmación y baja lógica)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-03 (decisión del dueño, modo autónomo) |
| **Vínculos** | Sustituye el 409 de FNC-234; genera DIS-172 (web); reutiliza FNC-152 y FNC-235 |

## Decisiones del dueño
- Las cuentas con historial sí se eliminan; **el historial no se borra** (baja lógica).
- Código de 6 caracteres que se escribe, solo si hay accesos o solicitudes; sin ellos, borrado físico sin código.
- Accesos ocupantes se revocan antes (motivo `cuenta_eliminada`); si una revocación falla, no se da de baja y se ve el motivo.

## Diseño
| Pieza | Elección |
|---|---|
| Revocación | `services.revocar` (el de FNC-152/235) como sistema; `access/manejadores` llama a `users/baja.completar_baja` al terminar cada trabajo |
| Pendiente | `users.eliminacion_solicitada_at` + cuenta inactiva; `eliminacion_error` si falla |
| Baja lógica | `deleted_at`; `email` → `eliminada-<id>@eliminada.invalid`, original en `deleted_email` (conserva `UNIQUE` y libera el correo); sin contraseña, OIDC, áreas ni favoritos |
| Filtro | `authz.scoped_users`, `can_manage_user` y `user_loader` excluyen eliminadas |
| Historial | `User.email_mostrado` en las serializaciones de accesos y solicitudes |
| Código | Tabla `user_delete_confirmations` (HMAC con `SECRET_KEY`, 300 s, 5 intentos, un uso); sin Redis |
| Concurrencia | `SELECT ... FOR UPDATE` de la cuenta al iniciar y al completar |
| LDAP | Sin cambios: la baja nunca tocó la entrada del directorio; la revocación la saca de los grupos |
| Sin conector | Revocación inmediata (`manual`); `en_proceso` con conector se revoca al confirmarse; `fallido` o `fallo_revocacion` → 409 |

## Cambios
- Pruebas nuevas: `tests/access/test_baja_de_cuenta.py`, `tests/users/test_confirmacion_baja.py`, `tests/test_migracion_0027_baja_de_cuenta.py`, `tests/ayudas_baja.py`.
- Nuevos: `users/baja.py`, `users/confirmacion_baja.py`, migración 0027 (columnas de `users` y la tabla).
- Modificados: `users/models.py` (`ConfirmacionBaja`), `auth/models.py` (4 columnas, `email_mostrado`), `tests/matriz_proteccion.py`, `docs/backend/README.md`, `users/api.py` (`DELETE` y `POST .../confirmacion-borrado`), `access/manejadores.py`, `authz.py`, `__init__.py` (`user_loader`), serializaciones, `users/services.py`.
- Eliminado: `users/historial.py` (ya sin uso).
- Contrato `usuarios-directorio` 4.0; CHANGELOG; VARIABLES e HISTORIAL (constantes del código).

## Auditoría de seguridad (modo cambio)
| Hallazgo | Resultado |
|---|---|
| SEG-01 Alta: admin de área revocaba accesos de otras áreas al eliminar | Corregido: `404` si la cuenta tiene accesos o solicitudes fuera de sus áreas (`baja.fuera_de_las_areas`); prueba de regresión |
| SEG-02: baja simultánea pisaba `deleted_email` o daba 500 | Corregido: tras bloquear, cuenta ausente o ya eliminada → `404`; prueba |
| SEG-03 Media: tras eliminar, el login OIDC crea una cuenta nueva si sigue en el grupo del IdP | Aceptado y documentado en el contrato (quitar de los grupos o desactivar); DIS-172 debe avisarlo |
| SEG-04: `managed-areas` y `rotar-contrasena` operaban sobre eliminadas | Corregido: `404`; prueba |
| Revalidación | **Aprobado** (sin Crítico ni Alto). Bajas aceptadas: reactivar una cuenta pendiente con `PUT`; comprobación de áreas antes del bloqueo (ventana mínima); el `404` revela actividad en otras áreas; retención de `deleted_email` sin documentar en `RETENCION.md` |
| Preexistente: la purga por inactividad borra sin revocar (500 en PostgreSQL con accesos) | Excluye cuentas en baja; resto: FNC-242 `Propuesta` |
| Preexistente: `flask cuentas superadmin` cuenta administradores eliminados | FNC-243 `Propuesta` |

## Regresión
- FNC-234 esperaba `409 usuario_con_historial`: `tests/users/test_baja_con_dependencias.py` cambió a baja lógica (200) y borrado físico; el 409 desaparece del contrato.
- `ManagedUser` agrega `deletion_pending` y `deletion_error` (prueba de claves actualizada).

## Verificación
- Pruebas nuevas (llaves foráneas activas): `tests/access/test_baja_de_cuenta.py` (13), `tests/users/test_confirmacion_baja.py` (14), `tests/users/test_baja_con_dependencias.py` (4), `tests/test_migracion_0027_baja_de_cuenta.py` (2); cubren sin historial, historial pasado, acceso activo (202 y baja al terminar), revocación fallida, código (falta, incorrecto, vencido, reusado, otro actor u otra cuenta, intentos), alcance de admin de área, baja repetida y listado, login y re-alta.
- Matriz de protección: `DELETE` y `POST .../confirmacion-borrado`.
- Módulos tocados y compartidos (users, access, access_requests, areas, migraciones, guardia, matriz): 1197 passed.
- Suite completa `python -m pytest -q -n auto` (una vez, con el código final): 4340 passed en 4 min 42 s.
- No verificado: PostgreSQL real (las llaves foráneas se reprodujeron con `PRAGMA foreign_keys` en SQLite; `FOR UPDATE` no actúa en SQLite); frontend (DIS-172).

## Impacto en elementos compartidos
| Elemento | Usado por |
|---|---|
| `authz.scoped_users`, `authz.can_manage_user` | aprobaciones, `GET /users` y estadísticas, asignar usuarios a un área, `PUT /users/<id>/areas`, auditoría, accesos |
| `user_loader` (`app/__init__.py`) | todas las rutas con sesión |
| Modelo `User` (4 columnas, `email_mostrado`) y migración 0027 | todo el backend |
| `access.manejadores.al_exito` / `al_fallo` | todos los trabajos de otorgar y revocar |
| Serializaciones de accesos y solicitudes | Mis accesos, inventario, Ejecuciones, bandeja de solicitudes (web) |
| `usuario_gestionado` (+`deletion_pending`, `deletion_error`) | `GET /users` y tipo `ManagedUser` (web, DIS-172) |
| `usuarios_inactivos` | purga por inactividad |
| `DELETE /users/<id>` | Gestión > Usuarios, incluido el borrado múltiple: hasta DIS-172 recibe `409 confirmacion_requerida` en cuentas con historial |

## Bitácora
- 2026-12-03: aprobada; diseño inicial con borrado del historial; el dueño cambió a baja lógica y a código solo con historial.

- Nota: una cuenta «eliminación pendiente» puede reactivarse con `PUT /users/<id>`; la baja se aplica igual al terminar las revocaciones (sin cambio, documentado).
