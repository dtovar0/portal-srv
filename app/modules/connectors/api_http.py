"""Conector tipo API HTTP (FNC-051, SEC-CON-06, ADR-005).

Otorga, revoca y consulta contra una API HTTPS configurable. Lo específico de
cada plataforma va en `params` (sin secretos); el código es genérico.

Esquema de `params` (cerrado: una clave desconocida se rechaza):
- `base_path` (opcional): prefijo de la ruta, p. ej. `/api/v1`.
- `auth` (obligatorio): `{"esquema": "bearer" | "basic" | "cabecera",
  "nombre": "X-Api-Token"}`; `nombre` solo con `cabecera`. La credencial sale
  del gestor (nunca de `params`): `bearer` → `Authorization: Bearer <secreto>`;
  `basic` → `Authorization: Basic base64(usuario:secreto)`; `cabecera` → el
  secreto tal cual en la cabecera `nombre`.
- `por_nivel` (opcional, FNC-222): valores estáticos por nivel,
  `{"usuario": {"rol": "1", "grupo": "7"}, "admin": {"rol": "2", "grupo": "8"}}`.
  Las claves de primer nivel son niveles (`usuario`, `admin`); los campos
  (`[a-z][a-z0-9_]{0,29}`, hasta 10, los mismos en todos los niveles) son
  texto plano de hasta 200 caracteres, sin marcas ni llaves. Se usan como
  `{nivel.rol}`.
- `otorgar`, `revocar` (obligatorios) y `consultar` (opcional): un paso o una
  lista de hasta `MAXIMO_PASOS` pasos que se ejecutan en orden. Un paso:
  `{"metodo": GET|POST|PUT|PATCH|DELETE, "ruta": "/usuarios/{correo}",
  "consulta": {"email": "{correo}"}, "cuerpo": {"email": "{correo}"},
  "sin_cambios": [409], "evaluar": {...}, "capturar": {...},
  "si_falta_captura": "sin_cambios" | "error"}`. `cuerpo` solo con POST, PUT
  o PATCH. `sin_cambios`: estados 4xx que cuentan como «ya estaba así»; por
  defecto `[404, 410]` al revocar y ninguno al otorgar.
- `evaluar` y `capturar` (opcionales) leen la respuesta JSON de un paso con
  rutas simples (`result.0.userid`); ver `api_respuesta.py`. Sin ellos no se
  lee el cuerpo y todo sigue como en FNC-051.
- `si_falta_captura` (solo con `capturar`): qué pasa si una captura no existe
  en la respuesta: `error` (por omisión; permanente `respuesta_no_valida`) o
  `sin_cambios` (la operación termina como «ya estaba así»; en `consultar`,
  ausente).

Pasos encadenados: cada paso puede capturar valores de su respuesta y los
siguientes los usan como `{capturado.nombre}`. Un fallo transitorio repite la
operación completa (los pasos deben ser idempotentes, p. ej. consultar antes
de borrar). El primer paso que da `sin_cambios`, error o ausencia termina la
operación. El resultado de `consultar` es el del último paso.

Plantillas sin inyección:
- Marcas permitidas, reemplazadas en una sola pasada con datos del servidor
  (SEC-CON-03): `{correo}`, `{nivel}`, `{plataforma}`, `{usuario}` (uid de
  LDAP de la cuenta, se busca en el directorio solo si el paso la usa; si no
  se obtiene, error permanente y nunca se usa el correo), `{nivel.campo}`
  (de `por_nivel`, solo con campos declarados) y `{capturado.nombre}` (solo
  de pasos anteriores). No hay `eval`, `str.format` ni expresiones.
- En la ruta y en la consulta el valor se codifica por porcentaje (un solo
  segmento, sin `/`, `?`, `#`, espacios ni saltos de línea). El cuerpo es una
  estructura JSON de la que solo se reemplazan valores de texto y se
  serializa con `json.dumps`: comillas y saltos quedan escapados.
- La ruta de la plantilla admite solo `[A-Za-z0-9._~/:-]`, sin segmentos `..`.
- Los `params` guardados se revalidan en cada operación.

Los valores no pueden ser vacíos ni recorrer la ruta remota (`.`, `..`, segmentos así) y `{correo}` debe
tener `@`: si no, permanente `valor_no_valido`; igual el `{usuario}`. Solo se prueba otra IP si falla la conexión TCP;
tras enviar no se reintenta.

Estados HTTP: 2xx éxito (`presente` al consultar); 404 al consultar = ausente;
estados de `sin_cambios` → `sin_cambios`; 408, 425, 429, 500, 502, 503 y 504
transitorios; 3xx permanente (nunca se sigue una redirección); el resto,
permanente. El detalle es solo `HTTP <estado>` (con ` (paso N)` si hay varios
pasos): no se guarda el cuerpo de la respuesta. Falla de red o DNS:
transitoria; certificado inválido: permanente.

Con `evaluar` o `capturar`, en una respuesta 2xx: JSON inválido, mayor que
`MAXIMO_RESPUESTA_BYTES` o con un valor capturado inseguro → permanente
`respuesta_no_valida`; la ruta `error` presente → permanente `http_rechazado`
con un detalle fijo (el `message` y el `data` del tercero no se guardan; solo
su `code` entero), salvo que coincida con `error_sin_cambios` → `sin_cambios`.
"""
import base64
import http.client
import json
import os
import re
import socket
import ssl
from urllib.parse import quote, urlencode

