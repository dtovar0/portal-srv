# DIS-171 — Campo «Clave» en el formulario de plataforma

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-03 (dueño, modo autónomo) |
| **Vínculos** | FNC-236 (backend, `Platform.clave`); contrato `plataformas-integracion` 1.7; rama desde `dis/DIS-170` |

## Alcance
- Paso 1 de `PlatformForm`, tras Nombre: `TextInput` «Clave» con la ayuda del contrato (`AYUDA_CLAVE`, `FieldHint`).
- Alta: se propone del nombre (`proponerClave`) hasta que se edita a mano (vaciarla reanuda la propuesta); vacía no se envía.
- Edición: solo el superadmin la cambia y solo se envía si cambió; el admin de área la ve de solo lectura con la nota «Solo el superadmin puede cambiarla.».
- Validación local `^[a-z0-9]+(-[a-z0-9]+)*$`, ≤ 50 (`platform-payload.ts`).
- Errores (`platform-save-errors.ts`): `clave_en_uso` y `grupo_en_uso` marcan los `fields` y vuelven al paso 1; 422 con `fields.clave` igual; `clave_solo_superadmin` y `plataforma_con_accesos` por toast. `grupo_en_uso`: el control de grupos no está en el formulario, el toast lleva el mensaje.
- Aviso `clave_sin_renombrar_grupos`: lo muestra `PlatformSaveNotice` como cualquier `warning`.
- Tabla de plataformas: la clave en texto pequeño junto al nombre (sin columna nueva).
- Fuera de alcance: backend.

## Verificación
- `tests/components/platform-form-clave.test.tsx` (12).
- `npm run typecheck` 0; `npm run lint` 0; `npx vitest run` 0 (127 archivos, 3697 pruebas); `npm run build` 0.
- auditor-accesibilidad: sin fallas confirmadas (`text-label` 7.69 claro / 5.83 oscuro sobre superficie; `readOnly`, `aria-describedby`, `aria-invalid` correctos). Se quitó el `title` duplicado de la clave en la tabla.
- No verificado: captura visual (no se levantó la app).

## Impacto en elementos compartidos
- `describeSaveError`/`CAMPOS_DEL_FORMULARIO` (`platform-save-errors.ts`): usados solo por `platform-form.tsx` y `platform-admin`; `grupo_en_uso` ahora devuelve `fields`.
- `validate`/`buildPayload` (`platform-payload.ts`): solo `platform-form.tsx`.
- `columnasPlataformas` (`platform-columns.tsx`): tabla de Plataformas.
- `Platform`/`PlatformInput` (`lib/types.ts`): campo opcional `clave`.

## Bitácora
- 2026-12-03: aprobada, implementada y cerrada.
