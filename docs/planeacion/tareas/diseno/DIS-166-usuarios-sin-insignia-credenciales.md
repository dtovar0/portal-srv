# DIS-166 — Gestión > Usuarios: sin insignia de credenciales

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-01 (captura del dueño) |

## Cambios
- `users-list.tsx`: la columna Estado ya no muestra «Credenciales enviadas/pendientes» (FNC-139).
- El resultado del envío se sigue avisando por toast al crear la cuenta (`directory-account-form.tsx`, `avisoDeCredenciales`): éxito si se enviaron, aviso si quedaron pendientes. Sin cambios ahí.
- Prueba en `users-list.test.tsx` (falló antes del cambio).

## Impacto en elementos compartidos
- Ninguno: `ETIQUETA_CREDENCIALES` sigue en `estado-entrega.ts` (lo usa `users/user-card.tsx`, sin importadores hoy).
