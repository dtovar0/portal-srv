# DIS-172 — Eliminar usuario: código de confirmación y baja pendiente

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-03 (dueño, modo autónomo) |
| **Vínculos** | FNC-241 (contrato `usuarios-directorio` 4.0) |

## Alcance
- `DELETE /users/<id>`: `409 confirmacion_requerida` → diálogo con `resumen.accesos_activos`, pide el código con `POST /users/<id>/confirmacion-borrado` y lo escribe el usuario (se muestra en pantalla).
- `422 fields.codigo` → error en el campo; `202` → aviso «eliminación pendiente»; `200` → quitar la fila.
- Avisar que eliminar no quita el acceso por el IdP: quien siga en un grupo de Authelia entra como cuenta nueva (para sacarlo, quitarlo de los grupos o desactivar).
- Admin de área: `404` si la cuenta tiene accesos fuera de sus áreas.
- Lista: `deletion_pending` y `deletion_error` (motivo si una revocación falló).

## Implementación
- Sin historial (`200`): igual que antes, sin código ni pasos extra. Con historial: `DELETE` → `409 confirmacion_requerida` → `POST .../confirmacion-borrado` → `BajaConCodigoDialog` (`AlertDialog`, `Note`, `TextInput`): código visible, resumen «Se revocarán N accesos activos…», aviso SEG-03 (Authelia), cuenta regresiva y «Pedir otro código» al vencer; «Eliminar» solo con el código escrito vigente.
- `422 fields.codigo`: error en el campo con el mensaje del servidor y foco en él. Otros errores (404, `revocacion_fallida`...): toast de error, cierra y recarga.
- `202`: toast informativo «La cuenta quedará eliminada cuando terminen N revocaciones.».
- Lista (columna Estado): `Badge` warning «Eliminación pendiente» y, con `deletion_error`, línea de error con el motivo.
- Lote: salta las cuentas con historial («N cuentas tienen historial: elimínalas una por una para confirmar con código.») y un `202` no cuenta como eliminada.
- Archivos: `lib/baja-usuarios.ts`, `components/users/baja-con-codigo-dialog.tsx`, `users-list.tsx`, `lib/api.ts` (`deleteUser(id, codigo?)`, `requestUserDeletionCode`), `lib/types.ts` (`CodigoBaja`, `RespuestaBajaUsuario`, `deletion_*`). Sin tokens ni CSS nuevos.
- Admin de área con `404`: llega como error genérico con el mensaje del servidor.

## Verificación
- Pruebas: `tests/lib/baja-usuarios.test.ts`, `tests/components/users/baja-con-codigo-dialog.test.tsx`, `tests/components/users-list-baja.test.tsx` (13 en total; sin código, con código, 422, 202, lote mixto, vencimiento y renovación, insignias).
- `npm run typecheck` 0; `npm run lint` 0; `npm run build` 0; `npx vitest run` 0 (130 archivos, 3727 pruebas, antes de las correcciones del auditor; después se corrieron las pruebas de usuarios: 105 pasan).
- auditor-accesibilidad: contraste y tamaños AA en ambos temas sin fallas; 2 fallas de foco y 1 de anuncio corregidas (campo ya no se deshabilita al vencer; foco vuelve al campo tras renovar; región `status` siempre montada).
- No verificado: captura visual en tema claro/oscuro y móvil (no se levantó la app); revisión de `revisor`/`tester` como agentes aparte.

## Impacto en elementos compartidos
- `api.deleteUser` (`lib/api.ts`): firma ampliada con `codigo?`; solo la usan `users-list.tsx` y `lib/baja-usuarios.ts`.
- `ManagedUser` (`lib/types.ts`): campos opcionales `deletion_pending`, `deletion_error`.
- `impacto.py` solo detectó coincidencias de nombre (`remove`, `anunciar`, `icono`: locales de `users-list.tsx`); a validar: Gestión > Usuarios.

## Bitácora
- 2026-12-03: aprobada, implementada y cerrada.
