# Contrato — Plataformas: tipo de integración y grupos por nivel

| Campo | Valor |
|---|---|
| Versión | 1.7 (2026-12-03) |
| Proveedor | backend (FNC-046, FNC-055, FNC-185, FNC-196) |
| Consumidores | web (FNC-069; pantalla DIS-017) |
| Solicitudes | — |

Convenciones comunes: [README.md](README.md). Cambia `POST /platforms`, `PUT /platforms/<id>` y la forma de `Platform`. `DELETE /platforms/<id>` cambia en 1.2 (FNC-144, sección propia). Sin cambios: visitas y favoritos.

## Endpoints

| Método y ruta | Usuario | Admin (sus áreas) | Admin (ajena) | Superadmin |
|---|---|---|---|---|
| `POST /platforms` | 403 | 201 | 404 (`area_id` ajena) | 201 |
| `PUT /platforms/<id>` | 403 | 200 (sin DN de grupos) | 404 | 200 |
| `GET /platforms`, `GET /platforms/<id>` | Ver FNC-063 | 200 | según FNC-063 | 200 |

## Campos nuevos de `Platform` (respuesta)
| Campo | Tipo | Nota |
|---|---|---|
| `clave` | string | Clave técnica única (1.6, FNC-236): `[a-z0-9]` y `-` sueltos, sin `-` al inicio o fin, ≤ 50. Fuente de los DN de grupos (`{plataforma}`) y del conector de `conectores.yaml`; `name` es solo visible |
| `integration_type` | `"ldap"` \| `"conector"` | Obligatorio. Desde 1.5 es **informativo** (compatibilidad): no decide el aprovisionamiento; el conector existe si `has_connector` |
| `ldap_group_user_dn` | string \| null | Grupo del nivel `usuario`; toda plataforma lo tiene (derivado si no se indica); null solo si no hay directorio configurado (tipo `conector` heredado) |
| `ldap_group_admin_dn` | string \| null | Grupo del nivel `admin`; igual que el anterior |
| `groups_status` | `"ok"` \| `"no_existe"` \| `"sin_verificar"` | Resultado de la comprobación en el directorio |
| `groups_location` | `"activos"` \| `"inactivos"` \| `"parcial"` | Dónde están hoy los grupos LDAP: `inactivos` = movidos a `LDAP_GROUPS_INACTIVE_BASE_DN` (plataforma o área inactiva); `parcial` = uno movido y otro no (FNC-163) |
| `groups_move_status` | `null` \| `"pendiente"` \| `"hecho"` \| `"fallido"` | Estado del traslado de grupos (worker); `null` = nunca se pidió o la función está apagada (FNC-163) |
| `has_connector` | boolean | Hay conector configurado y activo; es un paso **adicional** a los grupos, cualquiera sea `integration_type` (ver conectores-y-ejecuciones.md) |
| `active_grants` | int | Accesos vigentes (definición en accesos.md) |

- `user_ids` deja de exponerse; `PUT /platforms/<id>/users` responde `410 endpoint_retirado` (FNC-065, ver README.md).
- Plataformas heredadas: tras la migración 0005 quedan `integration_type: "ldap"` con ambos DN `null` y `groups_status: "sin_verificar"`; se editan sin completarlos y el superadmin define sus grupos (FNC-046).
- `ldap_group_*_dn` es siempre la ubicación **original**; con los grupos en inactivos (`groups_location != "activos"`) o el traslado sin cerrar, cambiar tipo o grupos en `PUT` responde `409 grupos_en_inactivos` (FNC-163; `docs/operacion/GRUPOS-INACTIVOS.md`).
- `direct_link` y `logo_url` guardados que no cumplan la regla de entrada se devuelven `null` (FNC-046).
- Los demás campos de `Platform` no cambian.

## Entrada (`POST` y `PUT`, lista blanca)
| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `name` | string | Sí en POST | 2–100 |
| `clave` | string | No | Formato de la salida; si no llega al crear, se propone del nombre (minúsculas, sin acentos, `-`). En `PUT` **solo superadmin** (`403 clave_solo_superadmin`; reenviar la actual no cuenta). Única (`409 clave_en_uso`). Una clave de `conectores.yaml` solo la pone el superadmin (`422`, `fields.clave`) |
| `description` | string | Sí en POST | 1–1000 |
| `area_id` | int | Sí en POST | Área en alcance del actor; se lee de la BD |
| `direct_link` | string \| null | No | Solo `https://`, ≤ 255 (SEC-SES-10) |
| `logo_url` | string \| null | No | Solo `https://`, ≤ 255 |
| `icon`, `bg_color`, `text_color`, `status` | string | No | Igual que hoy |
| `integration_type` | `"ldap"` \| `"conector"` | Sí en POST | — |
| `ldap_group_user_dn` | string | No | **Solo superadmin** (SEC-LDAP-05); admin → 403 `dn_solo_superadmin` |
| `ldap_group_admin_dn` | string | No | **Solo superadmin**; distinto del de usuario |

