# Contrato — Conectores y ejecuciones de aprovisionamiento

| Campo | Valor |
|---|---|
| Versión | 1.13 (2026-12-03) |
| Proveedor | backend (FNC-051, FNC-222, FNC-224, FNC-229, FNC-052, FNC-061, FNC-062; base FNC-049, FNC-050) |
| Consumidores | web (FNC-069; pantallas DIS-022, DIS-018, DIS-140; DIS-167 para los parámetros de 1.8) |
| Solicitudes | — |

Convenciones comunes: [README.md](README.md). Cola: Redis + RQ (ADR-003). P9: los tipos `api` (FNC-051), `ssh` (FNC-052) y `bd` (FNC-053) ya tienen esquema de `params` (§ siguientes).

## Endpoints

| Método y ruta | Usuario | Admin (sus áreas) | Admin (ajena) | Superadmin |
|---|---|---|---|---|
| `GET /platforms/<id>/connector` | 403 | 403 | 403 | 200 |
| `PUT /platforms/<id>/connector` | 403 | 403 | 403 | 200 |
| `DELETE /platforms/<id>/connector` | 403 | 403 | 403 | 200 |
| `POST /platforms/<id>/connector/test` | 403 | 403 | 403 | 200 |
| `GET /provisioning/jobs` | 403 | 200 (sus áreas, lectura) | — (no aparecen) | 200 |
| `GET /provisioning/jobs/<id>` | 403 | 200 | 404 | 200 |
| `POST /provisioning/jobs/<id>/retry` | 403 | 403 (P10) | 403 | 200 |

Conectores: solo superadmin (SEC-CON-11).

## Conectores independientes (v1.6, FNC-213 / DIS-140)
Un conector se crea **sin plataforma** y después se **asocia** a una. Sigue siendo **uno por plataforma** (y una plataforma por conector). Solo superadmin (resto `403`, como arriba). Escrituras con la convención de siempre (JSON; campo fuera de lista → `400 campo_no_permitido`; `DELETE`, `test` y desasociar con cuerpo `{}`).

| Método y ruta | Respuesta |
|---|---|
| `GET /connectors` | `200 {"items": [ConnectorV2]}` ordenados por `name` (sin paginación) |
| `POST /connectors` | `201 {"status": "success", "connector": ConnectorV2}`; crea sin plataforma. Auditoría `conector_creado` |
| `GET /connectors/<id>` | `200 {"connector": ConnectorV2}`; inexistente → `404` |
| `PUT /connectors/<id>` | `200 {"status": "success", "connector": ConnectorV2}`; reemplaza los campos. Auditoría `conector_configurado` (solo si cambió algo) |
| `DELETE /connectors/<id>` | `200 {"status": "success"}`. Asociado con accesos vigentes en su plataforma → `409 plataforma_con_accesos`. Auditoría `conector_eliminado` |
| `PUT /connectors/<id>/platform` | Cuerpo `{"platform_id": int, "confirmar"?: bool}` (v1.7). Destino con accesos vigentes y sin `"confirmar": true` → `409 plataforma_destino_con_accesos` con `"accesos_vigentes": N` (se reintenta con `confirmar`); `confirmar` no booleano → `422 fields.confirmar`. `200 {"status": "success", "connector": ConnectorV2}`. Plataforma inexistente → `404`; la plataforma ya tiene **otro** conector → `409 plataforma_con_conector`; el conector está asociado a **otra** plataforma con accesos vigentes → `409 plataforma_con_accesos`; misma plataforma → `200` sin cambios. Auditoría `conector_asociado` |
| `DELETE /connectors/<id>/platform` | `200 {"status": "success", "connector": ConnectorV2}`. Sin plataforma → `409 conector_sin_plataforma`; con accesos vigentes → `409 plataforma_con_accesos`. Auditoría `conector_desasociado` |
| `POST /connectors/<id>/test` | Como `POST /platforms/<id>/connector/test`. Sin plataforma → `409 conector_sin_plataforma` |

Cuerpo de `POST` y `PUT /connectors[/<id>]`: los campos de `PUT /platforms/<id>/connector` (`type`, `host`, `port`, `params`, `credential_ref`, `active`) más:

| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `name` | string | Sí | 1–100 caracteres sin caracteres de control, recortado; único sin distinguir mayúsculas → `422` `fields.name`: "Ya existe un conector con ese nombre." |

- `credential_ref` no se repite entre conectores (misma regla de antes, ahora por conector).
- Cambiar `type` con accesos vigentes en la plataforma asociada → `409 plataforma_con_accesos`.

### `ConnectorV2`
```json
{ "id": 4, "name": "ERP usuarios", "platform_id": 12,
  "platform": { "id": 12, "name": "Contabilidad", "area_id": 3, "area": "Finanzas" },
  "type": "api", "host": "erp.ejemplo.local", "port": 443, "params": { "base_path": "/usuarios" },
  "credential_ref": "pokemon/contabilidad-api", "credential_status": "ok", "active": true,
  "updated_at": "2026-11-26T14:00:00Z" }
```
Sin asociar: `"platform_id": null, "platform": null`. `Connector` (rutas por plataforma) agrega `id` y `name`.

