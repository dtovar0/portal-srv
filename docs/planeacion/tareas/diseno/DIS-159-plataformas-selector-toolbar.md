# DIS-159 — Plataformas: filtro de estado de Áreas con `SelectorToolbar`

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-11-28 / 2026-11-28 (dueño) / 2026-11-28 |
| **Rama** | `dis/DIS-159-plataformas-selector-toolbar` |

## Cambios
- `platform-admin.tsx`: el filtro «Estado» de la barra de Áreas es `SelectorToolbar` (Todos, Activas, Inactivas); conserva página 1 al cambiar, destacado si no es «Todos» y los puntos de color (vía `adorno`).
- Se quitó el estado `menuEstadoAbierto`, su ref y su manejo de clic fuera/Escape; el efecto queda solo para el menú «Cuadrícula» (panel). Cuadrícula y Diseño no se migraron.
- `selector-toolbar.tsx`: prop opcional `adorno?: ReactNode` por opción (botón y opción); sin adorno el aspecto no cambia.
- Nombre accesible: «Filtrar las áreas por estado» (valor en `aria-describedby`); antes «Filtrar por estado: actual …».
- Pruebas: `platform-admin.test.tsx` (usa las ayudas de `selector-toolbar.ts`; fallaron antes del cambio).

## Impacto en elementos compartidos
- `SelectorToolbar` (nueva prop opcional): lo usan Historial (`approvals-inbox-toolbar.tsx`) y Plataformas > Áreas. Historial no pasa `adorno`: sin cambio.
- Cambios menores visibles en Áreas: menú `w-60` (antes `w-48`), punto de color de 8 px también en el botón (antes 6 px), foco con anillo en las opciones.
- Las vistas de `platforms-sidebar-view.tsx` y `user-requests-table.tsx` siguen con su filtro a mano (fuera de alcance; candidatas a otra tarea).

## Verificación
- `npm run typecheck` 0, `npm run lint` 0, `npx vitest run` 3757/3757 (salida 0).
- Tema claro/oscuro y móvil: no se vio en pantalla; solo tokens ya usados (`bg-success`, `bg-warning`).

## Corrección de auditor-accesibilidad
- El punto ámbar (`bg-warning`) daba 1.99-2.15:1 en claro y el verde 2.98:1 sobre la opción elegida (falla previa, ahora en el componente compartido). Los puntos usan `bg-success-text` y `bg-warning-text`: 4.29:1 o más en botón, opción y opción elegida, en los dos temas.
- Prueba `platforms/estado-areas-contraste.test.ts` (mide con los tokens). tsc 0, eslint 0, vitest 3764/3764 (salida 0).
