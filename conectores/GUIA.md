# Guía: cómo crear un conector nuevo

Paso a paso para agregar el conector de una plataforma. La referencia de la interfaz (`ctx`, resultados, reglas) está en [README.md](README.md); el ejemplo completo es [zabbix.py](zabbix.py).

## 0. ¿Hace falta un conector?

| La plataforma… | Qué hacer |
|---|---|
| Inicia sesión por LDAP/Authelia y crea al usuario sola con su grupo (JIT) | **Nada**: basta el grupo `app-{clave}-users/admins` que ya maneja el portal |
| Inicia sesión por LDAP pero el usuario debe existir antes | Conector: crear y borrar el usuario; los permisos, del grupo LDAP si la plataforma los mapea (como Zabbix) |
| Tiene usuarios propios, sin LDAP | Conector: crear, borrar y asignar permisos por API |

Regla: si la plataforma puede leer el permiso del grupo LDAP, **no lo repitas** en el conector.

## 1. Datos que necesitas

| Dato | Dónde se obtiene | Dónde va |
|---|---|---|
| Clave de la plataforma | Nombre en el portal en minúsculas, sin acentos, `-` entre palabras («Mesa de Ayuda» → `mesa-de-ayuda`) | Clave de la entrada del YAML |
| URL de la API (`https://servidor`, sin ruta) | Documentación o admin de la plataforma | `host` del YAML y `CONNECTOR_ALLOWED_HOSTS` |
| Credencial (token o usuario y contraseña) | Admin de la plataforma; con el mínimo permiso para crear, consultar y borrar usuarios | `credencial` del archivo real `conectores/conectores.yaml` (ver 2) |
| Métodos de la API | Documentación oficial: crear, buscar por nombre de usuario, borrar | El script |
| Identificador del usuario | Normalmente el uid de LDAP (`ctx.usuario`); si la plataforma usa correo, `ctx.cuenta` | El script |

## 2. Credencial y host

Hay **dos archivos**, como `.env.example` y `.env`:

| Archivo | Versionado | Contenido |
|---|---|---|
| `conectores/conectores.example.yaml` | Sí | **Plantilla**: valores de ejemplo (`"<TOKEN_DE_API>"`), nunca datos reales |
| `conectores/conectores.yaml` | **No** (`.gitignore`; el pre-commit lo rechaza) | **Archivo real** de cada instalación, con las credenciales de verdad |

Se crea copiando la plantilla y dejándolo en modo 600 (el instalador lo hace solo si no existe):

```bash
cp conectores/conectores.example.yaml conectores/conectores.yaml
chmod 600 conectores/conectores.yaml
```

`credencial` admite dos formas (una por entrada):

| Forma | Ejemplo | Cuándo |
|---|---|---|
| Valores en el archivo real | `{token: "abc..."}`, `{usuario: "u", password: "p"}` o `{usuario: "u", token: "t"}` | Lo normal: la instalación lo llena |
| Referencia del gestor (texto) | `pokemon/<clave>-api` | Si prefieres `.env` (dev) o Vaultwarden (staging y producción) |

- Con valores: esquema cerrado (solo `token`, `usuario` y `password`), cada uno texto de 4 a 512 caracteres; `ctx.credencial.secreto` es el token (o el password) y `ctx.credencial.usuario` el usuario, igual que con la referencia. `auth='bearer'` envía el token; `auth='basic'`, usuario y secreto.
- Un valor `<...>` es de plantilla sin llenar: una entrada **activa** con él queda mal configurada (`conector_mal_configurado`).
- Con referencia: la variable es `CONNECTOR_CREDENTIAL_POKEMON_<CLAVE>_API` (mayúsculas, `-` y `/` → `_`; `…__USUARIO` si es *basic*) en dev, o el ítem *login* de Vaultwarden en los demás entornos.
- Los valores nunca se muestran ni se registran. Si el archivo real tiene credenciales y lo leen grupo u otros, `flask conectores validar` lo avisa y el log lo advierte.
- Nunca pongas valores reales en la plantilla, el script, una prueba ni un commit.
- Host: agrégalo a `CONNECTOR_ALLOWED_HOSTS` (`.env` en dev; configuración del servidor en los demás entornos).

## 3. Rama y tarea

- Tarea `FNC-###` aprobada en el tablero y rama `fnc/FNC-###-conector-<clave>` desde `develop` (lineamientos del proyecto).

## 4. Escribe el script

Archivo `conectores/<script>.py` (minúsculas, dígitos y `_`). Plantilla para una API REST con token *bearer*:

