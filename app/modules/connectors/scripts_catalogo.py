"""Catálogo de conectores en código para el proveedor (FNC-224).

- `obtener_catalogo()`: lee y valida el YAML y sus scripts una vez y lo guarda
  en memoria hasta que cambie el YAML o un script (fecha y tamaño); así un
  cambio se toma sin reiniciar y cada operación no vuelve a importar.
- `entrada_en_codigo(plataforma)`: la entrada de la plataforma (por
  `identificador(nombre)`, igual que su grupo del directorio) o `None`. Con
  entrada, el conector del YAML manda y el de la base de datos no se usa.
- Una clave que dan dos plataformas deja a ambas sin conector (nunca se toma
  el de otra por el nombre); los admins de área no pueden poner a una
  plataforma un nombre cuya clave es del YAML (`platforms/api.py`).
- Un problema se registra en el log con su clave y mensaje (sin secretos); el
  portal sigue funcionando y esa plataforma queda sin conector.
"""
import logging
import threading

from app.modules.connectors.scripts_cargador import (Catalogo, EntradaCatalogo,
                                                     cargar_catalogo,
                                                     ruta_del_script)
from app.modules.connectors.scripts_config import (clave_visible,
                                                   ruta_del_archivo)
from app.modules.platforms.grupos import identificador

logger = logging.getLogger(__name__)

_CANDADO = threading.Lock()
_GUARDADO = {'firma': None, 'catalogo': None}


def _estado(ruta):
    try:
        info = ruta.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size, info.st_mode)


def _firma(catalogo=None):
    ruta, _ = ruta_del_archivo()
    partes = [str(ruta), _estado(ruta)]
    if catalogo is not None:
        for clave, entrada in sorted(catalogo.entradas.items()):
            if entrada.definicion is not None:
                try:
                    partes.append(_estado(ruta_del_script(
                        entrada.definicion.script)))
                except Exception:  # script ausente: la firma lo refleja
                    partes.append(None)
    return tuple(partes)


def registrar_problemas(catalogo):
    for clave, mensaje in catalogo.problemas():
        logger.error('Conectores en código: %s%s',
                     f'[{clave_visible(clave)}] ' if clave else '', mensaje)


def obtener_catalogo():
    with _CANDADO:
        if (_GUARDADO['catalogo'] is not None
                and _firma(_GUARDADO['catalogo']) == _GUARDADO['firma']):
            return _GUARDADO['catalogo']
        catalogo = cargar_catalogo()
        _GUARDADO.update(firma=_firma(catalogo), catalogo=catalogo)
        registrar_problemas(catalogo)
        return catalogo


def limpiar_catalogo():
    with _CANDADO:
        _GUARDADO.update(firma=None, catalogo=None)


def clave_de(plataforma):
    return identificador(getattr(plataforma, 'name', '') or '')


def plataformas_con_clave(clave):
    """Ids de las plataformas cuyo nombre da `clave`."""
    from app.modules.core.models import Platform  # import diferido
    return [p.id for p in Platform.query.all() if clave_de(p) == clave]


MENSAJE_CLAVE_AMBIGUA = ('La clave corresponde a más de una plataforma: '
                         'renombra una para que cada una tenga la suya.')
# FNC-226: la clave del YAML no coincide con el nombre de ninguna plataforma
# (p. ej. mal escrita): activa es un problema; inactiva, solo un aviso.
MENSAJE_SIN_PLATAFORMA = ('No hay ninguna plataforma con esta clave: revisa que '
                          'coincida con el nombre de la plataforma en minúsculas, '
                          'sin acentos y con "-" entre palabras.')


def entrada_en_codigo(plataforma):
    """`EntradaCatalogo` de la plataforma o `None` si el YAML no la declara.

    Si otra plataforma da la misma clave (p. ej. «ZABBIX» y «Zabbix»), ninguna
    usa el conector: la entrada queda con un problema y el trabajo falla
    (nadie toma el conector de otra por el nombre).
    """
    if plataforma is None:
        return None
    catalogo: Catalogo = obtener_catalogo()
    clave = clave_de(plataforma)
    entrada = catalogo.entradas.get(clave)
    if entrada is None or len(plataformas_con_clave(clave)) <= 1:
        return entrada
    return EntradaCatalogo(clave, entrada.activo, entrada.definicion,
                           problemas=entrada.problemas + (
                               MENSAJE_CLAVE_AMBIGUA,))


def claves_en_codigo():
    return frozenset(obtener_catalogo().entradas)