from app.modules.connectors import api_respuesta as respuesta_json
from app.modules.connectors.api_respuesta import (MAXIMO_RESPUESTA_BYTES,
                                                  RespuestaNoValida)
from app.modules.connectors.base import Conector, UsuarioNoResuelto
from app.modules.connectors.destino_seguro import (DestinoNoPermitido,
                                                   ErrorResolucion,
                                                   resolver_seguro)
from app.modules.connectors.http_transporte import (ErrorConexion,
                                                    TransporteHttps,
                                                    crear_contexto)
from app.modules.connectors.registry import TipoConector
from app.modules.connectors.tipos import TIPO_API
from app.modules.platforms.tipos import CAMPOS_DN
from app.modules.provisioning.providers import (ResultadoProveedor,
                                                permanente, transitorio)
from app.modules.provisioning.saneo import (MOTIVO_CONFIGURACION_INVALIDA,
                                            MOTIVO_CREDENCIAL_NO_ENCONTRADA,
                                            MOTIVO_DESTINO_NO_PERMITIDO,
                                            MOTIVO_HTTP_RECHAZADO,
                                            MOTIVO_HTTP_TRANSITORIO,
                                            MOTIVO_RED, MOTIVO_REDIRECCION,
                                            MOTIVO_RESPUESTA_NO_VALIDA,
                                            MOTIVO_TLS,
                                            MOTIVO_USUARIO_INEXISTENTE,
                                            MOTIVO_VALOR_NO_VALIDO)
from app.modules.provisioning.tipos import (OPERACION_OTORGAR,
                                            OPERACION_REVOCAR,
                                            RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)

VAR_CA = 'CONNECTOR_HTTP_CA_FILE'

OPERACIONES_OBLIGATORIAS = ('otorgar', 'revocar')
OPERACION_CONSULTAR = 'consultar'
METODOS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')
METODOS_CON_CUERPO = ('POST', 'PUT', 'PATCH')
ESQUEMA_BEARER, ESQUEMA_BASIC, ESQUEMA_CABECERA = 'bearer', 'basic', 'cabecera'
ESQUEMAS = (ESQUEMA_BEARER, ESQUEMA_BASIC, ESQUEMA_CABECERA)
CAMPOS_PARAMS = ('base_path', 'auth', 'por_nivel') + OPERACIONES_OBLIGATORIAS + (
    OPERACION_CONSULTAR,)
CAMPOS_OPERACION = ('metodo', 'ruta', 'consulta', 'cuerpo', 'sin_cambios',
                    'evaluar', 'capturar', 'si_falta_captura')

# Marcas permitidas de las plantillas (datos del servidor).
MARCAS = ('correo', 'nivel', 'plataforma', 'usuario')
MARCA_USUARIO = 'usuario'
PREFIJO_NIVEL = 'nivel.'
PREFIJO_CAPTURADO = 'capturado.'
_MARCA = re.compile(r'\{([^{}]*)\}')
_RUTA = re.compile(r'[A-Za-z0-9._~/:-]*')
_NOMBRE_CAMPO = re.compile(r'[A-Za-z0-9_.-]{1,50}')
_NOMBRE_CAMPO_NIVEL = re.compile(r'[a-z][a-z0-9_]{0,29}')
_NOMBRE_CABECERA = re.compile(r'[A-Za-z][A-Za-z0-9-]{0,63}')
# Cabeceras que el conector controla: no se pueden usar para el secreto.
CABECERAS_RESERVADAS = frozenset({
    'host', 'authorization', 'content-type', 'content-length', 'accept',
    'connection', 'transfer-encoding', 'te', 'upgrade', 'expect', 'cookie',
    'user-agent', 'proxy-authorization', 'proxy-connection', 'keep-alive',
    'trailer'})