- 1.6 (FNC-236, dueño): los DN se derivan de la `clave` (no del nombre); renombrar no cambia nada técnico. Cambiar la clave no renombra los grupos ni los DN guardados: la respuesta trae el aviso `clave_sin_renombrar_grupos`.
- Si no llegan los DN, el backend los **deriva** de la convención de las variables `LDAP_*` del `.env` (ADR-004, FNC-043). Desde 1.5, con `LDAP_PLATFORM_GROUP_TEMPLATE` vacía se usa `cn=app-{plataforma}-{nivel}` (plural `users`/`admins`) y ya no hay `422` por «sin convención».
- 1.5 (FNC-196, dueño): toda plataforma da acceso por el grupo de su nivel (`app-{plataforma}-{nivel}`), con o sin conector. Una plataforma `conector` ya acepta y deriva DN (antes `422`). Sin directorio configurado, solo `integration_type: "conector"` sin DN se guarda sin grupos; con DN pedidos, `422`. El grupo que no existe se crea al otorgar (`LDAP_PROVISIONING_AUTO_CREATE_GROUPS`, por omisión activa).
- Si a una plataforma le faltan los DN (p. ej. heredada), al otorgar un acceso se derivan y se guardan; la migración `0021` rellena los existentes si `LDAP_GROUPS_BASE_DN` está en el entorno.
- Todo DN se valida bajo la OU de grupos de plataforma, comparando RDN normalizados (SEC-LDAP-04) → si no, 422.
- Si el grupo no existe en el directorio, la plataforma se guarda y la respuesta trae un aviso (los grupos los crea el administrador del directorio en v1).
- Cambiar `integration_type`, los DN o la `clave` con `active_grants > 0` → 409.
- Cambiar `area_id` → 409 solo con accesos vigentes que no sean `admin_de_area`. Los automáticos se resincronizan en la misma transacción: los de quien no administra la nueva área pasan a `revocando` (motivo `ya_no_administra_el_area`) y los admins de la nueva reciben el suyo de nivel `admin` `en_proceso` (FNC-055, FNC-185; decisión del orquestador, pendiente de validar en la prueba de concepto).

### Alta por un admin (decisión del dueño, P6)
En la misma transacción:
1. Crea la plataforma → auditoría `plataforma_creada` (actor: admin X; "admin X dio de alta la plataforma Y").
2. Otorga acceso a todos los admins del área (incluido el creador) (origen `admin_de_area`, nivel `admin`) → auditoría `acceso_otorgado` con actor `sistema` ("sistema dio permisos de acceso a admin X").
3. Encola el aprovisionamiento (accesos.md, estado `en_proceso`).

- El superadmin tiene acceso por defecto: su alta no genera acceso automático.
- Todos los admins del área reciben el acceso automático de nivel `admin` (FNC-185; antes `usuario`); al quitarle el área a un admin su acceso baja a `usuario` y lo conserva (FNC-185; antes se revocaba).
- No lo recibe un admin inactivo. Desde 1.5 ya no hay plataformas «sin grupo»: los DN faltantes se derivan y el admin recibe `admin` de inmediato (FNC-196; antes una `ldap` sin grupo `usuario` no recibía acceso y sin `ldap_group_admin_dn` quedaba en `usuario`).

## Salida
```json
{
  "status": "success",
  "platform": { "id": 12, "name": "Contabilidad", "area_id": 3, "integration_type": "ldap",
    "ldap_group_user_dn": "cn=contabilidad-usuario,ou=finanzas,ou=plataformas,dc=ejemplo,dc=local",
    "ldap_group_admin_dn": "cn=contabilidad-admin,ou=finanzas,ou=plataformas,dc=ejemplo,dc=local",
    "groups_status": "no_existe", "has_connector": false, "active_grants": 1 },
  "warnings": [ { "code": "grupo_no_existe", "message": "El grupo de nivel usuario no existe en el directorio." } ]
}
```
`warnings`: arreglo, vacío si no hay avisos.

