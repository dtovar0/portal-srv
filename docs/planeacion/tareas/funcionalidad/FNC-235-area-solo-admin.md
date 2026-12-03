# FNC-235 — Áreas «solo admin»

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (pedido del dueño, modo autónomo) |
| **Genera →** | DIS-170 (web: interruptor en el formulario de área) |

## Decisiones del dueño
- Con `solo_admin`, ven el área el superadmin y los admins de ESA área; los demás no.
- Oculta en todo (portada, catálogo, áreas, plataformas); solicitar → rechazo; por ID → 404 `no_encontrado`.
- Al activar: se revocan los accesos de quien no es superadmin ni admin del área (mecanismo de FNC-152).
- Desactivar no restaura nada. Solo el superadmin cambia el interruptor. Auditoría con `add_audit_log`.

## Cambios
- `Area.solo_admin` (Boolean, NOT NULL, falso) y migración `0025` (id `0025`, `down_revision` `0024`, mismo formato que 0024).
- `areas/visibilidad.py` (nuevo): regla única; usada por `scoped_areas`, `scoped_platforms`, catálogo de solicitudes y `/me`.
- `access/area_solo_admin.py` (nuevo): al activar, `revocar_por_salida(..., motivo='area_solo_admin')` (parámetro `motivo` nuevo, por omisión el de FNC-152) y cierre de pendientes.
- `approvals.cerrar_por_sistema` (nuevo): no existía rechazo sin actor; reutiliza `_tomar_pendiente` y `_auditar` (audita como `sistema`; `decided_by` nulo).
- `areas/api.py`, `validacion.py`, `helpers.py`: campo `solo_admin` en POST/PUT, `403 solo_superadmin` si lo cambia un admin de área; detalle de la auditoría `area_editada` con conteos.
- Contratos `areas-y-roles` 3.6 y `solicitudes` 1.9; `docs/backend/README.md` y catálogo de reutilización.

- Revisor: otorgamiento directo y por migración a un no admin → `rules.validar_otorgamiento` da `fuera_de_alcance` (también cubre `aprobar`); accesos `en_proceso` que se confirman tras activar → `revocar_si_quedo_oculto` en `manejadores.al_exito`; `GET /users` filtra las áreas ocultas (`areas_visibles`).
- Auditor de seguridad: quitar a un admin de un área «solo admin» daba 500 (regreso a `usuario` rechazado) y dejaba accesos; ahora `area_admin_sync` revoca todos sus accesos en el área (motivo `area_solo_admin`) y no hay regreso a `usuario`. Pruebas de managed-areas y cambio de rol.

## Decisiones y pendientes
- Cierre de solicitudes por el sistema sin aviso al solicitante (no revelar el área).
- Una cuenta `admin_area` inactiva no cuenta como admin y pierde sus accesos automáticos al activar.
- Re-auditoría (SEG-20261203-01): la respuesta de `PUT /users/<id>/areas` filtra las áreas ocultas con `areas_para_perfil`; prueba que falla sin la corrección.
- Un `admin_area` inactivo cuenta como no admin (`no_admin` exige `is_active`) y pierde sus accesos al activar; prueba.
- Carrera al activar: `validar_otorgamiento` relee el área con `with_for_update` y el `PUT` que activa bloquea la fila del área (PostgreSQL; SQLite lo ignora). No probado con concurrencia real.
- Riesgo aceptado: la responsiva muestra los estados de transición (`revocando`/`fallo_revocacion`); es transitorio e historial propio.
- Pendiente: solicitudes pendientes de quien deja de administrar el área no se cierran (solo accesos).
- Pendiente (baja): el acceso `en_proceso` queda `activo` un instante antes de revocarse; la revalidación previa al conector queda como mejora.
- Pendiente: DIS-170 (web), la crea el orquestador.

## Puntos de visibilidad
| Punto | Resultado |
|---|---|
| `GET /areas`, `/stats` (áreas, plataformas, desglose) | `scoped_areas` filtrado |
| `GET /platforms`, `/favorites`, visita, favorito, `platform_access_required` | `scoped_platforms` filtrado (404 por ID) |
| `GET /access-requests/catalog`, `POST /access-requests` | `catalogo._consulta` filtrado (404) |
| `GET /me` (`areas`) y contexto de responsiva | `areas_para_perfil` (`GET /me`) |
| Inicio (`home/services`), inventario, bandeja | Ya limitados a áreas administradas: sin cambio |
| `GET /me/access`, `/access-requests/mine` | Historial propio: sin cambio (decisión: sus accesos quedan `revocado` y sus pendientes `rechazada`) |

## Impacto en elementos compartidos
- `authz.scoped_areas`, `authz.scoped_platforms` (todo lo que lista áreas o plataformas), `catalogo._consulta`, `revocar_por_salida` (parámetro opcional), `approvals._auditar` (parámetro opcional), modelo `Area.to_dict` (campo nuevo).
- Sin cambio de comportamiento mientras `solo_admin` sea falso.

## Verificación
- `python -m pytest -q tests/access/test_area_solo_admin.py tests/test_migracion_0025_area_solo_admin.py`: 29 passed (más `tests/access` completo en verde).
- Suite completa `python -m pytest -q`: 4252 passed, código de salida 0 (27 min).
- No verificado: migración en PostgreSQL real (producción); se usa `batch_alter_table` y `server_default` portables.

## Bitácora
- 2026-12-03: implementada y documentada.