```python
"""Conector de <Plataforma> <versión> por su API REST (FNC-###).

Qué hace: crea el usuario con el uid de LDAP al otorgar, lo busca al consultar
y lo borra al revocar. Los permisos <los da su mapeo LDAP | los asigna este
script según `params`>.

`params` (los valida `validar_params`; sin otras claves):
    <campo>: "<valor>"   # qué es
"""
import re

from app.modules.provisioning.providers import (ResultadoProveedor,
                                                permanente)
from app.modules.provisioning.saneo import (MOTIVO_HTTP_RECHAZADO,
                                            MOTIVO_RESPUESTA_NO_VALIDA)
from app.modules.provisioning.tipos import (RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)

RUTA_USUARIOS = '/api/v1/users'
ID = re.compile(r'[0-9]{1,12}')      # forma del id de la plataforma
YA_EXISTE = 409                      # estado que la API usa para «ya existe»
PARAMETROS = ()                      # claves admitidas en `params`


def validar_params(params):
    """`{campo: mensaje}`; vacío si los `params` son válidos."""
    return {clave: 'Campo no admitido.' for clave in params
            if clave not in PARAMETROS}


def _buscar(ctx):
    """`(id o None, error o None)`."""
    respuesta = ctx.http.solicitar('GET', RUTA_USUARIOS,
                                   consulta={'username': ctx.usuario})
    datos = respuesta.datos
    if not isinstance(datos, list):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    if not datos:
        return None, None
    ident = datos[0].get('id') if isinstance(datos[0], dict) else None
    if not isinstance(ident, str) or not ID.fullmatch(ident):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return ident, None


def otorgar(ctx):
    respuesta = ctx.http.solicitar('POST', RUTA_USUARIOS,
                                   cuerpo={'username': ctx.usuario},
                                   aceptar=(YA_EXISTE,))
    if respuesta.estado == YA_EXISTE:
        return ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
    return ResultadoProveedor(RESULTADO_EXITOSO)


def consultar(ctx):
    ident, error = _buscar(ctx)
    if error is not None:
        return error
    return ResultadoProveedor(RESULTADO_EXITOSO, presente=ident is not None)


def revocar(ctx):
    ident, error = _buscar(ctx)
    if error is not None:
        return error
    if ident is None:
        return ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
    # El id ya se validó con `ID`; el cliente rechaza además caracteres
    # inseguros en la ruta.
    ctx.http.solicitar('DELETE', f'{RUTA_USUARIOS}/{ident}')
    return ResultadoProveedor(RESULTADO_EXITOSO)
```

### Reglas al escribirlo

| Regla | Por qué |
|---|---|
| Toda llamada a la red va por `ctx.http.solicitar` | Lista blanca, IP pública, TLS y sin redirecciones; un `import` de red hace fallar la carga |
| Imports: solo `json`, `re`, `dataclasses`, `enum`, `collections`, `datetime`, `math`, y los nombres `ResultadoProveedor`, `permanente`, `transitorio`, `MOTIVO_*`, `RESULTADO_*` | La revisión estática rechaza el resto |
| Sin `eval`, `exec`, `open`, `getattr`/`setattr`, `globals`, `.format(...)` ni atributos que empiecen con `_` | Prohibidos por la revisión; usa f-strings |
| Lo variable va en `consulta` o `cuerpo`; en la ruta, solo ids ya validados con `re.fullmatch` | Evita inyección en la URL (el cliente también lo valida) |
| Otorgar y revocar son **idempotentes**: «ya existe» y «no existe» = `sin_cambios` | Un reintento repite la operación completa |
| Consulta antes de borrar; nunca borres por coincidencia parcial | Solo se borra el usuario exacto |
| No adoptes cuentas que no son del portal (p. ej. locales) | Se borrarían al revocar |
| El `detalle` de un error es texto fijo; nunca el cuerpo ni el mensaje de la API | La bitácora no debe guardar datos del tercero |
| No captures `FalloDeConector` (red, HTTP, JSON, uid) | El portal lo convierte en el resultado correcto |
| Los permisos, del grupo LDAP si la plataforma los mapea | Una sola fuente de verdad |

### Estados HTTP

| Respuesta | Qué pasa sin hacer nada | Cuándo intervenir |
|---|---|---|
| 2xx | Llega a `respuesta.datos` (JSON) | Siempre valida la forma de `datos` |
| 408, 425, 429, 5xx | Error transitorio: el portal reintenta | — |
| 3xx | Permanente (no se siguen redirecciones) | — |
| Otro 4xx | Permanente | Si significa «ya existe» o «no existe», pásalo en `aceptar=(…)` y devuelve `sin_cambios` |
| 200 con error en el cuerpo (JSON-RPC) | Llega como éxito | Revisa la clave de error y devuelve `permanente(...)` (ver `zabbix.py`) |

## 5. Entrada del YAML

Agrégala **inactiva** mientras pruebas. En la plantilla `conectores.example.yaml` (versionada) va con valores de ejemplo; en tu `conectores.yaml` real, con los valores de verdad:

```yaml
mesa-de-ayuda:                  # `clave` de la plataforma (no su nombre visible)
  script: mesa_de_ayuda         # conectores/mesa_de_ayuda.py
  host: https://mesa.ejemplo.local   # con o sin https://; http:// no se permite
  credencial:
    token: "<TOKEN_DE_API>"     # plantilla; en el archivo real, el token verdadero
  activo: false
  params: {}
```

## 6. Pruebas automáticas

Archivo `tests/connectors/test_script_<script>.py`. Transporte y DNS simulados: nunca salen a la red.

```python
import pytest

from app.modules.connectors.base import Destino, SolicitudConector
from app.modules.connectors.credenciales import Credencial
from app.modules.connectors.scripts_cargador import cargar_script
from app.modules.connectors.scripts_conector import ConectorScript
from app.modules.provisioning.tipos import (RESULTADO_ERROR_PERMANENTE,
                                            RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)
from tests.connectors.scripts_apoyo import (HOST, SECRETO, Transporte,
                                            dns_publico)


@pytest.fixture(scope='module')
def script():
    return cargar_script('mesa_de_ayuda')   # también pasa la revisión estática


def solicitud(uid='ana.ruiz'):
    return SolicitudConector(id_operacion='1', clave_idempotencia='c-1',
                             operacion='otorgar', nivel='usuario',
                             plataforma_id=7, cuenta='ana.ruiz@pruebas.local',
                             usuario_ldap=lambda: uid)


def conector(script, transporte, params=None):
    destino = Destino(host=HOST, puerto=443, tiempo_espera=5,
                      params=params or {})
    return ConectorScript(destino, Credencial(secreto=SECRETO), script,
                          'mesa_de_ayuda', transporte=transporte,
                          getaddrinfo=dns_publico)


def test_otorgar_crea_el_usuario(script):
    transporte = Transporte((201, {'id': '5'}))
    assert conector(script, transporte).otorgar(solicitud()).resultado == RESULTADO_EXITOSO
    llamada, = transporte.llamadas
    assert llamada['metodo'] == 'POST' and llamada['cuerpo'] == {'username': 'ana.ruiz'}


def test_otorgar_ya_existe_es_sin_cambios(script):
    resultado = conector(script, Transporte(409)).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS


def test_revocar_inexistente_es_sin_cambios(script):
    resultado = conector(script, Transporte((200, []))).revocar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS


def test_respuesta_fuera_de_formato_es_permanente(script):
    resultado = conector(script, Transporte((200, {'raro': 1}))).consultar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
```

Casos mínimos:

| Operación | Casos |
|---|---|
| Otorgar | crea; ya existe → `sin_cambios`; error de la API → permanente |
| Consultar | presente; ausente; respuesta fuera de formato → permanente |
| Revocar | borra en dos pasos; no existe → `sin_cambios`; error al borrar |
| `validar_params` | válidos; clave desconocida; valor inválido |
| General | 503 → transitorio; 401 → permanente; sin uid no llama a la API |

Corre: `venv/bin/pytest tests/connectors -q`.

## 7. Validar y probar contra la plataforma real

1. `flask conectores validar` (sobre el archivo real): el YAML, la revisión del script, que la clave tenga plataforma, que no queden valores de plantilla en entradas activas y que el archivo esté en 600.
2. Pon `activo: true` solo en tu entorno de prueba.
3. `flask conectores probar <clave> --correo <correo>`: ejecuta `consultar` contra la API real **sin modificar nada** (usa una cuenta del portal que esté en LDAP).
4. Haz un alta y una baja reales desde el portal con una cuenta de prueba y revisa la bitácora en `/admin/jobs`.

## 8. Activar

- El script y la entrada de la **plantilla** (inactiva, con valores de ejemplo) van en commit y PR según el flujo `tarea → develop → staging → main`.
- En cada instalación: agrega la entrada a su `conectores/conectores.yaml` real (fuera de git), con las credenciales verdaderas, `activo: true` y el host en `CONNECTOR_ALLOWED_HOSTS`.
- Reinicia el portal y el worker para que carguen el archivo y el script.

## 9. Lista de revisión

- [ ] La plataforma no puede tomar el permiso del grupo LDAP por sí sola (o el conector no repite permisos)
- [ ] Clave del YAML = `clave` de la plataforma (`flask conectores validar` sin problemas)
- [ ] La plantilla versionada solo lleva valores de ejemplo (`<...>`); las credenciales reales, solo en el `conectores.yaml` real (600, fuera de git); host en la lista blanca
- [ ] `validar_params` cierra las claves admitidas
- [ ] Otorgar y revocar idempotentes; revocar consulta antes de borrar
- [ ] No se adoptan cuentas ajenas
- [ ] Ningún dato del tercero en `detalle`
- [ ] Pruebas con transporte simulado, todas en verde
- [ ] `flask conectores probar` contra el entorno de prueba
- [ ] Ficha, tablero, CHANGELOG y contrato (`docs/contratos/conectores-y-ejecuciones.md`) actualizados