### Compatibilidad y efectos
- Las rutas `/platforms/<id>/connector` siguen: `PUT` crea el conector ya asociado con `name` = nombre de la plataforma (si choca, `"<plataforma> (<id de la plataforma>)"`); `DELETE` lo **elimina**.
- Borrar una plataforma **desasocia** su conector (queda sin plataforma), ya no lo borra.
- El ejecutor solo usa conectores asociados; uno sin plataforma no hace nada.
- `GET /platforms` sin cambios (`has_connector`).

## `PUT /platforms/<id>/connector` (crea o reemplaza)
| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `type` | `"api"` \| `"ssh"` \| `"bd"` | Sí | `noop` solo en dev y pruebas; tipo sin implementar → 422 |
| `host` | string | Sí | Nombre de host de la lista blanca del despliegue (SEC-CON-07; *Por confirmar* §12.11); IP literal → 422 |
| `port` | int | Sí | 1–65535 |
| `params` | object | Sí | Validado por el esquema del tipo; sin secretos |
| `credential_ref` | string | Sí | Referencia del ítem en Vaultwarden (ADR-005), ≤ 200; nunca el valor |
| `active` | boolean | No | Por defecto `true` |

- La plataforma debe tener `integration_type = "conector"` → si no, 409.
- Cambiar `host` invalida la verificación de la credencial (SEC-CON-07).
- Respuesta: `{"status": "success", "connector": Connector}`. Auditoría `conector_configurado`.

### `Connector`
```json
{ "platform_id": 12, "type": "api", "host": "erp.ejemplo.local", "port": 443,
  "params": { "base_path": "/usuarios" }, "credential_ref": "pokemon/contabilidad-api",
  "credential_status": "ok", "active": true, "updated_at": "2026-10-14T14:00:00Z" }
```
`credential_status`: `ok` \| `no_encontrada` \| `sin_verificar`. Nunca se devuelve el valor de la credencial.