LARGO_MAXIMO_RUTA = 200
LARGO_MAXIMO_TEXTO = 200
MAXIMO_CONSULTA = 5
MAXIMO_CAMPOS_CUERPO = 20
PROFUNDIDAD_MAXIMA_CUERPO = 4
MAXIMO_PASOS = 3
MAXIMO_CAMPOS_NIVEL = 10
ESTADO_MINIMO_SIN_CAMBIOS, ESTADO_MAXIMO_SIN_CAMBIOS = 400, 499
SIN_CAMBIOS_POR_DEFECTO = {OPERACION_OTORGAR: (), OPERACION_REVOCAR: (404, 410)}
ESTADOS_TRANSITORIOS = frozenset({408, 425, 429, 500, 502, 503, 504})
MAXIMO_DIRECCIONES = 3  # IP validadas que se prueban si una no conecta

MENSAJE_OBLIGATORIO = 'Es obligatorio.'
MENSAJE_DESCONOCIDO = 'Campo no admitido.'
MENSAJE_OBJETO = 'Debe ser un objeto.'
MENSAJE_BASE = ('Usa una ruta que empiece con "/", con letras, dígitos y '
                '". _ ~ / : -", sin "..".')
MENSAJE_RUTA = ('Usa una ruta que empiece con "/", con letras, dígitos y '
                '". _ ~ / : -", sin "..", y solo marcas permitidas: '
                '{correo}, {nivel}, {plataforma}, {usuario}, {nivel.campo} '
                'y {capturado.nombre} de un paso anterior.')
MENSAJE_METODO = f'Usa uno de: {", ".join(METODOS)}.'
MENSAJE_ESQUEMA = f'Usa uno de: {", ".join(ESQUEMAS)}.'
MENSAJE_NOMBRE_CABECERA = ('Usa un nombre de cabecera propio (letras, '
                           'dígitos y "-"), distinto de las que controla el '
                           'conector.')
MENSAJE_NOMBRE_SOBRA = 'Solo aplica con el esquema "cabecera".'
MENSAJE_CONSULTA = (f'Debe ser un objeto de hasta {MAXIMO_CONSULTA} campos, '
                    'con nombres de letras, dígitos y "_.-" y plantillas '
                    'de texto con marcas permitidas.')
MENSAJE_CUERPO = ('Debe ser un objeto JSON (texto, números, booleanos, '
                  f'listas y objetos hasta {PROFUNDIDAD_MAXIMA_CUERPO} '
                  'niveles) con marcas permitidas solo en valores de texto.')
MENSAJE_CUERPO_SIN_METODO = 'Solo aplica con POST, PUT o PATCH.'
MENSAJE_SIN_CAMBIOS = ('Debe ser una lista de estados HTTP '
                       f'{ESTADO_MINIMO_SIN_CAMBIOS}-{ESTADO_MAXIMO_SIN_CAMBIOS}.')
MENSAJE_PASOS = (f'Debe ser un paso (objeto) o una lista de 1 a '
                 f'{MAXIMO_PASOS} pasos.')
MENSAJE_POR_NIVEL = (
    'Debe ser un objeto {nivel: {campo: texto}} con niveles '
    f'({", ".join(CAMPOS_DN)}), hasta {MAXIMO_CAMPOS_NIVEL} campos por nivel '
    '(minúsculas, dígitos y "_"), los mismos en todos los niveles, y valores '
    f'de texto plano de hasta {LARGO_MAXIMO_TEXTO} caracteres, sin llaves.')
MENSAJE_SI_FALTA = 'Solo aplica con `capturar`: ' + respuesta_json.MENSAJE_FALTA
MENSAJE_CAPTURA_REPETIDA = 'Ese nombre ya lo captura otro paso.'


# --------------------------------------------------------------------------- #
# Esquema de params
# --------------------------------------------------------------------------- #

