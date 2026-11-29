# FNC-218 — Bandeja de solicitudes: `status=todas` y búsqueda `q` (historial)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-11-27 (pedido del dueño: «Ver todo» como historial con filtros y buscador) |
| **Cliente** | DIS-156 (web) |

## Cambios
- `GET /access-requests/inbox`:
  - `status=todas`: sin filtro de estado; orden más reciente primero (como las decididas). `pendiente` sigue por defecto y la más antigua primero.
  - `q`: busca sin distinguir mayúsculas en nombre y correo del solicitante y nombre de la plataforma; `%`/`_` literales; reglas de `leer_filtros` (≤ 100, sin caracteres de control) → `400 parametro_invalido`.
  - Se combina con `area_id`, `platform_id` y el alcance del actor (sin cambio de permisos).
- `tipos.py`: `ESTADO_TODAS`.
- Pruebas: `tests/access_requests/test_historial.py` (fallaron 8/10 antes del cambio).

## Seguridad
- Sin cambio de alcance: la consulta parte de `approvals.bandeja(actor)`. LIKE con `autoescape`, sin SQL dinámico.

## Impacto en elementos compartidos
- Solo el endpoint de la bandeja; lo usan `SolicitudesPanel` (sin cambios de parámetros) y el historial (DIS-156).
