# DIS-167 — Formulario del conector `api`: parámetros de FNC-222

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Aprobada |
| **Creada / Aprobada** | 2026-12-01 (origen: FNC-222) |
| **Contrato** | `conectores-y-ejecuciones.md` 1.8 |

## Alcance (sin implementar)
- Permitir capturar en el formulario del conector (`ConnectorParamFields`, `PARAMETROS_POR_TIPO`, `construirParams`) los parámetros nuevos del tipo `api`: `por_nivel` (nivel → campos), operaciones como lista de hasta 3 pasos, y por paso `evaluar` (`error`, `error_sin_cambios`, `ausente_si_vacio`), `capturar` y `si_falta_captura`.
- Mostrar los errores `422 fields["params.<operación>.<paso>.<campo>"]` junto a cada campo (`claveDeError`).
- Reutilizar los componentes existentes; el rediseño visual lo hace el dueño.

## Depende de
- FNC-222 (backend, hecha). Hasta entonces el esquema nuevo se carga por la API.