def _plantilla_valida(texto, marcas=frozenset()):
    """Texto con solo marcas de `marcas` y sin llaves sueltas."""
    if not isinstance(texto, str) or len(texto) > LARGO_MAXIMO_TEXTO:
        return False
    for marca in _MARCA.findall(texto):
        if marca not in marcas:
            return False
    resto = _MARCA.sub('', texto)
    return '{' not in resto and '}' not in resto


def _ruta_valida(ruta, marcas):
    if (not isinstance(ruta, str) or not ruta.startswith('/')
            or len(ruta) > LARGO_MAXIMO_RUTA
            or not _plantilla_valida(ruta, marcas)):
        return False
    literal = _MARCA.sub('', ruta)
    return (_RUTA.fullmatch(literal) is not None
            and '..' not in ruta.split('/') and '//' not in ruta)


def _cuerpo_valido(valor, marcas, nivel=1):
    if nivel > PROFUNDIDAD_MAXIMA_CUERPO + 1:
        return False
    if isinstance(valor, dict):
        return (len(valor) <= MAXIMO_CAMPOS_CUERPO
                and all(isinstance(k, str) and _NOMBRE_CAMPO.fullmatch(k)
                        and _cuerpo_valido(v, marcas, nivel + 1)
                        for k, v in valor.items()))
    if isinstance(valor, list):
        return (len(valor) <= MAXIMO_CAMPOS_CUERPO
                and all(_cuerpo_valido(v, marcas, nivel + 1) for v in valor))
    if isinstance(valor, str):
        return _plantilla_valida(valor, marcas)
    return valor is None or isinstance(valor, (bool, int))


def _consulta_valida(consulta, marcas):
    return (isinstance(consulta, dict) and len(consulta) <= MAXIMO_CONSULTA
            and all(isinstance(k, str) and _NOMBRE_CAMPO.fullmatch(k)
                    and _plantilla_valida(v, marcas)
                    for k, v in consulta.items()))


def _sin_cambios_valido(estados):
    return (isinstance(estados, list) and len(estados) <= 10 and all(
        isinstance(e, int) and not isinstance(e, bool)
        and ESTADO_MINIMO_SIN_CAMBIOS <= e <= ESTADO_MAXIMO_SIN_CAMBIOS
        for e in estados))


def _errores_paso(prefijo, nombre, spec, marcas, es_ultimo, errores):
    """Errores de un paso; `prefijo` es la ruta de campo (`otorgar` o
    `revocar.2`)."""
    if not isinstance(spec, dict):
        errores[prefijo] = MENSAJE_OBJETO
        return
    for clave in spec:
        if clave not in CAMPOS_OPERACION:
            errores[f'{prefijo}.{clave}'] = MENSAJE_DESCONOCIDO
    metodo = spec.get('metodo')
    if metodo not in METODOS:
        errores[f'{prefijo}.metodo'] = MENSAJE_METODO
    if not _ruta_valida(spec.get('ruta'), marcas):
        errores[f'{prefijo}.ruta'] = MENSAJE_RUTA
    if 'consulta' in spec and not _consulta_valida(spec['consulta'], marcas):
        errores[f'{prefijo}.consulta'] = MENSAJE_CONSULTA
    if 'cuerpo' in spec:
        if metodo in METODOS and metodo not in METODOS_CON_CUERPO:
            errores[f'{prefijo}.cuerpo'] = MENSAJE_CUERPO_SIN_METODO
        elif not isinstance(spec['cuerpo'], dict) or not _cuerpo_valido(
                spec['cuerpo'], marcas):
            errores[f'{prefijo}.cuerpo'] = MENSAJE_CUERPO
    if 'sin_cambios' in spec and not _sin_cambios_valido(spec['sin_cambios']):
        errores[f'{prefijo}.sin_cambios'] = MENSAJE_SIN_CAMBIOS
    if 'evaluar' in spec:
        for campo, mensaje in respuesta_json.errores_evaluar(
                spec['evaluar'], nombre, es_ultimo).items():
            errores[f'{prefijo}.evaluar' + (f'.{campo}' if campo else '')] = (
                mensaje)
    if 'capturar' in spec:
        mensaje = respuesta_json.errores_capturar(spec['capturar'])
        if mensaje:
            errores[f'{prefijo}.capturar'] = mensaje
    if 'si_falta_captura' in spec and (
            'capturar' not in spec
            or spec['si_falta_captura'] not in respuesta_json.FALTAS):
        errores[f'{prefijo}.si_falta_captura'] = MENSAJE_SI_FALTA


