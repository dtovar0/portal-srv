# DIS-169 — Quitar la pantalla de Conectores de la web

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-01 (decisión del dueño) |
| **Vínculos** | FNC-224 (conectores en `conectores/conectores.yaml` y scripts Python, otra rama) |

## Alcance
- Los conectores dejan de configurarse desde la web. Se quita solo la pantalla; la API y la tabla quedan, sin uso desde la web.
- Fuera de alcance: backend; la bitácora `/admin/jobs` (se conserva).

## Implementación
- Menú: sin «Conectores» (`nav-items.ts`).
- Retirado: `app/admin/connectors/`, `components/connectors/connector-*` y `connectors-admin.tsx` (11 archivos), `lib/access/connectors.ts` (`connectorsApi`), mocks y tipos `Connector*`.
- Conservado: `job-*` y `jobs-*` (bitácora), `usePolling`, tipos `Job*`.
- Plataformas: el botón «Configurar conectores» (enlace a la pantalla retirada) se sustituye por «Los conectores se configuran en el código (`conectores/conectores.yaml`)». No había `ConnectorPanel` en Plataformas; `integration_type = 'conector'` no cambia.
- `/admin/connectors` da el 404 estándar (`app/not-found.tsx`); el proyecto no tiene patrón de redirecciones.
- Texto de `ModalTransicionAdmin` sin «conectores».
- Pruebas de contraste: se retiran los pares de la insignia de credencial (el componente ya no existe).

## Verificación
- Nuevas (fallaban antes): menú sin «Conectores» y Plataformas sin el enlace (`integracion-sin-conectores.test.tsx`, `navegacion-por-rol.test.tsx`).
- `npm run typecheck` 0; `npm run lint` 0; `npx vitest run` 0 (125 archivos, 3669 pruebas); `npm run build` 0.
- No verificado: captura visual (no se levantó la app).

## Impacto en elementos compartidos
- `impacto.py`: casi todo son homónimos de pruebas/backend. Reales: tipos `Connector*` (types.ts) y `MOCK_CONNECTOR*` retirados (sin otros usos en web); `PlatformIntegrationFields` (solo `platform-form.tsx`); `ModalTransicionAdmin` (su prueba pasa).

## Bitácora
- 2026-12-01: aprobada, implementada y cerrada.
