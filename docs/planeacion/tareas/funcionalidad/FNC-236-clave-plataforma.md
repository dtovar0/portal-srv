# FNC-236 — Clave técnica de la plataforma (`clave`)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (pedido del dueño) |

## Problema
- El DN de los grupos y la clave del conector de `conectores.yaml` salían del nombre visible: renombrar desligaba el conector.

## Cambios
- `Platform.clave` (50, única, NOT NULL): `[a-z0-9]` y `-` sueltos. `grupos.derivar_dn` usa la clave; `scripts_catalogo.clave_de` compara con `platform.clave`.
- API: `clave` en lectura y escritura. Al crear se propone `identificador(nombre)` si no llega. `PUT`: solo superadmin (`403 clave_solo_superadmin`; reenviar la actual no cuenta); `409 clave_en_uso`; `422 fields.clave` (formato, sin propuesta posible o clave de un conector en código si el actor no es superadmin). Cambiar la clave agrega el aviso `clave_sin_renombrar_grupos`; no toca los DN.
- Migración `0026` (`down_revision` provisional `0024`; pasa a `0025` al integrar): relleno desde el `cn` del grupo de usuarios sin `app-` ni sufijo de nivel; si no, `identificador(nombre)`; colisiones con `-2`, `-3`.
- Docs: contratos `plataformas-integracion` 1.6 y `conectores-y-ejecuciones` 1.13, `conectores/README.md`, `GUIA.md`, `conectores.example.yaml`.

## Impacto en elementos compartidos
- `Platform` (modelo y `to_dict`: campo `clave` nuevo), `grupos.derivar_dn` (3.er parámetro: clave), `scripts_catalogo.clave_de` y `plataformas_con_clave`, `POST/PUT /platforms`.

## Verificación
- `tests/platforms/test_clave_plataforma.py`, `tests/test_migracion_0026_clave_plataforma.py`; resultados completos en la bitácora.

## Bitácora
- 2026-12-03: implementada. Tarea web vinculada: DIS-171 (formulario).