## `params` del tipo `api` (FNC-051)
Esquema cerrado: una clave desconocida → `422` con `fields.params.<campo>`.
| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `base_path` | string | No | Empieza con `/`; letras, dígitos y `. _ ~ / : -`; sin `..`; sin marcas |
| `auth` | object | Sí | `esquema`: `bearer` (`Authorization: Bearer`), `basic` (`Authorization: Basic`, la credencial debe traer usuario) o `cabecera` (el secreto en la cabecera `nombre`; no puede ser `Host`, `Authorization`, `Content-Type`, etc.) |
| `por_nivel` | object | No (v1.8) | `{nivel: {campo: texto}}`: niveles `usuario`/`admin`; ≤ 10 campos por nivel (`[a-z][a-z0-9_]{0,29}`), los mismos en todos los niveles; valores de texto plano de 1 a 200 caracteres, sin llaves ni controles. Se usan como `{nivel.campo}` |
| `otorgar`, `revocar` | object o lista | Sí | Un **paso** o una lista de 1 a 3 pasos (v1.8). Paso: `metodo` (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`), `ruta` (misma regla que `base_path`, admite marcas), `consulta` (≤ 5 campos de texto con marcas), `cuerpo` (objeto JSON; solo con `POST`/`PUT`/`PATCH`; marcas solo en valores de texto; ≤ 4 niveles), `sin_cambios` (lista de estados 400–499 que cuentan como «ya estaba así»), y desde 1.8 `evaluar`, `capturar` y `si_falta_captura` |
| `consultar` | object o lista | No | Igual que `otorgar`; sin él, consultar da `consulta_no_disponible` (permanente) |

- Marcas permitidas (datos del servidor, nunca texto del usuario): `{correo}`, `{nivel}`, `{plataforma}` y, desde 1.8, `{usuario}`, `{nivel.campo}` y `{capturado.nombre}`. Cualquier otra, o una llave suelta → `422`.
- Ejemplo: `{"base_path": "/api/v1", "auth": {"esquema": "bearer"}, "otorgar": {"metodo": "POST", "ruta": "/usuarios", "cuerpo": {"email": "{correo}", "rol": "{nivel}"}}, "revocar": {"metodo": "DELETE", "ruta": "/usuarios/{correo}"}, "consultar": {"metodo": "GET", "ruta": "/usuarios", "consulta": {"email": "{correo}"}}}`.
- Salida: solo HTTPS; el host resuelve a IP públicas y se conecta a la IP validada; sin redirecciones; TLS validado (CA del sistema o `CONNECTOR_HTTP_CA_FILE`).
- Estados: 2xx éxito; `sin_cambios` (por defecto `[404, 410]` al revocar); 408, 425, 429, 500, 502, 503 y 504 transitorios; 3xx y el resto, permanentes. `consultar`: 2xx presente, 404 ausente.
- Motivos nuevos en la bitácora (mensaje genérico; detalle solo `HTTP <estado>`): `configuracion_invalida`, `valor_no_valido` (cuenta o nivel vacíos, `.`/`..` o con segmento así; `{correo}` sin `@`), `destino_no_permitido`, `tls_no_valido`, `http_rechazado`, `http_transitorio`, `red_no_disponible`, `redireccion_no_permitida`.

### Respuesta JSON, valores por nivel, `{usuario}` y pasos (v1.8, FNC-222)
Todo es opcional: un `params` anterior funciona sin cambios (no lee el cuerpo, no consulta LDAP). Errores de esquema: `422` con `fields["params.<operación>.<paso>.<campo>"]` (`<paso>` solo si la operación es lista; p. ej. `params.revocar.2.ruta`).

| Campo del paso | Tipo | Regla |
|---|---|---|
| `evaluar.error` | ruta | Si existe (y no es `null`) en una respuesta 2xx, la operación es un error permanente `http_rechazado` con detalle fijo `error de la API (código N)` (el `code` solo si es entero) |
| `evaluar.error_sin_cambios` | lista ≤ 10 de texto (≤ 100) o entero | Solo `otorgar`/`revocar` y con `error`. Un texto coincide (sin distinguir mayúsculas) dentro de cualquier texto del error (`message`, `data`…, ≤ 4 niveles) y un entero con cualquier número (p. ej. `code`); si coincide → `sin_cambios` |
| `evaluar.ausente_si_vacio` | ruta | Solo `consultar` y en su último paso. Lista vacía = ausente; con elementos = presente; si no es lista → `respuesta_no_valida` |
| `capturar` | `{nombre: ruta}` | ≤ 3 por paso (`[a-z][a-z0-9_]{0,29}`; un nombre no se repite entre pasos). Texto o entero de 1 a 100 caracteres, sin `/`, `\`, `?`, `#`, controles ni `.`/`..`; si no → `respuesta_no_valida` (no se llama al paso siguiente) |
| `si_falta_captura` | `error` (por omisión) \| `sin_cambios` | Solo con `capturar`. Captura inexistente: `error` → permanente `respuesta_no_valida`; `sin_cambios` → la operación termina como `sin_cambios` (en `consultar`, ausente) |

- **Rutas simples:** segmentos de `[A-Za-z0-9_-]` separados por `.` (≤ 6, ≤ 100 caracteres): clave de objeto o, si es número, índice de lista (`result.0.userid`). Sin JSONPath, comodines, filtros ni expresiones.
- **Marcas nuevas:** `{usuario}` es el uid de LDAP (`LDAP_USER_ATTR`) de la cuenta; se busca **al ejecutar**, por correo exacto, **solo si el paso la usa**; nunca se usa el correo como sustituto. Sin uid: `usuario_inexistente`, `persona_ambigua` o `directorio_no_configurado` (permanentes) o `directorio` (transitorio si el directorio no responde). `{nivel.campo}` toma `por_nivel[nivel de la operación][campo]` (solo campos declarados; nivel ausente en `por_nivel` → `valor_no_valido`). `{capturado.nombre}` solo en pasos posteriores al que lo captura. Todas se reemplazan en **una sola pasada** y con la misma codificación y validación (porcentaje en ruta y consulta; `json.dumps` en el cuerpo).
- **Pasos:** se ejecutan en orden; el primero que da `sin_cambios`, error o ausencia termina la operación; `consultar` devuelve el resultado del último paso. Un error transitorio repite la operación completa (los pasos deben ser idempotentes: consultar antes de borrar). El detalle de un fallo lleva ` (paso N)` si hay varios pasos.
- **Respuesta:** solo se lee el cuerpo si el paso tiene `evaluar` o `capturar`; hasta `MAXIMO_RESPUESTA_BYTES` (65536). JSON inválido, mayor que el límite o con valor capturado inseguro → permanente `respuesta_no_valida`. El cuerpo nunca se guarda; el `message` y el `data` del tercero no llegan a la bitácora.
- **Prueba** (`POST .../test`): ejecuta `consultar` con el formato nuevo; la cuenta consultada es la del superadmin, así que `{usuario}` exige que esté en el directorio y `{nivel.campo}` usa el nivel `usuario`.
- Motivo nuevo: `respuesta_no_valida`.
- Advertencias de configuración: `error_sin_cambios` coincide por subcadena en todo el error, así que un patrón amplio (p. ej. `not found`) en `revocar` puede dar por hecha una baja que falló; usa textos específicos. `si_falta_captura: "sin_cambios"` en `revocar` da la baja por hecha si la ruta de captura está mal: pruébala antes con `consultar`. Los valores de `por_nivel` no pueden ser `.`/`..` ni tener segmentos así.
- Web (DIS-167): el formulario del conector edita estos campos (`por_nivel` y cada paso con `evaluar`/`capturar` como JSON) y conserva todo al guardar; incluye la plantilla «Zabbix (JSON-RPC)».
- Fuera de alcance: cambio de nivel por conector (FNC-198).

#### Ejemplo: Zabbix 7.2 (alta y baja de usuarios por JSON-RPC)
Referencia de credencial `pokemon/zabbix-api` (token de API en el gestor; `Authorization: Bearer`, el campo `auth` del cuerpo ya no existe en 7.2). El login es por LDAP, por eso `user.create` no lleva `passwd`. Reemplaza `ROL_USUARIO`, `GRUPO_USUARIO`, `ROL_ADMIN` y `GRUPO_ADMIN` por los IDs reales (los da el dueño). Zabbix responde HTTP 200 también en los errores, por eso se evalúa `error`.
```json
{
  "auth": {"esquema": "bearer"},
  "por_nivel": {
    "usuario": {"rol": "ROL_USUARIO", "grupo": "GRUPO_USUARIO"},
    "admin": {"rol": "ROL_ADMIN", "grupo": "GRUPO_ADMIN"}
  },
  "otorgar": {
    "metodo": "POST", "ruta": "/api_jsonrpc.php",
    "cuerpo": {"jsonrpc": "2.0", "id": 1, "method": "user.create",
               "params": {"username": "{usuario}", "roleid": "{nivel.rol}",
                          "usrgrps": [{"usrgrpid": "{nivel.grupo}"}]}},
    "evaluar": {"error": "error", "error_sin_cambios": ["already exists"]}
  },
  "consultar": {
    "metodo": "POST", "ruta": "/api_jsonrpc.php",
    "cuerpo": {"jsonrpc": "2.0", "id": 1, "method": "user.get",
               "params": {"filter": {"username": "{usuario}"}, "output": ["userid"]}},
    "evaluar": {"error": "error", "ausente_si_vacio": "result"}
  },
  "revocar": [
    {"metodo": "POST", "ruta": "/api_jsonrpc.php",
     "cuerpo": {"jsonrpc": "2.0", "id": 1, "method": "user.get",
                "params": {"filter": {"username": "{usuario}"}, "output": ["userid"]}},
     "evaluar": {"error": "error"},
     "capturar": {"userid": "result.0.userid"}, "si_falta_captura": "sin_cambios"},
    {"metodo": "POST", "ruta": "/api_jsonrpc.php",
     "cuerpo": {"jsonrpc": "2.0", "id": 1, "method": "user.delete",
                "params": ["{capturado.userid}"]},
     "evaluar": {"error": "error"}}
  ]
}
```
El host (p. ej. `zabbix.ejemplo.local`) va en `host` del conector y debe estar en `CONNECTOR_ALLOWED_HOSTS`.

## Conectores en código (v1.9, FNC-224)
Decisión del dueño (2026-12-01): los conectores se configuran en el **repositorio**, no desde la web. La API, la tabla `platform_connectors` y los tipos `api`/`ssh`/`bd` siguen existiendo por compatibilidad (la pantalla la retira DIS-169); **no cambia ningún endpoint ni respuesta**.

- Fuente: `conectores/conectores.yaml` (ruta en `CONNECTOR_SCRIPTS_FILE`, por omisión `conectores/conectores.yaml`; FNC-229: es el archivo **real** de cada instalación, fuera de git, y el repositorio lleva la plantilla `conectores/conectores.example.yaml`; sin archivo real no hay conectores en código y no es un error) y un módulo Python por conector, `conectores/<script>.py`, con `otorgar(ctx)`, `revocar(ctx)`, `consultar(ctx)` y, opcional, `validar_params(params)`. Interfaz y reglas: `conectores/README.md`.
- Vínculo: la clave de cada entrada es la `clave` de la plataforma (FNC-236), la misma de su grupo del directorio (`cn=app-{plataforma}-{nivel}`, FNC-196); sin otra derivación.
- Esquema cerrado (clave desconocida o repetida = error): `script` (módulo de `conectores/`, `[a-z][a-z0-9_]*`, sin `.` ni `/`), `host` (v1.12, antes `destino`: el servidor de `CONNECTOR_ALLOWED_HOSTS`, con o sin `https://`; sin esquema = HTTPS; `http://` se rechaza; sin puerto, ruta ni IP), `credencial` (texto: referencia del gestor con las reglas de `credential_ref`; u objeto con valores, v1.11), `activo` (por omisión `false`), `params` (libre por script, sin claves de secreto; lo valida el script).
- Precedencia al ejecutar (`provider.py`): si la plataforma **está en el YAML**, manda el YAML (inactiva → `conector_no_disponible`; con problemas → permanente `conector_mal_configurado`); si **no está**, se usa el conector de la base de datos. Grupo LDAP primero y conector después, reintentos, bitácora, aviso de fallo y saneo no cambian. `conector_disponible` sigue la misma regla.
- Un error de configuración (YAML, entrada, script o `validar_params`) **no detiene el arranque**: se registra en el log y esa plataforma queda sin conector. Una entrada `activo: false` solo valida su estructura (sirve de ejemplo con valores de relleno).
- Seguridad: el script recibe un `ctx` con `cuenta`, `usuario` (uid de LDAP perezoso), `nivel`, `plataforma`, `params`, `credencial` (su `repr` la oculta) y un cliente HTTPS atado al `host` (lista blanca revalidada al ejecutar, IP pública, DNS fijado, TLS, sin redirecciones, respuesta ≤ 64 KiB, ≤ 10 llamadas, codificación de `api_http`). No se aceptan scripts de shell ni procesos externos; el código del script se revisa antes de importarlo (imports de lista cerrada, sin `eval`/`open`/`getattr`/atributos privados) y una prueba lo vigila.
- Vínculo seguro: solo el superadmin pone a una plataforma una `clave` que está en el YAML (`422 fields.clave`); la clave es única (`409 clave_en_uso`).
- Comandos: `flask conectores validar` (lista los problemas; salida 1 si hay) y `flask conectores probar <clave> --correo <correo>` (`consultar` real, sin cambios; sustituye el botón «Probar»).
- Motivo nuevo en la bitácora (mensaje genérico): `conector_mal_configurado`.
- Zabbix 7.2: `conectores/zabbix.py` (POST `/api_jsonrpc.php`, `Authorization: Bearer`; error JSON-RPC con HTTP 200 → error). FNC-227: los permisos los da el mapeo LDAP de Zabbix: `user.create` con `username` (uid LDAP) y `userdirectoryid` (`params.directorio`, obligatorio) y `usrgrps` (`params.grupo_base`), y después `user.provision`; «already exists» → re-aprovisiona y `sin_cambios` solo si el usuario está ligado a un directorio (si es cuenta local, error); `consultar` con `user.get`; `revocar` con `user.get` y `user.delete`.

### `credencial` con valores (v1.11, FNC-229)
Decisión del dueño (2026-12-02): el YAML lleva toda la información que el conector necesita, incluidas las credenciales «siempre y cuando se requiera». `conectores.example.yaml` (versionado) es plantilla con valores `<...>`; `conectores.yaml` es el real (`.gitignore`; el pre-commit lo rechaza); el instalador lo crea desde la plantilla solo si no existe (600).
- Formas de `credencial`: texto (referencia, sin cambios) u objeto `{token}`, `{usuario, password}` o `{usuario, token}`. Esquema cerrado: otra clave es error; valores texto de 4 a 512 caracteres sin controles.
- Hacia el script y los tipos: el mismo `Credencial` (`secreto` = token o password; `usuario`); `auth='bearer'` envía el token y `auth='basic'`, usuario y secreto. Sin cambios en `ctx`.
- Valor `<...>`: plantilla sin llenar; entrada activa → `conector_mal_configurado`; inactiva solo valida estructura.
- Los valores nunca se muestran ni se registran (log, mensajes, `validar`/`probar`, `repr`, bitácora). Archivo real con credenciales legible por grupo u otros: problema en `validar` (salida 1) y aviso en el log; no bloquea la ejecución.
- Sin cambios en endpoints, en los tipos `api`/`ssh`/`bd` ni en los conectores de la base de datos.

## `params` del tipo `ssh` (FNC-052)
Esquema cerrado: una clave desconocida → `422` con `fields.params.<campo>`.
| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `huellas` | lista de texto | Sí, salvo que el despliegue tenga `CONNECTOR_SSH_KNOWN_HOSTS_FILE` | 1–5 huellas `SHA256:<base64>` (`ssh-keygen -lf`) de la llave del host; varias para rotarla. Sin coincidencia → permanente `ssh_huella_no_coincide` (nunca se acepta una llave nueva) |
| `auth` | object | No | `metodo`: `llave` (por defecto) o `contrasena` (solo si la plataforma no admite llave). Usuario y secreto salen de la credencial del gestor (llave privada sin frase de paso o contraseña) |
| `otorgar`, `revocar` | object | Sí | `comando`: lista de 1–8 textos de letras, dígitos y `. _ / = : + -` (≤ 100), el primero una ruta absoluta sin `..`; `sin_cambios` (códigos de salida 1–255 que cuentan como «ya estaba así»); `transitorios` (códigos 1–255 que se reintentan; por defecto `[75]`). Un código no puede estar en dos listas |
| `consultar` | object | No | `comando` y `transitorios` como arriba; `ausente` (códigos que significan «sin acceso»). Sin él, consultar da `consulta_no_disponible` |

- Sin marcas: el comando es **fijo** y no lleva datos de la solicitud. Los datos viajan por la entrada estándar como **una línea JSON** `{"operacion": "otorgar", "correo": "...", "nivel": "...", "plataforma": "7"}` (ASCII, escapada con `json.dumps`).
- Se recomienda en el servidor un comando forzado (`command="..."`, `restrict` en `authorized_keys`) que lea esa línea; el comando enviado queda entonces como información.
- Valores del servidor no vacíos, sin caracteres de control, sin `.`/`..` ni segmentos así, y `{correo}` con `@`; si no → permanente `valor_no_valido` sin conectar.
- Ejemplo: `{"huellas": ["SHA256:..."], "otorgar": {"comando": ["/usr/local/bin/acceso", "otorgar"], "sin_cambios": [3]}, "revocar": {"comando": ["/usr/local/bin/acceso", "revocar"], "sin_cambios": [4]}, "consultar": {"comando": ["/usr/local/bin/acceso", "consultar"], "ausente": [1]}}`.
- Salida: el host resuelve a IP públicas y se conecta a la IP validada; sin agente, túneles, `ProxyJump` ni `ProxyCommand`; sin `ssh-rsa` (SHA-1) ni `ssh-dss`; la llave del host se verifica antes de enviar la credencial.
- Códigos: `0` éxito (`presente` al consultar); `sin_cambios`/`ausente`; `transitorios` y cierre sin código → transitorios; el resto, permanentes. La salida remota nunca se guarda: el detalle es solo `salida <n>`.
- Motivos nuevos en la bitácora (mensaje genérico): `ssh_huella_no_coincide`, `ssh_autenticacion_rechazada`, `ssh_comando_rechazado`, `ssh_comando_transitorio`, `ssh_salida_excesiva`; además se reutilizan `configuracion_invalida`, `valor_no_valido`, `destino_no_permitido`, `credencial_no_encontrada`, `red_no_disponible` y `tiempo_agotado`.

## `params` del tipo `bd` (FNC-053)
Esquema cerrado: una clave desconocida → `422` con `fields.params.<campo>`. Sin SQL libre: las sentencias son plantillas fijas con marcadores `%s` del driver; los valores van siempre como parámetros.
| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `motor` | string | Sí | `mysql` (MySQL y MariaDB) o `postgresql` |
| `base_datos` | string | Sí | Letras, dígitos, `_` y `-`; ≤ 64 |
| `otorgar`, `revocar` | object | Sí | `sentencia` (texto de una línea ≤ 500; `INSERT` o `UPDATE` al otorgar, `DELETE` o `UPDATE` al revocar; `UPDATE` y `DELETE` con `WHERE`), `parametros` (lista ≤ 10 de marcas, una por cada `%s`), `max_filas` (entero 1–10, por defecto 1: más filas afectadas se deshacen) |
| `consultar` | object | No | Igual, con `SELECT` y sin `max_filas`; sin él, consultar da `consulta_no_disponible` (permanente) |

- Marcas permitidas (datos del servidor): `correo`, `nivel`, `plataforma`; el valor viaja como parámetro del driver.
- La sentencia no puede tener `;`, comentarios (`--`, `#`, `/* */`), comillas, `\`, `$`, `?`, otro `%` que `%s`, ni palabras de definición, permisos, archivos o espera (`DROP`, `GRANT`, `OUTFILE`, `SLEEP`, `COPY`…).
- Ejemplo: `{"motor": "mysql", "base_datos": "erp", "otorgar": {"sentencia": "INSERT INTO usuarios (email, rol) VALUES (%s, %s) ON DUPLICATE KEY UPDATE rol = VALUES(rol)", "parametros": ["correo", "nivel"], "max_filas": 2}, "revocar": {"sentencia": "DELETE FROM usuarios WHERE email = %s", "parametros": ["correo"]}, "consultar": {"sentencia": "SELECT 1 FROM usuarios WHERE email = %s", "parametros": ["correo"]}}`.
- Salida: el host (siempre el de `host`, nunca de `params`) resuelve a IP públicas y se conecta a la IP validada; TLS siempre verificado (certificado y nombre del host; CA del sistema o `CONNECTOR_DB_CA_FILE`); transacción explícita con `rollback` ante error; tiempos `CONNECTOR_DB_TIMEOUT_SECONDS`.
- Resultado: filas afectadas > 0 éxito; 0 `sin_cambios`; más de `max_filas` → permanente `bd_filas_excesivas` (se deshace). `consultar`: fila presente / ausente, sin confirmar.
- Motivos nuevos en la bitácora (mensaje genérico; detalle solo un código, `MySQL <n>` o `SQLSTATE <xxxxx>`, nunca el texto del driver): `bd_autenticacion_rechazada`, `bd_operacion_rechazada`, `bd_operacion_transitoria`, `bd_filas_excesivas`; además reutiliza `configuracion_invalida`, `valor_no_valido`, `destino_no_permitido`, `tls_no_valido`, `red_no_disponible` y `credencial_no_encontrada` (la credencial debe traer usuario y secreto).

## `DELETE /platforms/<id>/connector`
- `409 plataforma_con_accesos` si hay accesos vigentes. Respuesta `{"status": "success"}`. Auditoría `conector_eliminado`.

## `POST /platforms/<id>/connector/test`
- Cuerpo JSON `{}` (`Content-Type: application/json`, convención de escrituras; sin JSON → `415`; cualquier campo → `400 campo_no_permitido`). Ejecuta `consultar` sin cambios. Respuesta `200`:
```json
{ "status": "success", "result": "ok", "message": "Conexión correcta." }
```
- Fallo: `200` con `"result": "error"` y mensaje genérico ("No se pudo conectar con la plataforma."); el detalle solo al log. Auditoría `conector_probado`.
- Actualiza `credential_status`: `ok` si la prueba tiene éxito; `no_encontrada` si la referencia no existe en el gestor; cualquier otro fallo no lo cambia.

## `GET /provisioning/jobs`
| Parámetro | Tipo |
|---|---|
| `status` | `pendiente` \| `en_ejecucion` \| `reintentando` \| `exitoso` \| `fallido` \| `cancelado` |
| `operation` | `otorgar` \| `revocar` |
| `provider` | `ldap` \| `conector` |
| `area_id`, `platform_id`, `user_id`, `access_id` | int |
| `from`, `to` | fecha ISO 8601 |
| `page`, `per_page` | int |

Orden: `created_at` descendente. Respuesta paginada de `Job` (sin `attempts`).

### `Job` (detalle con `attempts`)
```json
{ "id": 301, "status": "fallido", "operation": "otorgar", "provider": "conector",
  "access_id": 77, "user": { "id": 8, "name": "Ana Ruiz" }, "platform": { "id": 12, "name": "Contabilidad" },
  "area": { "id": 3, "name": "Finanzas" }, "attempts_count": 5, "max_attempts": 5,
  "next_attempt_at": null, "created_at": "2026-10-14T15:10:00Z", "finished_at": "2026-10-14T15:40:00Z",
  "attempts": [ { "n": 5, "started_at": "2026-10-14T15:39:58Z", "finished_at": "2026-10-14T15:40:00Z",
                  "result": "error_transitorio", "error": "Tiempo de espera agotado." } ] }
```
| Campo | Tipo |
|---|---|
| `attempts[].result` | `exitoso` \| `sin_cambios` \| `error_transitorio` \| `error_permanente` |
| `attempts[].error` | string \| null; saneado y truncado a 500, sin secretos (SEC-CON-10) |

## `POST /provisioning/jobs/<id>/retry`
- Sin datos: cuerpo JSON `{}` (`Content-Type: application/json`, convención de escrituras; sin JSON → `415`); cualquier campo → `400 campo_no_permitido`. Solo desde `fallido` → `pendiente`; el acceso vuelve a `en_proceso` o `revocando`.
- Un segundo reintento simultáneo, o un otorgar con una revocación posterior de su terna o con el acceso ya no fallido → `409 estado_invalido`.
- Respuesta: `{"status": "success", "job": Job}`. Auditoría `ejecucion_reintentada`.

## Aviso de fallo (P10, 2026-10-14)
- Al agotar reintentos: correo `aprovisionamiento_fallido` a los admins del área y al superadmin (respeta `pref_email_notifications`: respuesta del dueño 2026-10-15); auditoría `acceso_fallido` o `revocacion_fallida`.

## Errores
| HTTP | `code` | Mensaje |
|---|---|---|
| 409 | `plataforma_con_accesos` | Hay accesos vigentes con este conector. |
| 409 | `conector_concurrente` | Otra petición configuró este conector a la vez; vuelve a intentarlo. (`PUT` que crea; la restricción única de la plataforma) |
| 409 | `estado_invalido` | Solo se reintenta una ejecución fallida. |
| 409 | `plataforma_con_conector` | La plataforma ya tiene otro conector. (v1.6) |
| 409 | `conector_sin_plataforma` | El conector no está asociado a una plataforma. (v1.6) |
| 409 | `plataforma_destino_con_accesos` | La plataforma tiene accesos vigentes que no se dieron de alta con este conector; confirma para asociarlo. Trae `accesos_vigentes`. (v1.7) |
| 422 | `validacion` | `fields.host`: "Usa un nombre de host autorizado." · `fields.params.<campo>` según el tipo |

## Refresco
| Pantalla | Polling |
|---|---|
| Ejecuciones (lista y detalle) | Sí, mientras haya `pendiente`, `en_ejecucion` o `reintentando` |
| Configuración del conector | No |

## Datos simulados
```json
{ "items": [ { "id": 302, "status": "reintentando", "operation": "revocar", "provider": "ldap", "access_id": 70,
  "user": { "id": 9, "name": "Eva Mora" }, "platform": { "id": 5, "name": "Wiki" }, "area": { "id": 1, "name": "TI" },
  "attempts_count": 2, "max_attempts": 5, "next_attempt_at": "2026-10-14T16:02:00Z",
  "created_at": "2026-10-14T16:00:00Z", "finished_at": null } ], "page": 1, "per_page": 25, "total": 1 }
```

## Historial
| Versión | Fecha | Cambio |
|---|---|---|
| 1 | 2026-10-14 | Versión inicial (FNC-038) |
| 1 | 2026-10-19 | Aditivo (FNC-049): `status` `cancelado` (un otorgar en espera que una revocación posterior de la misma terna dejó sin efecto; final, no se reintenta) |
| 1 | 2026-10-15 | Redacción: P10 resuelto, el aviso de fallo respeta `pref_email_notifications` (FNC-048) |
| 1 | 2026-10-20 | Aclaración (FNC-062): reintento con cuerpo `{}` y casos de `409`; `from`/`to` sin zona en la hora local del proceso, como la auditoría |
| 1 | 2026-10-20 | Aclaración (FNC-061): `DELETE` y `POST .../test` con cuerpo `{}` (convención de escrituras; sin JSON → `415`; cualquier campo → `400 campo_no_permitido`); `PUT` con campo fuera de la lista → `400 campo_no_permitido`; plataforma o configuración inexistente → `404`; cambiar `type` con accesos vigentes → `409 plataforma_con_accesos`; `test` deja `credential_status` en `ok` o `no_encontrada` |
| 1.1 | 2026-10-21 | Aclaración (FNC-061, auditor-seguridad): `POST .../test` exige cuerpo `{}` (sin Content-Type JSON → `415`) y actualiza `credential_status`; error aditivo `409 conector_concurrente` en el `PUT` que crea |
| 1.2 | 2026-10-21 | Aditivo (FNC-051): esquema de `params` del tipo `api` (`422 fields.params.<campo>`) y 8 motivos nuevos en la bitácora de ejecuciones (incluye `valor_no_valido`, auditoría) |
| 1.3 | 2026-10-21 | Aditivo (FNC-052): esquema de `params` del tipo `ssh` (`422 fields.params.<campo>`) y 5 motivos nuevos en la bitácora de ejecuciones |
| 1.4 | 2026-10-26 | Aditivo (FNC-053): esquema de `params` del tipo `bd` (`422 fields.params.<campo>`) y 4 motivos nuevos en la bitácora de ejecuciones |
| 1.5 | 2026-11-24 | FNC-196 (dueño): el conector es un paso **adicional** a los grupos. Todo trabajo usa el proveedor `ldap` (grupo del nivel) y, si la plataforma tiene conector activo, después su `otorgar`/`revocar` (un solo trabajo; reintentos y estados iguales). Un fallo del conector deja el trabajo `fallido` con su error sin revertir el grupo. `PUT /platforms/<id>/connector` funciona en cualquier plataforma (retirado `409 plataforma_sin_conector`). El cambio de nivel solo cambia el grupo (rol por conector: FNC-198) |
| 1.6 | 2026-11-26 | FNC-213 (dueño): conectores independientes. `GET/POST /connectors`, `GET/PUT/DELETE /connectors/<id>`, `PUT/DELETE /connectors/<id>/platform` (asociar/desasociar), `POST /connectors/<id>/test`; campo `name`; errores `plataforma_con_conector` y `conector_sin_plataforma`; borrar una plataforma desasocia su conector. Rutas por plataforma conservadas |
| 1.7 | 2026-11-26 | FNC-215: asociar a un destino con accesos vigentes exige `confirmar: true` (`409 plataforma_destino_con_accesos` con `accesos_vigentes`); la auditoría `conector_asociado` guarda `accesos_vigentes_destino`; la baja de una plataforma emite `conector_desasociado`. Aditivo |
| 1.8 | 2026-12-01 | FNC-222 (dueño): el tipo `api` admite `por_nivel` y las marcas `{usuario}` (uid de LDAP), `{nivel.campo}` y `{capturado.nombre}`; `evaluar` (error en el JSON, `error_sin_cambios`, `ausente_si_vacio`), pasos encadenados (≤ 3) con `capturar` y `si_falta_captura`; motivo `respuesta_no_valida`; ejemplo de Zabbix 7.2. Aditivo: los `params` anteriores no cambian |
| 1.9 | 2026-12-01 | FNC-224 (dueño): conectores en código (`conectores/conectores.yaml` + módulos Python vinculados por la clave de grupo de la plataforma); manda el YAML y, si la plataforma no está, el de la base de datos; `flask conectores validar|probar`; motivo `conector_mal_configurado`; `conectores/zabbix.py`. Aditivo: sin cambios en endpoints |
| 1.11 | 2026-12-02 | FNC-229 (dueño): `credencial` del YAML acepta también valores (`token`, `usuario`, `password`); `conectores.yaml` pasa a ser el archivo real fuera de git y `conectores.example.yaml` la plantilla. Sin cambios en endpoints |
| 1.12 | 2026-12-03 | FNC-233 (dueño): en `conectores.yaml` el campo `destino` se llama `host` y acepta la URL con o sin `https://` (sin esquema = HTTPS; `http://` se rechaza porque la credencial viajaría en claro). Sin alias: no había conectores en producción. Sin cambios en endpoints |
| 1.10 | 2026-12-02 | FNC-227 (dueño): el script de Zabbix ya no usa `por_nivel`; crea y aprovisiona (`user.provision`) para que Zabbix aplique su mapeo de `app-zabbix-users`/`-admins`. FNC-226: `flask conectores validar` marca entradas activas sin plataforma. Sin cambios en endpoints |
| 1.13 | 2026-12-03 | FNC-236 (dueño): la clave de `conectores.yaml` se compara con `platform.clave` (campo propio, ver plataformas-integracion 1.6), no con el nombre: renombrar una plataforma ya no desliga su conector. Sin cambios en endpoints |
