# DIS-167 — Formulario del conector `api`: parámetros de FNC-222

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada** | 2026-12-01 (origen: FNC-222) |
| **Contrato** | `conectores-y-ejecuciones.md` 1.8 |

## Alcance
- Permitir capturar en el formulario del conector (`ConnectorParamFields`, `PARAMETROS_POR_TIPO`, `construirParams`) los parámetros nuevos del tipo `api`: `por_nivel` (nivel → campos), operaciones como lista de hasta 3 pasos, y por paso `evaluar` (`error`, `error_sin_cambios`, `ausente_si_vacio`), `capturar` y `si_falta_captura`.
- Mostrar los errores `422 fields["params.<operación>.<paso>.<campo>"]` junto a cada campo (`claveDeError`).
- Reutilizar los componentes existentes; el rediseño visual lo hace el dueño.

## Depende de
- FNC-222 (backend, hecha). Hasta entonces el esquema nuevo se carga por la API.

## Implementación
- `por_nivel`: campo JSON (grupo «Valores por nivel») con validación local; filas campo → valor no se hicieron (decisión: JSON es más claro y no crea un componente nuevo; el dueño rediseña).
- Pasos: `otorgar.pasos` (1 a 3) en el estado; paso 1 conserva las claves de siempre y los demás `op.paso2.*`/`op.paso3.*`; botones «Agregar paso» y «Quitar el paso N». Lo escrito en un paso quitado se conserva en pantalla pero no se envía.
- Por paso: método, ruta, consulta, cuerpo, `sin_cambios`, `evaluar.error`, `evaluar.error_sin_cambios` (JSON: admite textos y enteros), `evaluar.ausente_si_vacio` (solo consultar, último paso), `capturar` (JSON) y `si_falta_captura` (solo con `capturar`).
- Sin pérdida: `valoresDesde` aplana las listas de pasos y `construirParams` las arma de nuevo; una lista de 1 paso se guarda como objeto (equivalente). Prueba de ida y vuelta con el ejemplo de Zabbix.
- Errores 422: `params.revocar.2.ruta` (pasos desde 1) → campo `revocar.paso2.ruta` (`claveDeError`).
- Validación local extra: `{capturado.x}` solo si un paso anterior lo captura; marcas nuevas admitidas en la ruta.
- Pistas con las marcas y la regla de `{capturado.x}`.
- Plantilla «Zabbix (JSON-RPC)» (`connector-plantillas.ts`): rellena params y `pokemon/zabbix-api`; reemplaza lo del formulario y no guarda hasta «Guardar conector». Encajó sin tocar el catálogo de tipos.
- Ningún campo pide secretos.

## Verificación
- `npm run typecheck` 0; `npm run lint` 0; `npx vitest run` 0 (127 archivos, 3830 pruebas). Las 12 pruebas nuevas de `connector-api-pasos.test.tsx` fallaban antes del cambio.
- No verificado: captura visual en tema claro/oscuro, móvil y escritorio (no se levantó la app); contraste y área táctil solo por clases (`min-h-12`, tokens existentes).
- Pendiente de cierre: `auditor-accesibilidad` y `revisor`.

## Impacto en elementos compartidos
- Modificados: `connector-params.ts` (`CampoParametro.paso`, `GrupoId`, `claveDeError`, `valoresDesde`, `construirParams`), `connector-param-fields.tsx`, `connector-form.tsx`. Los usan `ssh` y `bd` y `connector-panel`/`connectors-admin` (sin cambio de comportamiento; pruebas de DIS-042 en verde).

## Corrección de auditor-accesibilidad
- Al quitar el paso 2 el botón «Quitar» desaparecía y el foco caía en `body`: ahora va a «Agregar paso» (`useId`). Prueba de regresión (falló antes del cambio). tsc 0, eslint 0, vitest 3830/3830 (salida 0).
