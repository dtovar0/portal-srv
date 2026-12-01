"""Evaluación de la respuesta JSON del conector `api` (FNC-222).

Todo es opcional: sin `evaluar` ni `capturar` el conector no lee el cuerpo y
decide solo por el estado HTTP (FNC-051).

Rutas (`result.0.userid`):
- Segmentos de `[A-Za-z0-9_-]` separados por `.`, hasta `MAXIMO_SEGMENTOS`.
  Un segmento recorre una clave de un objeto o, si es un número, el índice de
  una lista. Sin JSONPath, comodines, filtros ni expresiones.
- Una ruta que no existe (o llega a `null`) es «falta», nunca una excepción.

`evaluar` (por paso):
- `error`: ruta que, si existe, marca error (p. ej. `error`).
- `error_sin_cambios` (solo otorgar y revocar): lista de textos (se buscan sin
  distinguir mayúsculas dentro de los textos del error) o códigos enteros
  (igualdad con los números del error) que convierten ese error en
  `sin_cambios`.
- `ausente_si_vacio` (solo consultar, último paso): ruta de una lista; vacía =
  ausente, con elementos = presente.

`capturar` (por paso): `{"nombre": "ruta"}`; el valor (texto o entero) queda
como `{capturado.nombre}` en los pasos siguientes. Debe ser texto de 1 a
`LARGO_MAXIMO_CAPTURADO` caracteres sin `/`, `\\`, `?`, `#`, `.` o `..` solos
ni caracteres de control: el servidor remoto no puede inyectar rutas.

Seguridad:
- Se leen a lo más `MAXIMO_RESPUESTA_BYTES`; más → `respuesta_no_valida`
  (permanente), igual que un JSON inválido.
- El cuerpo nunca se guarda: el detalle es un resumen fijo (y, si existe, el
  `code` entero del error), porque `message` y `data` son del tercero.
"""
import json
import re
from dataclasses import dataclass, field

MAXIMO_RESPUESTA_BYTES = 65536
MAXIMO_SEGMENTOS = 6
LARGO_MAXIMO_RUTA_JSON = 100
MAXIMO_CAPTURAS = 3
MAXIMO_TEXTOS_SIN_CAMBIOS = 10
LARGO_MAXIMO_TEXTO_SIN_CAMBIOS = 100
LARGO_MAXIMO_CAPTURADO = 100
PROFUNDIDAD_ERROR = 4
MAXIMO_HOJAS_ERROR = 50
CODIGO_MAXIMO = 10 ** 9

CAMPOS_EVALUAR = ('error', 'error_sin_cambios', 'ausente_si_vacio')
FALTA_SIN_CAMBIOS, FALTA_ERROR = 'sin_cambios', 'error'
FALTAS = (FALTA_SIN_CAMBIOS, FALTA_ERROR)

_RUTA = re.compile(r'[A-Za-z0-9_-]{1,50}(\.[A-Za-z0-9_-]{1,50})*')
NOMBRE_CAPTURA = re.compile(r'[a-z][a-z0-9_]{0,29}')
_PROHIBIDOS_CAPTURA = frozenset('/\\?#')

MENSAJE_RUTA_JSON = (f'Usa una ruta simple como "result.0.userid": hasta '
                     f'{MAXIMO_SEGMENTOS} segmentos de letras, dígitos, "_" y '
                     f'"-" separados por ".".')
MENSAJE_EVALUAR = ('Debe ser un objeto con `error`, `error_sin_cambios` '
                   '(otorgar y revocar) o `ausente_si_vacio` (consultar, '
                   'último paso).')
MENSAJE_SIN_CAMBIOS_ERROR = (f'Debe ser una lista de hasta '
                             f'{MAXIMO_TEXTOS_SIN_CAMBIOS} textos (hasta '
                             f'{LARGO_MAXIMO_TEXTO_SIN_CAMBIOS} caracteres) o '
                             'códigos enteros, y exige `error`.')
MENSAJE_CAPTURAR = (f'Debe ser un objeto de hasta {MAXIMO_CAPTURAS} capturas '
                    '{nombre: ruta}, con nombres en minúsculas, dígitos y '
                    '"_".')
MENSAJE_FALTA = f'Usa uno de: {", ".join(FALTAS)}.'

_FALTA = object()


class RespuestaNoValida(Exception):
    """Cuerpo demasiado grande, que no es JSON o con un valor capturado que
    no es seguro (permanente)."""


def ruta_valida(ruta):
    return (isinstance(ruta, str) and len(ruta) <= LARGO_MAXIMO_RUTA_JSON
            and _RUTA.fullmatch(ruta) is not None
            and len(ruta.split('.')) <= MAXIMO_SEGMENTOS)


def _texto_sin_cambios_valido(valor):
    if isinstance(valor, bool):
        return False
    if isinstance(valor, int):
        return True
    return (isinstance(valor, str)
            and 0 < len(valor) <= LARGO_MAXIMO_TEXTO_SIN_CAMBIOS)


