"""Carga de los scripts de `conectores/` (FNC-224).

- Solo se importa un módulo declarado en el YAML, con nombre `[a-z][a-z0-9_]*`
  y cuyo archivo `conectores/<nombre>.py` esté **dentro** de la carpeta (sin
  enlaces simbólicos). No hay rutas ni nombres con `.` o `/`.
- Antes de importar se revisa el código (`revisar_codigo`): imports solo de una
  lista cerrada, sin `eval`/`exec`/`open`, sin atributos privados, *dunder* ni
  de acceso a `sys`/`os`; se ejecuta el texto revisado (no el archivo ni un
  `.pyc`). Es una barrera de revisión para que un script no abra conexiones
  por su cuenta (no es un *sandbox*: el script es código del repositorio y
  pasa por la revisión de cambios). La misma función la usa la prueba de
  imports prohibidos.
- El módulo debe tener `otorgar`, `revocar` y `consultar`; si define
  `validar_params(params)` → `{campo: mensaje}`, se aplica a las entradas
  activas.
- Un error nunca sale hacia afuera con detalle: la entrada queda con su
  problema (texto fijo) y sin conector.
"""
import ast
import logging
import types
from dataclasses import dataclass
from pathlib import Path

from app.modules.connectors.scripts_config import (CARPETA_SCRIPTS,
                                                   EntradaLeida,
                                                   leer_definiciones)

logger = logging.getLogger(__name__)

PREFIJO_MODULO = 'conectores_en_codigo.'
LARGO_MENSAJE_PARAMS = 200
FUNCIONES = ('otorgar', 'revocar', 'consultar')
# Biblioteca estándar sin red, procesos ni archivos.
# Sin `typing`: `get_type_hints` evalúa anotaciones de texto (llega a `os`).
IMPORTS_ESTANDAR = frozenset({'__future__', 'json', 're',
                              'dataclasses', 'enum', 'collections', 'datetime',
                              'math'})
# Del proyecto solo se importan nombres concretos (un módulo entero daría
# acceso a lo que él importa, p. ej. `os`).
MODULO_RESULTADOS = 'app.modules.provisioning.providers'
MODULO_MOTIVOS = 'app.modules.provisioning.saneo'
MODULO_ESTADOS = 'app.modules.provisioning.tipos'
NOMBRES_RESULTADOS = frozenset({'ResultadoProveedor', 'permanente',
                                'transitorio'})
PREFIJO_MOTIVOS = 'MOTIVO_'
PREFIJO_ESTADOS = 'RESULTADO_'
# Nombres que, usados como atributo o importados, dan acceso a procesos, red,
# entorno o al intérprete (p. ej. `typing.sys`, `from enum import sys`).
ATRIBUTOS_PROHIBIDOS = frozenset({
    'sys', 'os', 'modules', 'builtins', 'inspect', 'subprocess', 'socket',
    'importlib', 'ctypes', 'gc', 'io', 'format', 'format_map', 'system',
    'popen', 'environ'})
LLAMADAS_PROHIBIDAS = frozenset({
    'eval', 'exec', 'compile', 'open', '__import__', 'breakpoint', 'input',
    'globals', 'locals', 'vars', 'getattr', 'setattr', 'delattr'})


class ErrorScript(Exception):
    """El script no se pudo cargar; el texto es fijo y apto para el log."""


def _import_permitido(nodo):
    """Mensaje de la violación de un `import`, o `None`."""
    if isinstance(nodo, ast.Import):
        for alias in nodo.names:
            if alias.name.split('.')[0] not in IMPORTS_ESTANDAR:
                return f'import no permitido: {alias.name}'
        return None
    modulo = nodo.module or ''
    nombres = [a.name for a in nodo.names]
    if ATRIBUTOS_PROHIBIDOS & set(nombres):
        return f'import no permitido: {modulo}'
    if nodo.level:
        return 'imports relativos no permitidos'
    if '*' in nombres:
        return f'import * no permitido: {modulo}'
    if modulo.split('.')[0] in IMPORTS_ESTANDAR:
        return None
    if modulo == MODULO_RESULTADOS and set(nombres) <= NOMBRES_RESULTADOS:
        return None
    if modulo == MODULO_MOTIVOS and all(
            n.startswith(PREFIJO_MOTIVOS) for n in nombres):
        return None
    if modulo == MODULO_ESTADOS and all(
            n.startswith(PREFIJO_ESTADOS) for n in nombres):
        return None
    return f'import no permitido: {modulo}'


