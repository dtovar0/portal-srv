# Conectores en código

> **¿Vas a crear un conector?** Sigue la guía paso a paso: [GUIA.md](GUIA.md). Este archivo es la referencia de la interfaz.

Cada plataforma que, además de su grupo del directorio, necesita un alta o una baja en otro sistema declara su conector en `conectores/conectores.yaml` y lo implementa como un **módulo Python** de esta carpeta. No se aceptan scripts de shell ni procesos externos.

## Archivos

| Archivo | Para qué |
|---|---|
| `conectores.example.yaml` | **Plantilla** versionada: una entrada por plataforma (esquema cerrado; instrucciones en sus comentarios) con valores de ejemplo |
| `conectores.yaml` | **Archivo real** de cada instalación, con las credenciales; no se versiona (`.gitignore`; el pre-commit lo rechaza). Se crea copiando la plantilla |
| `<script>.py` | Módulo con `otorgar`, `revocar`, `consultar` y, opcional, `validar_params` |
| `zabbix.py` | Ejemplo: usuarios de Zabbix 7.2 por JSON-RPC |
| `GUIA.md` | Cómo crear un conector nuevo: pasos, plantillas de script y de pruebas, lista de revisión |

Ruta del YAML: `CONNECTOR_SCRIPTS_FILE` (por omisión `conectores/conectores.yaml`). Los scripts siempre salen de esta carpeta. Sin archivo real no hay conectores en código (no es un error).

## Archivo real y credenciales (FNC-229)

```bash
cp conectores/conectores.example.yaml conectores/conectores.yaml
chmod 600 conectores/conectores.yaml
```

- El instalador lo crea desde la plantilla solo si no existe (600) y nunca pisa uno existente.
- `credencial` es **texto** (referencia del gestor: `.env` en dev, Vaultwarden en los demás) **o un objeto** `{token}`, `{usuario, password}` o `{usuario, token}` con los valores (esquema cerrado; texto de 4 a 512 caracteres).
- Un valor `<...>` es de plantilla sin llenar: una entrada activa con él queda mal configurada.
- Los valores nunca se muestran ni se registran (log, errores, `validar`, `probar`, `repr`).
- Si el archivo real tiene credenciales y lo leen grupo u otros, `flask conectores validar` lo avisa (salida 1) y el log lo advierte; no bloquea la ejecución.

## Vínculo con la plataforma

La clave del YAML es la `clave` de la plataforma (FNC-236), la misma de su grupo (`app-{clave}-{nivel}`): minúsculas, dígitos y `-`. Es independiente del nombre visible: renombrar la plataforma no desliga el conector. Solo el superadmin cambia la clave (no renombra los grupos del directorio).

## Interfaz del script

```python
def validar_params(params): ...   # opcional → {campo: mensaje}; vacío si es válido
def otorgar(ctx): ...             # da el acceso; ya estaba = sin_cambios
def revocar(ctx): ...             # quita el acceso; ya no estaba = sin_cambios
def consultar(ctx): ...           # sin cambios; presente=True/False
```

Devuelven un `ResultadoProveedor` (`app.modules.provisioning.providers`):

| Caso | Resultado |
|---|---|
| Éxito | `ResultadoProveedor(RESULTADO_EXITOSO)` |
| Ya estaba así | `ResultadoProveedor(RESULTADO_SIN_CAMBIOS)` |
| Consulta | `ResultadoProveedor(RESULTADO_EXITOSO, presente=True/False)` |
| Falla que se reintenta | `transitorio(MOTIVO_...)` |
| Falla que no | `permanente(MOTIVO_..., detalle)` |

Los motivos son los `MOTIVO_*` de `saneo.py`. El `detalle` es texto fijo corto: **nunca** el cuerpo de la respuesta ni datos del tercero.

## `ctx`

| Miembro | Qué es |
|---|---|
| `ctx.cuenta` | Correo de la cuenta del portal |
| `ctx.usuario` | uid de LDAP, buscado al pedirlo; sin uid termina la operación (nunca se usa el correo) |
| `ctx.nivel` | `usuario` o `admin` |
| `ctx.plataforma` | Clave de la plataforma |
| `ctx.params` | Copia de `params` del YAML |
| `ctx.credencial` | `.secreto` y `.usuario` (su `repr` los oculta; nunca se registra). Con valores en el YAML, `.secreto` es el `token` (o el `password`) y `.usuario` el `usuario`; `auth='bearer'` envía el token y `auth='basic'`, usuario y secreto |
| `ctx.http.solicitar(metodo, ruta, cuerpo=, consulta=, auth='bearer'\|'basic'\|None, aceptar=())` | HTTPS atado al `host` del YAML; devuelve `RespuestaScript(estado, datos)` |

`ctx.http`: lista blanca de hosts, IP pública con DNS fijado, TLS verificado, sin redirecciones, respuesta de hasta 64 KB, tiempos de `CONNECTOR_TIMEOUT_SECONDS`, hasta 10 llamadas por operación. Un fallo de red, HTTP, JSON o de uid lanza `FalloDeConector` y la operación termina con su resultado: el script no lo captura. La `ruta` es fija (`[A-Za-z0-9._~/:-]`); lo variable va en `consulta` (se codifica) o en `cuerpo` (`json.dumps`, ASCII).

## Regla: el script no abre conexiones por su cuenta

Todo acceso a la red pasa por `ctx.http`. Se revisa antes de importar (`revisar_codigo`) y lo vigila una prueba:

- Imports permitidos: `json`, `re`, `dataclasses`, `enum`, `collections`, `datetime`, `math`, y de `providers`, `saneo` y `tipos` solo `ResultadoProveedor`, `permanente`, `transitorio`, `MOTIVO_*` y `RESULTADO_*`. Nada de `socket`, `subprocess`, `requests`, `urllib`, `os`, `sys`, `importlib`.
- Prohibido: `eval`, `exec`, `compile`, `open`, `__import__`, `getattr`/`setattr`, atributos que empiezan con `_`.
- Es una barrera de revisión, no un *sandbox*: el script es código del repositorio y pasa por la revisión de cambios como cualquier otro.

## Comandos

- `flask conectores validar`: valida el YAML y los scripts; lista los problemas (salida 1 si hay).
- `flask conectores probar <clave> --correo <correo>`: ejecuta `consultar` contra el servicio real, sin modificar nada.

## Errores

Un error de configuración no detiene el portal: se registra en el log y esa plataforma queda sin conector; sus trabajos fallan con `conector_mal_configurado`. Si la plataforma no está en el YAML se usa el conector de la base de datos (compatibilidad).

## Validar la clave (FNC-226)
- `flask conectores validar` marca como **problema** una entrada `activo: true` cuya clave no coincide con la `clave` de ninguna plataforma (mal escrita o cambiada); si la entrada está inactiva, solo avisa.

## Zabbix (FNC-227)
- Los permisos no se configuran en el YAML: el script crea al usuario y llama a `user.provision`; Zabbix asigna rol y grupos por su mapeo de `app-zabbix-users`/`app-zabbix-admins`.
