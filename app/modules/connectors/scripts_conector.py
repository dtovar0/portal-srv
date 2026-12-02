"""Adaptador de un script de `conectores/` a la interfaz `Conector` (FNC-224).

El proveedor (`provider.py`) lo trata como a cualquier tipo: `otorgar`,
`revocar` y `consultar` con la `SolicitudConector`. Aquí se arma el `ctx` del
script (`scripts_contexto.py`) y se termina cada operación:

- `FalloDeConector` (red, HTTP, respuesta, uid) → su resultado ya clasificado.
- Los `params` se revalidan en cada operación con el `validar_params` del
  script; si fallan, permanente `configuracion_invalida`.
- Cuenta o nivel inseguros → permanente `valor_no_valido`, sin llamar al
  script.
- El resultado debe ser un `ResultadoProveedor`; `consultar` con éxito debe
  decir `presente` (booleano). Una excepción del script la trata el proveedor
  como transitoria `inesperado`, sin guardar su texto.
"""
import copy
import logging
from dataclasses import dataclass, field

from app.modules.connectors.base import Conector
from app.modules.connectors.registry import TipoConector
from app.modules.connectors.scripts_cargador import problemas_de_params
from app.modules.connectors.scripts_contexto import (ClienteHttp, Contexto,
                                                     FalloDeConector,
                                                     cuenta_segura)
from app.modules.provisioning.providers import ResultadoProveedor, permanente
from app.modules.provisioning.saneo import (MOTIVO_CONFIGURACION_INVALIDA,
                                            MOTIVO_INESPERADO,
                                            MOTIVO_VALOR_NO_VALIDO)

logger = logging.getLogger(__name__)

OPERACION_CONSULTAR = 'consultar'


class ConectorScript(Conector):
    """`transporte`, `getaddrinfo` y `archivo_ca` se inyectan en las pruebas."""

    def __init__(self, destino, credencial, modulo, clave, transporte=None,
                 getaddrinfo=None, archivo_ca=None):
        super().__init__(destino, credencial)
        self._modulo = modulo
        self._clave = clave
        self._http = dict(transporte=transporte, getaddrinfo=getaddrinfo,
                          archivo_ca=archivo_ca)

    def _ejecutar(self, nombre, solicitud):
        params = copy.deepcopy(dict(self.destino.params))
        if problemas_de_params(self._modulo, params):
            return permanente(MOTIVO_CONFIGURACION_INVALIDA)
        if not cuenta_segura(solicitud):
            return permanente(MOTIVO_VALOR_NO_VALIDO)
        contexto = Contexto(
            solicitud, self._clave, params, self.credencial,
            ClienteHttp(self.destino, self.credencial, **self._http))
        try:
            resultado = getattr(self._modulo, nombre)(contexto)
        except FalloDeConector as fallo:
            return fallo.resultado
        if not isinstance(resultado, ResultadoProveedor) or (
                nombre == OPERACION_CONSULTAR and resultado.exito
                and not isinstance(resultado.presente, bool)):
            logger.error('Conectores: el script de %s devolvió algo fuera del '
                         'contrato al %s.', self._clave, nombre)
            return permanente(MOTIVO_INESPERADO)
        return resultado

    def otorgar(self, solicitud):
        return self._ejecutar('otorgar', solicitud)

    def revocar(self, solicitud):
        return self._ejecutar('revocar', solicitud)

    def consultar(self, solicitud):
        return self._ejecutar(OPERACION_CONSULTAR, solicitud)


TIPO_EN_CODIGO = 'codigo'


@dataclass(frozen=True)
class ConfiguracionEnCodigo:
    """Lo que el proveedor lee de una configuración, con la forma de
    `PlatformConnector` (sin fila en la base de datos: `id` es `None`)."""

    platform_id: int
    host: str
    port: int
    params: dict
    credential_ref: str | None
    # FNC-229: credencial escrita en el YAML (nunca se muestra).
    credencial_en_valor: object = field(default=None, repr=False)
    id: None = None
    active: bool = True
    type: str = TIPO_EN_CODIGO


def configuracion_de_entrada(entrada, plataforma_id):
    definicion = entrada.definicion
    return ConfiguracionEnCodigo(
        platform_id=plataforma_id, host=definicion.destino,
        port=definicion.puerto, params=definicion.params,
        credential_ref=definicion.credencial,
        credencial_en_valor=definicion.valores)


def tipo_de_entrada(entrada):
    """`TipoConector` que fabrica el adaptador del script de la entrada."""
    def fabrica(destino, credencial):
        return ConectorScript(destino, credencial, entrada.modulo,
                              entrada.clave)

    def validar(params):
        return {}
    return TipoConector(TIPO_EN_CODIGO, fabrica, validar)
