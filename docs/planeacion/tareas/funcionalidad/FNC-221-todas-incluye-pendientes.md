# FNC-221 — «Todas» del Historial incluye todas las pendientes

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-11-29 (dueño: «Todas» no englobaba pendientes, aprobadas y rechazadas) |
| **Contrato** | `solicitudes.md` 1.8 |

## Causa
- FNC-218 limitaba «Todas» a lo creado en los últimos 7 días, también las pendientes; con datos de octubre solo aparecían 2 de 22.

## Cambio (decisión del dueño 2026-11-29)
- `GET /access-requests/inbox?status=todas`: pendientes siempre (sin corte por fecha) + aprobadas y rechazadas de los últimos `HISTORIAL_DIAS` días; tope `HISTORIAL_MAXIMO` sin cambio.
- `aprobada`, `rechazada` y `pendiente` sin cambio.
- Prueba de regresión en `tests/access_requests/test_historial.py` (falló antes del cambio).

## Impacto en elementos compartidos
- Solo la bandeja; alcance por rol sin cambio.
