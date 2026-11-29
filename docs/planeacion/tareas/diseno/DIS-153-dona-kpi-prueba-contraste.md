# DIS-153 — DonaKpi: prueba automática de contraste y tooltip con tokens

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-11-27 / 2026-11-28 / 2026-11-28 |
| **Origen** | Hallazgo menor de auditor-accesibilidad (previo a DIS-146) |

## Cambios
- `frontend/tests/components/dona-kpi-contraste.test.ts` (nuevo): mide con WCAG las series `--color-indicador-*` de las donas (extraídas del código de `dona-kpi`, `-areas`, `-conectores`, `-estados`, `-usuarios`; incluye `PAR_DOS_SERIES`) contra `--color-panel-fill` (fondo de `Card`) en claro, `html.dark` y oscuro del sistema (≥ 3:1), y el texto del tooltip `--color-body-text` (≥ 4.5:1). Verifica que el tooltip no tenga colores ni px literales.
- `dashboard/dona-kpi.tsx`: tooltip con `var(--radius-md)`, `var(--text-xs)` y `var(--espacio-2) var(--espacio-3)` (antes `10px`, `12px`, `6px 10px`; padding pasa de 6/10 a 8/12 px). El grosor `1px` del borde se mantiene (no hay token).
- `tests/accesibilidad/texto-minimo.test.ts`: la regla de `fontSize` ahora reconoce `var(--text-*)` completo (antes cortaba en `)`).

## Mediciones (razón de contraste)
| Token | Claro (fondo 255 255 255) | Oscuro (fondo 22 27 38) |
|---|---|---|
| areas | 4.47 | 3.86 |
| plataformas | 5.17 | 3.33 |
| solicitudes | 3.19 | 5.41 |
| visitas | 3.74 | 4.60 |
| usuarios | 4.60 | 3.75 |
| pendientes | 5.02 | 8.02 |
| aprobadas | 3.77 | 6.79 |
| rechazadas | 4.83 | 3.57 |
| Texto del tooltip (≥ 4.5) | 17.75 | 15.81 |

Sin fallas de contraste: no se agregaron ni cambiaron tokens (VARIABLES.md y HISTORIAL.md sin cambios).

## Impacto en elementos compartidos
- `DonaKpi` (tooltip): cambio visual mínimo del padding; usos: las 4 KPI del Resumen de `/approvals`.
- Otros tooltips de recharts (`dashboard.tsx`, `grafica-barras.tsx`) conservan literales: fuera de alcance, queda como propuesta.

## Verificación
- `npm run typecheck` salida 0; `npm run lint` salida 0; `npx vitest run` salida 0 (ver bitácora).
- No verificado: captura visual de los temas (no se levantó la app).

## Bitácora
- 2026-11-28: implementada y cerrada.
