# FNC-240 — Pruebas del backend en paralelo

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | infra |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (pedido del dueño) |

## Cambios
- `requirements-dev.txt`: `pytest-xdist==3.8.0` (solo desarrollo).
- `pytest -n auto`: suite completa ~4-6 min con 12 núcleos (antes ~27 min en serie). `pytest` sin `-n` sigue igual.
- `tests/connectors/test_api_pasos.py`: `test_el_ejemplo_de_zabbix_pasa_la_validacion_completa` usa la fixture `app` (sin ella dependía de que otra prueba registrara los tipos de conector antes).
- `docs/backend/README.md`: cómo correrla y la regla de no depender del orden.

## Pruebas
- `pytest -n auto`: 4304 passed (5 min 55 s). Antes del arreglo: 1 failed (la prueba dependiente del orden), también fallaba sola en serie.