def _pasos(spec):
    """Lista de pasos de una operación (un paso suelto es una lista de 1)."""
    return spec if isinstance(spec, list) else [spec]


def _errores_operacion(nombre, spec, campos_nivel, errores):
    if isinstance(spec, list):
        if not spec or len(spec) > MAXIMO_PASOS:
            errores[nombre] = MENSAJE_PASOS
            return
    elif not isinstance(spec, dict):
        errores[nombre] = MENSAJE_OBJETO
        return
    pasos = _pasos(spec)
    base = frozenset(MARCAS) | {PREFIJO_NIVEL + c for c in campos_nivel}
    capturados = set()
    for numero, paso in enumerate(pasos, 1):
        prefijo = f'{nombre}.{numero}' if isinstance(spec, list) else nombre
        marcas = base | {PREFIJO_CAPTURADO + c for c in capturados}
        _errores_paso(prefijo, nombre, paso, marcas, numero == len(pasos),
                      errores)
        nuevos = (set(paso['capturar'])
                  if isinstance(paso, dict)
                  and isinstance(paso.get('capturar'), dict) else set())
        if nuevos & capturados:
            errores[f'{prefijo}.capturar'] = MENSAJE_CAPTURA_REPETIDA
        capturados |= nuevos


def _valor_por_nivel_valido(valor):
    return (isinstance(valor, str) and 0 < len(valor) <= LARGO_MAXIMO_TEXTO
            and '{' not in valor and '}' not in valor
            and not _con_control(valor) and _segmentos_seguros(valor))


def _campos_por_nivel(por_nivel, errores):
    """Campos declarados en `por_nivel` (los mismos en todos los niveles)."""
    if (not isinstance(por_nivel, dict) or not por_nivel
            or any(n not in CAMPOS_DN for n in por_nivel)):
        errores['por_nivel'] = MENSAJE_POR_NIVEL
        return frozenset()
    conjuntos = set()
    for nivel, campos in por_nivel.items():
        if (not isinstance(campos, dict) or not campos
                or len(campos) > MAXIMO_CAMPOS_NIVEL
                or not all(isinstance(c, str)
                           and _NOMBRE_CAMPO_NIVEL.fullmatch(c)
                           and _valor_por_nivel_valido(v)
                           for c, v in campos.items())):
            errores['por_nivel'] = MENSAJE_POR_NIVEL
            return frozenset()
        conjuntos.add(frozenset(campos))
    if len(conjuntos) != 1:
        errores['por_nivel'] = MENSAJE_POR_NIVEL
        return frozenset()
    return conjuntos.pop()


def _errores_auth(auth, errores):
    if not isinstance(auth, dict):
        errores['auth'] = MENSAJE_OBLIGATORIO if auth is None else MENSAJE_OBJETO
        return
    for clave in auth:
        if clave not in ('esquema', 'nombre'):
            errores[f'auth.{clave}'] = MENSAJE_DESCONOCIDO
    esquema = auth.get('esquema')
    if esquema not in ESQUEMAS:
        errores['auth.esquema'] = MENSAJE_ESQUEMA
    nombre = auth.get('nombre')
    if esquema == ESQUEMA_CABECERA:
        if (not isinstance(nombre, str)
                or not _NOMBRE_CABECERA.fullmatch(nombre)
                or nombre.lower() in CABECERAS_RESERVADAS):
            errores['auth.nombre'] = MENSAJE_NOMBRE_CABECERA
    elif 'nombre' in auth:
        errores['auth.nombre'] = MENSAJE_NOMBRE_SOBRA


def validar_params(params):
    """`{campo: mensaje}` del esquema; vacío si `params` es válido."""
    errores = {}
    if not isinstance(params, dict):
        return {'params': MENSAJE_OBJETO}
    for clave in params:
        if clave not in CAMPOS_PARAMS:
            errores[str(clave)] = MENSAJE_DESCONOCIDO
    if 'base_path' in params and not _ruta_valida(params['base_path'],
                                                  frozenset()):
        errores['base_path'] = MENSAJE_BASE
    _errores_auth(params.get('auth'), errores)
    campos_nivel = (_campos_por_nivel(params['por_nivel'], errores)
                    if 'por_nivel' in params else frozenset())
    for nombre in OPERACIONES_OBLIGATORIAS:
        if params.get(nombre) is None:
            errores[nombre] = MENSAJE_OBLIGATORIO
        else:
            _errores_operacion(nombre, params[nombre], campos_nivel, errores)
    if OPERACION_CONSULTAR in params:
        _errores_operacion(OPERACION_CONSULTAR, params[OPERACION_CONSULTAR],
                           campos_nivel, errores)
    return errores


