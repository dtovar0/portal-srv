# DIS-170 — Interruptor «Solo administradores» en el formulario de área

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-03 (dueño, modo autónomo) |
| **Vínculos** | FNC-235 (backend, `areas.solo_admin`); contrato `areas-y-roles` 3.6 |

## Alcance
- Paso 1 de `AreaForm`: `Toggle` «Solo administradores». Superadmin: editable. Admin de área: deshabilitado con «Solo el superadministrador puede cambiar esta opción.» (patrón de la casilla «Admin» del paso 3) y no se le envía `solo_admin`.
- Activarlo en un área existente: `ConfirmDialog` con el aviso del dueño al guardar (es cuando se revocan los accesos). Desactivarlo o en un alta, sin confirmación.
- Insignia «Solo admin» (`Badge` violeta con icono `escudo`) junto al estado, vía `EstadoBadgeBoton` (`soloAdmin`): las 10 variantes de `TarjetaArea` y la tabla de áreas.
- Errores: toast con el mensaje (`solo_superadmin` tiene texto en `area-errors.ts`).
- Fuera de alcance: backend, rediseño visual.

## Verificación
- `tests/components/area-form-solo-admin.test.tsx` (15): interruptor por rol, confirmación (texto exacto, cancelar, desactivar), no envío al admin, toast 403, insignia en las 10 variantes.
- `npm run typecheck` 0; `npm run lint` 0; `npx vitest run` 0 (126 archivos, 3685 pruebas); `npm run build` 0.
- auditor-accesibilidad: falla confirmada (violeta de tema sobre cabeceras oscuras o de color de 6 variantes, 1.1-3.0:1) corregida con `.nx-badge-solo-admin` (fondo opaco de `--color-superficie` + tinte violeta; 6.13 claro y 5.37 oscuro). Observación pendiente (no de esta tarea): `Toggle` sin `aria-describedby` (compartido).
- No verificado: captura visual (no se levantó la app).

## Impacto en elementos compartidos
- `EstadoBadgeBoton`: prop opcional `soloAdmin` (por omisión no cambia nada); usado en `tarjeta-area.tsx`, `areas-list.tsx`, `platform-card`/tabla de plataformas (sin la prop).
- `Area`/`AreaInput` (`lib/types.ts`): campo opcional `solo_admin`.

## Bitácora
- 2026-12-03: aprobada, implementada y cerrada.
