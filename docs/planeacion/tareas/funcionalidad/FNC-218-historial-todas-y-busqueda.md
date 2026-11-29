# FNC-218 — Bandeja de solicitudes: `status=todas` y búsqueda `q` (historial)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-11-27 / 2026-11-27 / 2026-11-28 (pedido del dueño: «Ver todo» como historial con filtros y buscador) |
| **Contrato** | `solicitudes.md` 1.7 |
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

## Cierre (orquestador, 2026-11-28)
- La sesión que la implementó se cortó sin commit (último cambio 2026-11-27 02:25). Se retomó a pedido del dueño: commit, integración con develop, contrato 1.7 y fila del tablero.
- auditor-seguridad (2026-11-28): aprobado. Bajas sin explotación: `LIKE %…%` sin índice (si crece el volumen, límite de peticiones o mínimo de 2-3 caracteres en `q`); `lower()` de Python vs. BD puede no coincidir en `İ`/`ß` (solo funcional, nunca fuera de alcance).
- Límite (decisión del dueño 2026-11-28): `todas`, `aprobada` y `rechazada` → últimos 7 días (`created_at`) y máximo 50 (lo que se alcance primero); `pendiente` completo. Constantes `HISTORIAL_DIAS`/`HISTORIAL_MAXIMO` en `tipos.py`. 6 pruebas nuevas (fallaron antes del cambio).
