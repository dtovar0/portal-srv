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
- Migración `0026` (`down_revision` provisional `0024`; pasa a `0025` al integrar). Relleno (auditor-seguridad H1): `identificador(name)` recortado a 50 (`plataforma` si queda vacío), que es la ligadura actual del conector; **no** se usa el `cn` del grupo y los DN no cambian. Si varias dan la misma clave, **todas** reciben sufijo `-1`, `-2`... (por id, saltando claves tomadas) y ninguna se queda con la base, así la entrada del YAML sigue sin dueño; se registran en el log de Alembic (id y clave).
- `PUT` que cambia la clave con accesos vigentes: `409 plataforma_con_accesos` (H2; era FNC-238, Hecha dentro de esta tarea).
- Importación masiva y carga demo generan una clave única con sufijo `-2`, `-3` (`grupos.clave_unica`), igual en `dry_run` y real (H3).
- Carrera: `IntegrityError` de la clave en el guardado de `POST`/`PUT` → rollback y `409 clave_en_uso` (H5).
- Docs: contratos `plataformas-integracion` 1.6 y `conectores-y-ejecuciones` 1.13, `conectores/README.md`, `GUIA.md`, `conectores.example.yaml`.

## Impacto en elementos compartidos
- `Platform` (modelo y `to_dict`: campo `clave` nuevo), `grupos.derivar_dn` (3.er parámetro: clave), `scripts_catalogo.clave_de` y `plataformas_con_clave`, `POST/PUT /platforms`.

- Mensajes (pedido del dueño): `409 clave_en_uso` dice qué grupos chocan (derivados con la configuración actual; sin directorio se omiten) y `409 grupo_en_uso` el RDN; ambos con `fields` del campo; sin nombrar la plataforma ni el área ajenas (el RDN de un grupo no es secreto: ya lo ve cualquier admin en la API de plataformas de su alcance y en el directorio).
- FNC-239 (Hecha dentro de esta tarea): el sufijo (migración 0026 y `clave_unica`) salta las claves de `conectores.yaml`, leídas con `claves_en_codigo()` del catálogo de la app; si la migración no puede cargarlo, avisa y sigue: correr `flask conectores validar` tras `db upgrade`.

## Riesgo aceptado
- H4: un admin de área puede enumerar claves ajenas por `409 clave_en_uso`; ya ocurría con el nombre y con `grupo_en_uso`. No se cambia.

## Verificación
- `tests/platforms/test_clave_plataforma.py`, `tests/test_migracion_0026_clave_plataforma.py`; resultados completos en la bitácora.

## Bitácora
- 2026-12-03: implementada. Tarea web vinculada: DIS-171 (formulario).