# --------------------------------------------------------------------------- #
# Plantillas
# --------------------------------------------------------------------------- #

def _sustituir(texto, valores, codificar=None):
    """Reemplaza las marcas en una sola pasada (el valor no se reinterpreta)."""
    def reemplazo(coincidencia):
        valor = valores[coincidencia.group(1)]
        return codificar(valor) if codificar else valor
    return _MARCA.sub(reemplazo, texto)


def _codificar(valor):
    return quote(valor, safe='')


def _en_cuerpo(valor, valores):
    if isinstance(valor, dict):
        return {k: _en_cuerpo(v, valores) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_en_cuerpo(v, valores) for v in valor]
    if isinstance(valor, str):
        return _sustituir(valor, valores)
    return valor


def _marcas_de(valor):
    """Marcas que usa una plantilla o una estructura de plantillas."""
    if isinstance(valor, str):
        return set(_MARCA.findall(valor))
    if isinstance(valor, dict):
        valor = list(valor.values())
    usadas = set()
    if isinstance(valor, list):
        for hijo in valor:
            usadas |= _marcas_de(hijo)
    return usadas


def _marcas_del_paso(paso):
    return (_marcas_de(paso['ruta']) | _marcas_de(paso.get('consulta', {}))
            | _marcas_de(paso.get('cuerpo', {})))


def _segmentos_seguros(valor):
    """`True` si `valor` no es vacío ni recorre la ruta remota (separado por
    `/` o `\\`; codificado queda como un solo segmento, pero el servidor
    remoto puede decodificarlo)."""
    segmentos = re.split(r'[/\\]', valor)
    return bool(valor) and not any(s in ('.', '..') for s in segmentos)


def _valores_seguros(solicitud):
    """`False` si algún valor de plantilla puede recorrer la ruta remota.

    - Ningún valor es `.` ni `..` ni tiene un segmento así, ni queda vacío.
    - `{correo}` debe tener `@` con texto a ambos lados.
    """
    valores = (solicitud.cuenta, solicitud.nivel, str(solicitud.plataforma_id))
    if not all(_segmentos_seguros(valor) for valor in valores):
        return False
    local, arroba, dominio = solicitud.cuenta.partition('@')
    return bool(local and arroba and dominio)


def _con_control(texto):
    return any(ord(c) < 32 or ord(c) == 127 for c in texto)


# --------------------------------------------------------------------------- #
# Conector
# --------------------------------------------------------------------------- #

