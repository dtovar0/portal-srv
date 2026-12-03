"""Lectura y validación de `conectores/conectores.yaml` (FNC-224, FNC-229).

Los conectores en código se declaran en un YAML del repositorio y cada uno
apunta a un módulo Python de `conectores/`. Este módulo solo lee y valida la
**estructura**; importar el script y llamar a su `validar_params` es de
`scripts_cargador.py`.

- Esquema cerrado: una clave desconocida es un error. Se lee con
  `yaml.safe_load` (nunca `yaml.load`) y una clave repetida es un error (el
  YAML común se quedaría en silencio con la última); no se aceptan etiquetas
  de objetos Python.
- Clave de la plataforma: la misma que usa su grupo del directorio,
  `platform.clave` (FNC-236; `app-{plataforma}-{nivel}`, FNC-196). La clave
  del YAML debe estar ya en forma canónica (minúsculas, dígitos y `-`).
- `host`: nombre de host de `CONNECTOR_ALLOWED_HOSTS`, con o sin `https://` (sin esquema = HTTPS; `http://` se rechaza; sin puerto, ruta ni IP);
  `credencial`: referencia del gestor de secretos (mismas reglas que la del
  conector de la base de datos) **o** un objeto con los valores (FNC-229,
  `scripts_credencial.py`). Los valores nunca se muestran ni se registran.
- FNC-229: `conectores/conectores.yaml` es el archivo **real** de cada
  instalación (fuera de git); el repositorio lleva `conectores.example.yaml`.
  Si el real tiene credenciales en valor y lo leen grupo u otros, la lectura
  devuelve un problema general (no bloquea la ejecución).
- Una entrada `activo: false` solo se valida en su estructura: sirve de
  ejemplo con valores de relleno (host y parámetros no se comprueban).
- Un problema en una entrada nunca detiene a las demás ni al portal: se
  devuelve en la lectura y quien llama lo registra.
- Ruta del archivo: `CONNECTOR_SCRIPTS_FILE` (por omisión
  `conectores/conectores.yaml`, relativa a la raíz del repositorio). Sin
  archivo no hay conectores en código; si la variable apunta a uno que no
  existe, es un problema general.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.modules.connectors.configuracion import (ErrorConfiguracionConectores,
                                                  cargar_configuracion,
                                                  host_permitido,
                                                  normalizar_host)
from app.modules.connectors.credenciales import (referencia_reservada,
                                                 referencia_valida,
                                                 referencias_en_conflicto)
from app.modules.connectors.scripts_credencial import (MENSAJE_PLANTILLA,
                                                       CredencialEnValor,
                                                       es_plantilla,
                                                       leer_credencial_en_valor)
from app.modules.connectors.tipos import LARGO_NOMBRE, LARGO_REFERENCIA
from app.modules.connectors.validacion import (PATRON_REFERENCIA,
                                               PROFUNDIDAD_MAXIMA_PARAMS,
                                               _claves_sensibles,
                                               _DemasiadoProfundo)
from app.modules.platforms.grupos import identificador

VAR_ARCHIVO = 'CONNECTOR_SCRIPTS_FILE'
RAIZ_PROYECTO = Path(__file__).resolve().parents[3]
NOMBRE_CARPETA = 'conectores'
CARPETA_SCRIPTS = RAIZ_PROYECTO / NOMBRE_CARPETA
ARCHIVO_POR_OMISION = f'{NOMBRE_CARPETA}/conectores.yaml'
# Plantilla versionada (FNC-229): el archivo real se crea copiándola y no se
# versiona.
ARCHIVO_PLANTILLA = f'{NOMBRE_CARPETA}/conectores.example.yaml'
# Con credenciales en valor, solo el dueño debe poder leerlo.
MASCARA_OTROS_Y_GRUPO = 0o077
# Un YAML de conectores es corto; más que esto no es el archivo esperado.
TAMANO_MAXIMO_BYTES = 262144

CAMPOS = ('script', 'host', 'credencial', 'activo', 'params')
OBLIGATORIOS = ('script', 'host', 'credencial')
# Módulo de `conectores/`: sin puntos ni barras, así no sale de la carpeta.
PATRON_SCRIPT = re.compile(r'[a-z][a-z0-9_]{0,39}')
PUERTO_HTTPS = 443


@dataclass(frozen=True)
class Definicion:
    """Una entrada ya validada."""

    clave: str
    script: str
    destino: str
    # Referencia del gestor, o `None` si la credencial va en `valores`.
    credencial: str | None
    params: dict = field(default_factory=dict)
    puerto: int = PUERTO_HTTPS
    valores: CredencialEnValor | None = field(default=None, repr=False)


@dataclass(frozen=True)
class EntradaLeida:
    """`definicion` es `None` si la entrada tiene problemas; `activo` indica si
    la plataforma debe usarla (una entrada rota y no declarada inactiva cuenta
    como activa: falla a la vista en lugar de ignorarse)."""

    clave: str
    activo: bool
    definicion: Definicion | None
    problemas: tuple = ()


@dataclass(frozen=True)
class Lectura:
    entradas: dict
    problemas_generales: tuple = ()


def _con_claves_repetidas(nodo, vistos=None):
    """`True` si algún objeto del YAML repite una clave (`safe_load` se
    quedaría en silencio con la última)."""
    vistos = set() if vistos is None else vistos
    if id(nodo) in vistos:
        return False
    vistos.add(id(nodo))
    if isinstance(nodo, yaml.MappingNode):
        claves = [(k.tag, k.value) for k, _ in nodo.value
                  if isinstance(k, yaml.ScalarNode)]
        if len(claves) != len(set(claves)):
            return True
        return any(_con_claves_repetidas(h, vistos)
                   for par in nodo.value for h in par)
    if isinstance(nodo, yaml.SequenceNode):
        return any(_con_claves_repetidas(h, vistos) for h in nodo.value)
    return False


def ruta_del_archivo(entorno=None):
    """`(ruta, explicita)` del YAML según `CONNECTOR_SCRIPTS_FILE`."""
    entorno = os.environ if entorno is None else entorno
    texto = (entorno.get(VAR_ARCHIVO) or '').strip()
    ruta = Path(texto or ARCHIVO_POR_OMISION)
    if not ruta.is_absolute():
        ruta = RAIZ_PROYECTO / ruta
    return ruta, bool(texto)


def _leer_yaml(ruta, explicita):
    """`(datos, problema_general)`; un archivo ausente por omisión es vacío."""
    try:
        if not ruta.is_file():
            if explicita:
                return {}, f'No existe el archivo de conectores ({VAR_ARCHIVO}).'
            return {}, None
        if ruta.stat().st_size > TAMANO_MAXIMO_BYTES:
            return {}, 'El archivo de conectores es demasiado grande.'
        texto = ruta.read_text(encoding='utf-8')
        if _con_claves_repetidas(yaml.compose(texto, Loader=yaml.SafeLoader)):
            return {}, 'El archivo de conectores repite una clave.'
        datos = yaml.safe_load(texto)
    except (OSError, UnicodeDecodeError):
        return {}, 'No se pudo leer el archivo de conectores.'
    except yaml.YAMLError as exc:
        linea = getattr(getattr(exc, 'problem_mark', None), 'line', None)
        donde = f' (línea {linea + 1})' if linea is not None else ''
        return {}, f'El archivo de conectores no es un YAML válido{donde}.'
    if datos is None:
        return {}, None
    if not isinstance(datos, dict):
        return {}, ('El archivo de conectores debe ser un objeto con una '
                    'entrada por plataforma.')
    return datos, None


def _problema_referencia(referencia, entorno):
    if (not isinstance(referencia, str) or len(referencia) > LARGO_REFERENCIA
            or not PATRON_REFERENCIA.fullmatch(referencia)
            or not referencia_valida(referencia)):
        return ('`credencial` debe ser la referencia del ítem en el gestor de '
                f'secretos (máximo {LARGO_REFERENCIA} caracteres), nunca el '
                'valor.')
    if referencia_reservada(referencia, entorno):
        return '`credencial` está reservada para el directorio.'
    return None


def _problemas_params(params):
    if not isinstance(params, dict):
        return ['`params` debe ser un objeto.']
    try:
        sensibles = _claves_sensibles(params)
    except _DemasiadoProfundo:
        return [f'`params` tiene más de {PROFUNDIDAD_MAXIMA_PARAMS} niveles.']
    return [f'`params.{ruta}` parece un secreto: no lo pongas aquí.'
            for ruta in sensibles]


def _problemas_entrada(clave, datos, entorno, cfg):
    """`(problemas, definicion, activo)` de una entrada."""
    problemas = []
    if (not isinstance(clave, str) or not clave
            or len(clave) > LARGO_NOMBRE or identificador(clave) != clave):
        problemas.append('La clave debe ser la de la plataforma tal como se '
                         'usa en su grupo (minúsculas, dígitos y "-"; '
                         'p. ej. `contabilidad-general`).')
    if not isinstance(datos, dict):
        problemas.append('La entrada debe ser un objeto.')
        return problemas, None, True
    # FNC-229 (B1): no se repite el nombre del campo desconocido: un secreto
    # mal indentado podría haber quedado como clave y llegaría al log.
    if any(campo not in CAMPOS for campo in datos):
        problemas.append('Campo no admitido (revisa la indentación); los '
                         f'válidos son: {", ".join(f"`{c}`" for c in CAMPOS)}.')
    for campo in OBLIGATORIOS:
        if campo not in datos:
            problemas.append(f'Falta `{campo}`.')
    activo = datos.get('activo', False)
    if not isinstance(activo, bool):
        problemas.append('`activo` debe ser verdadero o falso.')
        activo = True
    script = datos.get('script')
    if 'script' in datos and (not isinstance(script, str)
                              or not PATRON_SCRIPT.fullmatch(script)):
        problemas.append('`script` debe ser el nombre de un módulo de '
                         f'`{NOMBRE_CARPETA}/` (minúsculas, dígitos y "_", '
                         'sin puntos ni "/").')
    host, problema_host = host_de_url(datos.get('host')) if 'host' in datos else (None, None)
    if problema_host:
        problemas.append(problema_host)
    elif host is not None and activo and not host_permitido(host, cfg):
        problemas.append('`host` no está en CONNECTOR_ALLOWED_HOSTS.')
    referencia, valores = None, None
    if isinstance(datos.get('credencial'), dict):
        valores, problemas_credencial = leer_credencial_en_valor(
            datos['credencial'])
        problemas.extend(problemas_credencial)
        if valores is not None and activo and valores.con_plantilla_sin_llenar():
            problemas.append(MENSAJE_PLANTILLA)
    elif 'credencial' in datos:
        referencia = datos['credencial']
        mensaje = _problema_referencia(referencia, entorno)
        if mensaje:
            problemas.append(mensaje)
    params = datos.get('params', {})
    problemas.extend(_problemas_params(params))
    if problemas:
        return problemas, None, activo
    return problemas, Definicion(clave=clave, script=script, destino=host,
                                 credencial=referencia, params=params,
                                 valores=valores), activo


def _conflictos_de_credencial(entradas):
    """Agrega un problema a las entradas cuyas referencias dan la misma
    variable de dev que la de otra entrada (B3 de FNC-050)."""
    referencias = {e.definicion.credencial for e in entradas.values()
                   if e.definicion and e.definicion.credencial}
    for clave, entrada in list(entradas.items()):
        if not entrada.definicion or not entrada.definicion.credencial:
            continue
        otras = referencias_en_conflicto(entrada.definicion.credencial,
                                         referencias)
        if otras:
            entradas[clave] = EntradaLeida(
                clave, entrada.activo, None, entrada.problemas + (
                    '`credencial` equivale a la de otra entrada; usa la misma '
                    'o una distinta.',))


def _con_credenciales_reales(datos):
    """`True` si alguna entrada trae una credencial en valor que no es de
    plantilla (el archivo ya guarda secretos de verdad)."""
    return any(isinstance(v, dict) and isinstance(v.get('credencial'), dict)
               and any(isinstance(x, str) and x.strip() and not es_plantilla(x)
                       for x in v['credencial'].values())
               for v in datos.values())


def _aviso_de_permisos(ruta, datos):
    """Mensaje si el archivo con credenciales en valor lo leen grupo u otros
    (no bloquea la ejecución), o `None`."""
    if not _con_credenciales_reales(datos):
        return None
    try:
        modo = ruta.stat().st_mode
    except OSError:
        return None
    if not modo & MASCARA_OTROS_Y_GRUPO:
        return None
    return ('El archivo de conectores tiene credenciales y es accesible a '
            f'otros usuarios (permisos {modo & 0o777:03o}): déjalo en 600 '
            '(`chmod 600`).')


def leer_definiciones(ruta=None, entorno=None):
    """`Lectura` del YAML: entradas por clave y problemas generales."""
    entorno = os.environ if entorno is None else entorno
    explicita = True
    if ruta is None:
        ruta, explicita = ruta_del_archivo(entorno)
    datos, general = _leer_yaml(Path(ruta), explicita)
    if general:
        return Lectura({}, (general,))
    try:
        cfg = cargar_configuracion(entorno)
    except ErrorConfiguracionConectores:
        return Lectura({}, ('La configuración CONNECTOR_* no es válida.',))
    entradas = {}
    for clave, valores in datos.items():
        problemas, definicion, activo = _problemas_entrada(
            clave, valores, entorno, cfg)
        nombre = clave if isinstance(clave, str) else repr(clave)[:LARGO_NOMBRE]
        entradas[nombre] = EntradaLeida(nombre, activo, definicion,
                                        tuple(problemas))
    _conflictos_de_credencial(entradas)
    aviso = _aviso_de_permisos(Path(ruta), datos)
    return Lectura(entradas, (aviso,) if aviso else ())


ESQUEMA_HTTPS = 'https://'
ESQUEMA_HTTP = 'http://'
MENSAJE_HOST = ('`host` debe ser el nombre del servidor, con o sin `https://` '
                '(p. ej. `https://zabbix.empresa.com` o `zabbix.empresa.com`); '
                'sin puerto, ruta ni IP.')
MENSAJE_HTTP = ('`host` con `http://` no está permitido: la credencial viajaría '
                'sin cifrar. Usa `https://` o solo el nombre (HTTPS por omisión).')


def host_de_url(valor):
    """`(host, None)` o `(None, problema)` (FNC-233).

    Acepta `zabbix.empresa.com`, `https://zabbix.empresa.com` y la misma con
    `/` final; sin esquema se usa HTTPS. `http://` se reconoce pero se rechaza
    (la credencial viajaría en claro). Puerto, ruta, usuario, consulta e IP
    no se admiten: la ruta la pone el script y siempre es HTTPS.
    """
    if not isinstance(valor, str) or not valor.strip():
        return None, MENSAJE_HOST
    texto = valor.strip()
    minusculas = texto.lower()
    if minusculas.startswith(ESQUEMA_HTTP):
        return None, MENSAJE_HTTP
    if minusculas.startswith(ESQUEMA_HTTPS):
        texto = texto[len(ESQUEMA_HTTPS):]
    elif '://' in texto:
        return None, MENSAJE_HOST
    if texto.endswith('/'):
        texto = texto[:-1]
    if any(c in texto for c in '/:@?#'):
        return None, MENSAJE_HOST
    host = normalizar_host(texto)
    return (host, None) if host else (None, MENSAJE_HOST)


CLAVE_NO_VALIDA = '<clave no válida>'


def clave_visible(clave):
    """La clave tal cual si tiene forma de clave de plataforma; si no, un
    texto fijo (FNC-229, B1: un secreto pegado como clave no se imprime)."""
    if (isinstance(clave, str) and clave and len(clave) <= LARGO_NOMBRE
            and identificador(clave) == clave):
        return clave
    return CLAVE_NO_VALIDA