def errores_evaluar(evaluar, nombre_operacion, es_ultimo):
    """`{campo_relativo: mensaje}` del objeto `evaluar` de un paso."""
    if not isinstance(evaluar, dict):
        return {'': MENSAJE_EVALUAR}
    errores = {}
    for clave in evaluar:
        if clave not in CAMPOS_EVALUAR:
            errores[clave] = 'Campo no admitido.'
    if 'error' in evaluar and not ruta_valida(evaluar['error']):
        errores['error'] = MENSAJE_RUTA_JSON
    if 'error_sin_cambios' in evaluar:
        textos = evaluar['error_sin_cambios']
        if (nombre_operacion == 'consultar' or 'error' not in evaluar
                or not isinstance(textos, list) or not textos
                or len(textos) > MAXIMO_TEXTOS_SIN_CAMBIOS
                or not all(_texto_sin_cambios_valido(t) for t in textos)):
            errores['error_sin_cambios'] = MENSAJE_SIN_CAMBIOS_ERROR
    if 'ausente_si_vacio' in evaluar:
        if (nombre_operacion != 'consultar' or not es_ultimo
                or not ruta_valida(evaluar['ausente_si_vacio'])):
            errores['ausente_si_vacio'] = (
                MENSAJE_RUTA_JSON if nombre_operacion == 'consultar'
                and es_ultimo else MENSAJE_EVALUAR)
    return errores


def errores_capturar(capturar):
    """Mensaje o `None` del objeto `capturar` de un paso."""
    if (not isinstance(capturar, dict) or not capturar
            or len(capturar) > MAXIMO_CAPTURAS
            or not all(isinstance(n, str) and NOMBRE_CAPTURA.fullmatch(n)
                       and ruta_valida(r) for n, r in capturar.items())):
        return MENSAJE_CAPTURAR
    return None


# --------------------------------------------------------------------------- #
# Lectura
# --------------------------------------------------------------------------- #

def parsear(respuesta):
    """Documento JSON de la respuesta o `RespuestaNoValida`."""
    if respuesta.excedido:
        raise RespuestaNoValida()
    try:
        return json.loads(respuesta.cuerpo)
    except (ValueError, RecursionError):
        raise RespuestaNoValida() from None


def buscar(documento, ruta):
    """Valor en `ruta` o `_FALTA` (también si el valor es `null`)."""
    nodo = documento
    for segmento in ruta.split('.'):
        if isinstance(nodo, dict) and segmento in nodo:
            nodo = nodo[segmento]
        elif (isinstance(nodo, list) and segmento.isascii()
              and segmento.isdigit() and int(segmento) < len(nodo)):
            nodo = nodo[int(segmento)]
        else:
            return _FALTA
    return _FALTA if nodo is None else nodo


def _hojas(nodo, nivel=1):
    """Textos y enteros del error (acotado en profundidad y cantidad)."""
    if isinstance(nodo, bool) or nivel > PROFUNDIDAD_ERROR + 1:
        return
    if isinstance(nodo, (str, int)):
        yield nodo
    elif isinstance(nodo, dict):
        for hijo in nodo.values():
            yield from _hojas(hijo, nivel + 1)
    elif isinstance(nodo, list):
        for hijo in nodo:
            yield from _hojas(hijo, nivel + 1)


def _coincide(error, patrones):
    hojas = []
    for hoja in _hojas(error):
        hojas.append(hoja)
        if len(hojas) >= MAXIMO_HOJAS_ERROR:
            break
    for patron in patrones:
        if isinstance(patron, int):
            if any(isinstance(h, int) and h == patron for h in hojas):
                return True
        elif any(isinstance(h, str) and patron.lower() in h.lower()
                 for h in hojas):
            return True
    return False


def _valor_capturado(valor):
    """Texto seguro del valor capturado o `RespuestaNoValida`."""
    if isinstance(valor, bool) or not isinstance(valor, (str, int)):
        raise RespuestaNoValida()
    texto = str(valor)
    if (not texto or len(texto) > LARGO_MAXIMO_CAPTURADO
            or texto in ('.', '..')
            or any(c in _PROHIBIDOS_CAPTURA or ord(c) < 32 or ord(c) == 127
                   for c in texto)):
        raise RespuestaNoValida()
    return texto


def _codigo(error):
    codigo = error.get('code') if isinstance(error, dict) else None
    if (isinstance(codigo, int) and not isinstance(codigo, bool)
            and abs(codigo) < CODIGO_MAXIMO):
        return codigo
    return None


# --------------------------------------------------------------------------- #
# Resultado del análisis de un paso
# --------------------------------------------------------------------------- #

SIGUE, SIN_CAMBIOS, ERROR_API, FALTA_CAPTURA = (
    'sigue', 'sin_cambios', 'error_api', 'falta_captura')


@dataclass(frozen=True)
class Analisis:
    veredicto: str
    capturados: dict = field(default_factory=dict)
    presente: object = None  # solo `ausente_si_vacio`
    codigo: object = None    # `code` entero del error, si lo hay


def analizar(respuesta, evaluar, capturar):
    """Analiza la respuesta 2xx de un paso o lanza `RespuestaNoValida`."""
    documento = parsear(respuesta)
    ruta_error = evaluar.get('error')
    if ruta_error:
        error = buscar(documento, ruta_error)
        if error is not _FALTA:
            if _coincide(error, evaluar.get('error_sin_cambios', ())):
                return Analisis(SIN_CAMBIOS)
            return Analisis(ERROR_API, codigo=_codigo(error))
    capturados = {}
    for nombre, ruta in capturar.items():
        valor = buscar(documento, ruta)
        if valor is _FALTA:
            return Analisis(FALTA_CAPTURA)
        capturados[nombre] = _valor_capturado(valor)
    presente = None
    if 'ausente_si_vacio' in evaluar:
        lista = buscar(documento, evaluar['ausente_si_vacio'])
        if not isinstance(lista, list):
            raise RespuestaNoValida()
        presente = bool(lista)
    return Analisis(SIGUE, capturados, presente)
