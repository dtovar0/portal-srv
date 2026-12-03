# DIS-173 — Modales: toast, errores de campo, «Clave» y altura estable

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-03 (dueño, modo autónomo) |

## Alcance
- Toast tapado/atenuado por el modal; error de campo sin altura; validar «Clave»; quitar los saltos del modal entre pasos sin desplazamiento interno.

## Implementación
- **Toast:** la capa era correcta (`z-60` existe en `tailwind.config.ts` y la región es hija de `body`, como el modal `z-50`; medido con `elementFromPoint`). Causa real: `bg-panel-fill/98` no existe en la escala de opacidad de Tailwind, no generaba CSS y la tarjeta quedaba transparente. Ahora `bg-panel-fill` (`toast.tsx`). Sin escala nueva de capas.
- **Error de campo (`Field`, `form.tsx`):** sin texto en línea. Borde rojo (`aria-invalid`), ícono `error` al final (`pointer-events-none`, `title`), mensaje visible con puntero o foco (`.nx-campo-error::after`, tokens del tooltip; WCAG 1.4.13: se descarta con Esc sin mover el foco ni cerrar el diálogo y sigue visible bajo el puntero) y texto `sr-only` fuera de la etiqueta enlazado con `errorId`/`aria-describedby` (sin `role="alert"`: lo anuncia el toast, DIS-089). Ningún formulario pasaba `error` a `Field`: usaban `FieldErrorNote`; se migraron 10 campos y `FieldErrorNote` queda para casillas, grupos y controles sin `Field`.
- **«Clave»:** `validate(..., { esAlta })` marca «Escribe el nombre o una clave.» (alta, vacía y `proponerClave(nombre)` vacío); el formato inválido usa el texto del contrato 1.7. En edición una clave vacía no bloquea.
- **Altura estable:** `Modal altoEstable="sm|md|lg"` (anclado arriba, `--modal-margen-superior`; sin tope 90vh; cuerpo con `--modal-cuerpo-alto-*`). `sm`, `md` y `lg` fuerzan la altura solo con 42, 51 y 53rem de alto (margen + cabecera 4.5rem + cuerpo + pie 5.125rem + margen; una prueba lo recalcula). Usado en `DirectoryAccountForm` (sm), `AreaForm` (md), `PlatformForm` (lg). `autoservicio-view` no es un modal (página) y no cambia.
- Tokens: ver `VARIABLES.md`/`HISTORIAL.md`. Catálogo: `03-reutilizacion.md`; comportamiento: `02-comportamiento.md`.

## Medido (Chromium, cuerpo natural por paso, igual en claro y oscuro; sin desplazamiento interno en ningún caso)
| Formulario | Paso 1 / 2 / 3 (px) | 1366×768 | 1440×900 y 1920×1080 |
|---|---|---|---|
| Cuenta | 474 / 414 | estable, sin scroll | estable, sin scroll |
| Área | 428 / 566 / 622 | paso 3 desplaza la página (802 px) | estable, sin scroll |
| Plataforma | 642 / 637 / 512 | pasos 1 y 2 desplazan la página (822/801 px) | estable, sin scroll |
- A 768 px de alto no se fuerza la altura de área ni plataforma: no caben (paso más alto + cabecera 72 + pie 82 + margen 16 > 768) y forzarla añadiría scroll a pasos que hoy caben. Ahí solo el modal se ancla arriba (cabecera e indicador fijos; los botones se mueven con el paso).

## Verificación
- `tests/components/modales-errores-y-capas.test.tsx` (capas, toast opaco, `Field`, clave, `altoEstable`, foco y orden); `campos-formulario`, `baja-con-codigo-dialog` ajustadas.
- `npm run typecheck` 0; `npm run lint` 0; `npm run build` 0; `npx vitest run` 0 (131 archivos, 3748 pruebas).
- Visto en navegador (claro y oscuro, 1366/1440/1920): toast opaco encima del modal, ícono de error, alturas medidas. No visto: el mensaje flotante `::after` (agregado tras la captura), móvil y los formularios de diálogo.
- auditor-accesibilidad: contrastes AA (ícono 6.57/8.88, borde 4.83/9.08, toast 17.75/15.81). Corregidas: mensaje no visible (ahora al foco/puntero), ícono que interceptaba clics, `div` dentro de `label`. Segunda pasada (Esc/1.4.13 y alto `sm`): sin fallas; tooltip 17.32/13.57.

## Impacto en elementos compartidos
- `Field` (`form.tsx`): ahora envuelve el control en un `span` y devuelve fragmento con el texto `sr-only`; lo usan ~25 formularios (ajustes, usuarios, áreas, plataformas, login, autoservicio, filtros). Sin error el marcado solo suma el `span`; validar visualmente.
- `Modal`: prop opcional, sin cambio si no se usa (30+ usos). Ajuste: el cuerpo conserva `min-h-0` sin la opción.
- `Toast`: solo el fondo de la tarjeta (todos los avisos).
- `FieldErrorNote`: sin cambios; ya no lo usan 10 campos.
- Mensaje de clave inválida (`MENSAJE_CLAVE_INVALIDA`) con el texto del contrato.

## Bitácora
- 2026-12-03: aprobada, implementada y cerrada.