class ConectorApi(Conector):
    """`transporte`, `getaddrinfo` y `archivo_ca` se inyectan en las pruebas;
    sin ellos: HTTPS real, DNS del sistema y `CONNECTOR_HTTP_CA_FILE`."""

    def __init__(self, destino, credencial, transporte=None,
                 getaddrinfo=None, archivo_ca=None):
        super().__init__(destino, credencial)
        self._transporte = transporte or TransporteHttps()
        self._getaddrinfo = getaddrinfo or socket.getaddrinfo
        self._archivo_ca = archivo_ca

    # -- armado de la petición ------------------------------------------- #

    def _cabecera_auth(self, auth):
        secreto = self.credencial.secreto or ''
        usuario = self.credencial.usuario or ''
        if not secreto or _con_control(secreto) or _con_control(usuario):
            return None
        esquema = auth['esquema']
        if esquema == ESQUEMA_BEARER:
            return 'Authorization', f'Bearer {secreto}'
        if esquema == ESQUEMA_BASIC:
            if not usuario or ':' in usuario:
                return None
            token = base64.b64encode(f'{usuario}:{secreto}'.encode()).decode()
            return 'Authorization', f'Basic {token}'
        return auth['nombre'], secreto

    @staticmethod
    def _peticion(spec, params, valores):
        base = params.get('base_path', '').rstrip('/')
        ruta = base + _sustituir(spec['ruta'], valores, _codificar)
        if spec.get('consulta'):
            ruta += '?' + urlencode({k: _sustituir(v, valores)
                                     for k, v in spec['consulta'].items()},
                                    quote_via=quote)
        cuerpo = None
        cabeceras = {'Accept': 'application/json'}
        if spec.get('cuerpo') is not None:
            cuerpo = json.dumps(_en_cuerpo(spec['cuerpo'], valores),
                                separators=(',', ':')).encode('ascii')
            cabeceras['Content-Type'] = 'application/json'
        return spec['metodo'], ruta, cabeceras, cuerpo

    def _contexto(self):
        try:
            return crear_contexto(self._archivo_ca
                                  or os.environ.get(VAR_CA) or None)
        except (OSError, ssl.SSLError):
            return None

    # -- valores de las marcas -------------------------------------------- #

    @staticmethod
    def _valores_base(params, solicitud):
        valores = {'correo': solicitud.cuenta, 'nivel': solicitud.nivel,
                   'plataforma': str(solicitud.plataforma_id)}
        por_nivel = params.get('por_nivel', {}).get(solicitud.nivel, {})
        for campo, valor in por_nivel.items():
            valores[PREFIJO_NIVEL + campo] = valor
        return valores

    @staticmethod
    def _usuario_ldap(solicitud):
        """`(uid, None)` o `(None, ResultadoProveedor)`."""
        if solicitud.usuario_ldap is None:
            return None, permanente(MOTIVO_USUARIO_INEXISTENTE)
        try:
            uid = solicitud.usuario_ldap()
        except UsuarioNoResuelto as exc:
            return None, exc.resultado
        if (not isinstance(uid, str) or _con_control(uid)
                or len(uid) > LARGO_MAXIMO_TEXTO
                or not _segmentos_seguros(uid)):
            return None, permanente(MOTIVO_VALOR_NO_VALIDO)
        return uid, None

    def _valores_del_paso(self, paso, valores, solicitud):
        """Valores de las marcas que usa el paso o un `ResultadoProveedor`
        de error (nivel sin valores, uid no resuelto)."""
        completos = dict(valores)
        for marca in _marcas_del_paso(paso):
            if marca in completos:
                continue
            if marca == MARCA_USUARIO:
                uid, error = self._usuario_ldap(solicitud)
                if error is not None:
                    return error
                completos[marca] = uid
            else:  # `{nivel.campo}` de un nivel que `por_nivel` no declara
                return permanente(MOTIVO_VALOR_NO_VALIDO)
        return completos

    # -- envío ------------------------------------------------------------ #

    def _enviar(self, ips, metodo, ruta, cabeceras, cuerpo, contexto,
                leer_cuerpo):
        """`RespuestaHttp` o un `ResultadoProveedor` de error."""
        extra = {'limite_cuerpo': MAXIMO_RESPUESTA_BYTES} if leer_cuerpo else {}
        for ip in ips[:MAXIMO_DIRECCIONES]:
            try:
                return self._transporte.enviar(
                    ip, self.destino.host, self.destino.puerto, metodo, ruta,
                    cabeceras, cuerpo, self.destino.tiempo_espera,
                    contexto, **extra)
            except (ssl.SSLEOFError, ssl.SSLZeroReturnError, ErrorConexion):
                continue  # el saludo TLS o la conexión fallaron: aún no se envió
            except ssl.SSLError:
                return permanente(MOTIVO_TLS)
            except (OSError, http.client.HTTPException):
                break  # ya se pudo haber enviado: no se duplica la escritura
        return transitorio(MOTIVO_RED)

    def _llamar(self, paso, params, valores):
        """`(respuesta, None)` o `(None, ResultadoProveedor)` de error."""
        metodo, ruta, cabeceras, cuerpo = self._peticion(paso, params, valores)
        auth = self._cabecera_auth(params['auth'])
        if auth is None:
            return None, permanente(MOTIVO_CREDENCIAL_NO_ENCONTRADA)
        cabeceras[auth[0]] = auth[1]
        contexto = self._contexto()
        if contexto is None:
            return None, permanente(MOTIVO_TLS)
        try:
            ips = resolver_seguro(self.destino.host, self.destino.puerto,
                                  self._getaddrinfo)
        except DestinoNoPermitido:
            return None, permanente(MOTIVO_DESTINO_NO_PERMITIDO)
        except ErrorResolucion:
            return None, transitorio(MOTIVO_RED)
        resultado = self._enviar(ips, metodo, ruta, cabeceras, cuerpo,
                                 contexto, bool(paso.get('evaluar')
                                                or paso.get('capturar')))
        if isinstance(resultado, ResultadoProveedor):
            return None, resultado
        return resultado, None

    # -- clasificación ---------------------------------------------------- #

    @staticmethod
    def _error_http(estado, marca=''):
        detalle = f'HTTP {estado}{marca}'
        if estado in ESTADOS_TRANSITORIOS:
            return transitorio(MOTIVO_HTTP_TRANSITORIO, detalle)
        if 300 <= estado < 400:
            return permanente(MOTIVO_REDIRECCION, detalle)
        return permanente(MOTIVO_HTTP_RECHAZADO, detalle)

    @staticmethod
    def _sin_cambios(nombre, consultar):
        """Resultado de «ya estaba así»; en `consultar`, ausente."""
        if consultar:
            return ResultadoProveedor(RESULTADO_EXITOSO, presente=False)
        return ResultadoProveedor(RESULTADO_SIN_CAMBIOS)

    def _respuesta_de_paso(self, nombre, paso, respuesta, marca):
        """`(resultado_final, capturados, presente)`: con `resultado_final`
        distinto de `None` la operación termina."""
        consultar = nombre == OPERACION_CONSULTAR
        estado = respuesta.estado
        if not 200 <= estado < 300:
            if consultar and estado == 404:
                return self._sin_cambios(nombre, True), {}, None
            if not consultar and estado in paso.get(
                    'sin_cambios', SIN_CAMBIOS_POR_DEFECTO[nombre]):
                return self._sin_cambios(nombre, False), {}, None
            return self._error_http(estado, marca), {}, None
        evaluar, capturar = paso.get('evaluar'), paso.get('capturar')
        if not evaluar and not capturar:
            return None, {}, None
        try:
            analisis = respuesta_json.analizar(respuesta, evaluar or {},
                                               capturar or {})
        except RespuestaNoValida:
            return permanente(MOTIVO_RESPUESTA_NO_VALIDA, 'respuesta' + marca
                              ), {}, None
        if analisis.veredicto == respuesta_json.SIN_CAMBIOS:
            return self._sin_cambios(nombre, consultar), {}, None
        if analisis.veredicto == respuesta_json.ERROR_API:
            detalle = 'error de la API' + (
                f' (código {analisis.codigo})'
                if analisis.codigo is not None else '') + marca
            return permanente(MOTIVO_HTTP_RECHAZADO, detalle), {}, None
        if analisis.veredicto == respuesta_json.FALTA_CAPTURA:
            if paso.get('si_falta_captura') == respuesta_json.FALTA_SIN_CAMBIOS:
                return self._sin_cambios(nombre, consultar), {}, None
            return permanente(MOTIVO_RESPUESTA_NO_VALIDA,
                              'dato esperado ausente' + marca), {}, None
        return None, analisis.capturados, analisis.presente

    def _ejecutar(self, nombre, solicitud):
        params = dict(self.destino.params)
        if validar_params(params):
            return permanente(MOTIVO_CONFIGURACION_INVALIDA)
        if not _valores_seguros(solicitud):
            return permanente(MOTIVO_VALOR_NO_VALIDO)
        pasos = _pasos(params[nombre])
        base = self._valores_base(params, solicitud)
        presente = True
        for numero, paso in enumerate(pasos, 1):
            marca = f' (paso {numero})' if len(pasos) > 1 else ''
            valores = self._valores_del_paso(paso, base, solicitud)
            if isinstance(valores, ResultadoProveedor):
                return valores
            respuesta, error = self._llamar(paso, params, valores)
            if error is not None:
                return error
            final, capturados, presente_paso = self._respuesta_de_paso(
                nombre, paso, respuesta, marca)
            if final is not None:
                return final
            for clave, valor in capturados.items():
                base[PREFIJO_CAPTURADO + clave] = valor
            if presente_paso is not None:
                presente = presente_paso
        if nombre == OPERACION_CONSULTAR:
            return ResultadoProveedor(RESULTADO_EXITOSO, presente=presente)
        return ResultadoProveedor(RESULTADO_EXITOSO)

    def otorgar(self, solicitud):
        return self._ejecutar(OPERACION_OTORGAR, solicitud)

    def revocar(self, solicitud):
        return self._ejecutar(OPERACION_REVOCAR, solicitud)

    def consultar(self, solicitud):
        if OPERACION_CONSULTAR not in self.destino.params:
            return super().consultar(solicitud)
        return self._ejecutar(OPERACION_CONSULTAR, solicitud)


TIPO = TipoConector(TIPO_API, ConectorApi, validar_params)