## Errores
| HTTP | `code` | Mensaje |
|---|---|---|
| 403 | `dn_solo_superadmin` | Solo el superadmin define los grupos del directorio (también al cambiar `integration_type` en `PUT`). |
| 409 | `plataforma_con_accesos` | No se puede cambiar el tipo, los grupos ni el área con accesos vigentes. |
| 409 | `grupos_iguales` | Los grupos de usuario y admin deben ser distintos. |
| 409 | `grupo_en_uso` | «El grupo <rdn> ya lo usa otra plataforma (de esta u otra área); los grupos no pueden repetirse.» Trae `fields` con el campo del DN que choca (`ldap_group_user_dn` o `ldap_group_admin_dn`) (1.7) |
| 409 | `clave_en_uso` | «Ya existe una plataforma con la clave «zabbix» (grupos app-zabbix-users / app-zabbix-admins en el directorio); los grupos no pueden repetirse aunque sea otra área. Usa otra clave.» Sin directorio se omite el paréntesis. Trae `fields.clave` con el mismo texto; no nombra la plataforma ni el área ajenas (1.7) |
| 409 | `plataforma_con_accesos` | También al cambiar la `clave` con accesos vigentes (1.6). |
| 403 | `clave_solo_superadmin` | Solo el superadmin cambia la clave de la plataforma. |
| 422 | `validacion` | `fields.direct_link`: "Usa una dirección https://." · `fields.ldap_group_user_dn`: "El grupo debe estar en la OU de plataformas." · `fields.clave`: "Usa solo minúsculas, números y guiones (sin espacios, sin guion al inicio o al final ni dobles), hasta 50 caracteres." (también si el nombre no permite proponerla, o es de un conector en código) |

- Directorio sin respuesta al verificar: no es error; se guarda con `groups_status: "sin_verificar"` y aviso `directorio_no_disponible`.

## `DELETE /platforms/<id>` (1.2, FNC-144)
- Quién: quien administra la plataforma (`platform_manage_required`).
- `409 plataforma_con_accesos` si tiene accesos vigentes (`en_proceso`, `activo`, `fallido`, `revocando`, `fallo_revocacion`): primero se retiran.
- Sin accesos vigentes: borra la plataforma, sus solicitudes (también las pendientes), sus accesos `revocado` y su conector; los trabajos se conservan con `platform_id` y `access_id` en NULL.
- Auditoría `ELIMINAR PLATAFORMA: <nombre>` con `before`: `solicitudes_pendientes`, `solicitudes_retiradas`, `accesos_revocados_retirados`, `trabajos_desligados`.

## Refresco
- Sin polling; recarga tras cada escritura propia.

## Datos simulados
```json
[ { "id": 12, "name": "Contabilidad", "description": "ERP contable", "area_id": 3, "area_name": "Finanzas",
    "integration_type": "conector", "ldap_group_user_dn": null, "ldap_group_admin_dn": null,
    "groups_status": "sin_verificar", "has_connector": true, "active_grants": 4, "status": "Activo" } ]
```

## Historial
| Versión | Fecha | Cambio |
|---|---|---|
| 1 | 2026-10-14 | Versión inicial (FNC-038) |
| 1 | 2026-10-19 | Aditivo (FNC-046): nota de plataformas heredadas (0005), URL guardadas no válidas como `null`, `409 grupo_en_uso`; cambiar `integration_type` en `PUT` solo superadmin (`403 dn_solo_superadmin`) |
| 1.1 | 2026-10-20 | FNC-055: cambiar `area_id` ya no da 409 por accesos `admin_de_area` (se resincronizan); sin acceso automático para admins inactivos ni plataformas `ldap` sin grupo (decisión del orquestador, pendiente de validar en la PoC). Sin cambios de forma |
| 1.2 | 2026-11-17 | FNC-144: `DELETE /platforms/<id>` con `409 plataforma_con_accesos` y limpieza del historial cerrado |
| 1.3 | 2026-11-19 | FNC-163: aditivo `groups_location` y `groups_move_status`; `409 grupos_en_inactivos` en `PUT`; el cambio de `status` de plataforma o área (`PUT /areas/<id>`) mueve los grupos por el worker |
| 1.4 | 2026-11-24 | FNC-185 (dueño): el acceso automático del admin es de nivel `admin`; al dejar de administrar baja a `usuario` y se conserva. Sin cambios de forma |
| 1.5 | 2026-11-24 | FNC-196 (dueño): grupos siempre y conector adicional. `integration_type` informativo; las plataformas `conector` aceptan y derivan DN; plantilla por omisión; `409 plataforma_sin_conector` retirado de `PUT /platforms/<id>/connector`. Sin cambios de forma |
| 1.6 | 2026-12-03 | FNC-236 (dueño): campo `clave` (lectura y escritura) como fuente única de los DN de grupos y del conector; `403 clave_solo_superadmin`, `409 clave_en_uso`, aviso `clave_sin_renombrar_grupos`. Migración 0026 rellena las existentes. Aditivo |
| 1.6 | 2026-12-03 | FNC-236 (auditoría): cambiar la `clave` con `active_grants > 0` da `409 plataforma_con_accesos`; carrera en la unicidad → `409 clave_en_uso`. La migración 0026 rellena con `identificador(name)` (sufijo a todas las repetidas). Sin cambios de forma |
| 1.7 | 2026-12-03 | FNC-236 (dueño): los grupos son únicos sin importar el área; `409 clave_en_uso` y `409 grupo_en_uso` dicen qué grupo choca (sin datos de otras áreas) y traen `fields` para marcar el campo. Aditivo |