def revisar_codigo(texto):
    """Lista de violaciones del código de un script (vacía si cumple)."""
    try:
        arbol = ast.parse(texto)
    except (SyntaxError, ValueError):
        return ['el módulo no se puede analizar']
    problemas = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Import, ast.ImportFrom)):
            problema = _import_permitido(nodo)
        elif isinstance(nodo, ast.Name) and (
                nodo.id in LLAMADAS_PROHIBIDAS or nodo.id.startswith('__')):
            problema = f'nombre no permitido: {nodo.id}'
        elif isinstance(nodo, ast.Attribute) and (
                nodo.attr.startswith('_')
                or nodo.attr in ATRIBUTOS_PROHIBIDOS):
            problema = f'atributo no permitido: {nodo.attr}'
        elif isinstance(nodo, ast.Match):
            problema = 'match no permitido'
        else:
            problema = None
        if problema:
            problemas.append(f'línea {nodo.lineno}: {problema}')
    return problemas


def ruta_del_script(nombre, carpeta=None):
    """`Path` de `conectores/<nombre>.py` dentro de la carpeta o `ErrorScript`."""
    carpeta = Path(carpeta or CARPETA_SCRIPTS).resolve()
    ruta = carpeta / f'{nombre}.py'
    if ruta.is_symlink() or not ruta.is_file():
        raise ErrorScript('El script no existe en la carpeta de conectores.')
    if ruta.resolve().parent != carpeta:
        raise ErrorScript('El script está fuera de la carpeta de conectores.')
    return ruta


def cargar_script(nombre, carpeta=None):
    """Módulo del script revisado e importado, o `ErrorScript`."""
    ruta = ruta_del_script(nombre, carpeta)
    try:
        texto = ruta.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        raise ErrorScript('No se pudo leer el script.') from None
    violaciones = revisar_codigo(texto)
    if violaciones:
        raise ErrorScript('El script no cumple las reglas: '
                          + '; '.join(violaciones[:3]) + '.')
    # Se ejecuta el texto ya revisado (no el archivo ni un `.pyc` del disco).
    modulo = types.ModuleType(PREFIJO_MODULO + nombre)
    modulo.__file__ = str(ruta)
    try:
        exec(compile(texto, str(ruta), 'exec'), modulo.__dict__)  # noqa: S102
    except Exception as exc:  # solo el tipo: el texto es del script
        logger.warning('Conectores: el script %s falló al importarse (%s).',
                       nombre, type(exc).__name__)
        raise ErrorScript('El script falló al importarse.') from None
    faltan = [f for f in FUNCIONES if not callable(getattr(modulo, f, None))]
    if faltan:
        raise ErrorScript('Al script le faltan: ' + ', '.join(faltan) + '.')
    if (hasattr(modulo, 'validar_params')
            and not callable(modulo.validar_params)):
        raise ErrorScript('`validar_params` debe ser una función.')
    return modulo


def problemas_de_params(modulo, params):
    """`validar_params` del script como lista de mensajes (con su campo)."""
    validar = getattr(modulo, 'validar_params', None)
    if validar is None:
        return []
    try:
        errores = validar(dict(params))
    except Exception as exc:  # un script roto no tumba la validación
        logger.warning('Conectores: validar_params falló (%s).',
                       type(exc).__name__)
        return ['`validar_params` del script falló.']
    if not isinstance(errores, dict):
        return ['`validar_params` del script debe devolver {campo: mensaje}.']
    return [f'`params.{campo}`: {str(mensaje)[:LARGO_MENSAJE_PARAMS]}'
            for campo, mensaje in errores.items()]


@dataclass(frozen=True)
class EntradaCatalogo:
    """Entrada lista para ejecutar si `lista` (sin problemas y activa)."""

    clave: str
    activo: bool
    definicion: object = None
    modulo: object = None
    problemas: tuple = ()

    @property
    def lista(self):
        return bool(self.activo and self.definicion and self.modulo
                    and not self.problemas)


@dataclass(frozen=True)
class Catalogo:
    entradas: dict
    problemas_generales: tuple = ()

    def problemas(self):
        """`[(clave o None, mensaje)]` de todo lo que impide usar algo."""
        lista = [(None, m) for m in self.problemas_generales]
        for clave, entrada in sorted(self.entradas.items()):
            lista.extend((clave, m) for m in entrada.problemas)
        return lista


def _entrada(leida: EntradaLeida, carpeta):
    if leida.definicion is None:
        return EntradaCatalogo(leida.clave, leida.activo,
                               problemas=leida.problemas)
    definicion = leida.definicion
    try:
        modulo = cargar_script(definicion.script, carpeta)
    except ErrorScript as exc:
        return EntradaCatalogo(leida.clave, leida.activo, definicion,
                               problemas=(str(exc),))
    problemas = (problemas_de_params(modulo, definicion.params)
                 if leida.activo else [])
    return EntradaCatalogo(leida.clave, leida.activo, definicion, modulo,
                           tuple(problemas))


def cargar_catalogo(ruta=None, entorno=None, carpeta=None):
    """Lee el YAML, valida cada entrada e importa sus scripts."""
    lectura = leer_definiciones(ruta, entorno)
    return Catalogo({clave: _entrada(leida, carpeta)
                     for clave, leida in lectura.entradas.items()},
                    lectura.problemas_generales)
