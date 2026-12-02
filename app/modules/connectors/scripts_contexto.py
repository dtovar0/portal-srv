"""Contexto que recibe cada script de `conectores/` (FNC-224).

`ctx` da al script solo lo que necesita:
- `cuenta`: correo de la cuenta del portal (dato del servidor, en minúsculas);
- `nivel`: `usuario` o `admin`; `plataforma`: clave de la plataforma;
- `params`: copia de los `params` del YAML (cambiarla no afecta a otras
  ejecuciones);
- `usuario`: uid de LDAP de la cuenta, buscado la primera vez que se pide y guardado (`usuario_directorio`,
  FNC-222); sin uid, la operación termina con un error claro y nunca con el
  correo;
- `credencial`: la resuelta por `credenciales.py` (`.secreto`, `.usuario`);
  su `repr` y el del contexto no la muestran y nunca se registra;
- `http`: cliente HTTPS **atado al destino del YAML**.

`ClienteHttp` reutiliza el transporte de `api_http`: host de la lista blanca
(revalidada por el proveedor en cada ejecución), IP pública con DNS fijado
(anti-*rebinding*), TLS verificado, sin redirecciones, respuesta acotada y
tiempos de `CONNECTOR_TIMEOUT_SECONDS`. El script no elige el host ni abre
conexiones por su cuenta. Lo que envía pasa por la misma codificación segura
que las plantillas del conector `api`: ruta de caracteres seguros, consulta
codificada por porcentaje y cuerpo con `json.dumps` (ASCII).

Un fallo de red, HTTP o de respuesta se lanza como `FalloDeConector` con el
`ResultadoProveedor` ya clasificado y sin el cuerpo de la respuesta; el
adaptador (`scripts_conector.py`) lo convierte en el resultado de la
operación. El script no lo captura.
"""
import json
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from app.modules.connectors import api_respuesta
from app.modules.connectors.api_http import (_RUTA, CABECERAS_RESERVADAS,
                                             ESQUEMA_BASIC, ESQUEMA_BEARER,
                                             LARGO_MAXIMO_RUTA,
                                             MAXIMO_CONSULTA, METODOS,
                                             METODOS_CON_CUERPO, ConectorApi,
                                             _valores_seguros)
from app.modules.connectors.base import SolicitudConector
from app.modules.connectors.destino_seguro import (DestinoNoPermitido,
                                                   ErrorResolucion,
                                                   resolver_seguro)
from app.modules.provisioning.providers import (ResultadoProveedor, permanente,
                                                transitorio)
from app.modules.provisioning.saneo import (MOTIVO_CONFIGURACION_INVALIDA,
                                            MOTIVO_CREDENCIAL_NO_ENCONTRADA,
                                            MOTIVO_DESTINO_NO_PERMITIDO,
                                            MOTIVO_RED,
                                            MOTIVO_RESPUESTA_NO_VALIDA,
                                            MOTIVO_TLS, MOTIVO_VALOR_NO_VALIDO)

AUTENTICACIONES = (ESQUEMA_BEARER, ESQUEMA_BASIC)
MAXIMO_LLAMADAS = 10
MAXIMO_CUERPO_BYTES = 8192
MAXIMO_VALOR_CONSULTA = 200


class FalloDeConector(Exception):
    """Termina la operación con `resultado` (permanente o transitorio)."""

    def __init__(self, resultado):
        super().__init__(resultado.motivo)
        self.resultado = resultado


@dataclass(frozen=True)
class RespuestaScript:
    """Respuesta 2xx (o de un estado aceptado): `datos` es el JSON ya
    analizado, o `None` si el cuerpo vino vacío."""

    estado: int
    datos: Any = None


class ClienteHttp:
    """Cliente HTTPS del script, atado al `Destino` del conector."""

    def __init__(self, destino, credencial, transporte=None, getaddrinfo=None,
                 archivo_ca=None):
        # Se reutilizan el envío, el contexto TLS y las cabeceras de `api_http`.
        self._api = ConectorApi(destino, credencial, transporte=transporte,
                                getaddrinfo=getaddrinfo or socket.getaddrinfo,
                                archivo_ca=archivo_ca)
        self._destino = destino
        self._llamadas = 0

    def __repr__(self):
        return '<ClienteHttp>'

    @staticmethod
    def _fallo(motivo):
        return FalloDeConector(permanente(motivo))

    def _ruta(self, ruta, consulta):
        if (not isinstance(ruta, str) or not ruta.startswith('/')
                or len(ruta) > LARGO_MAXIMO_RUTA
                or _RUTA.fullmatch(ruta) is None
                or '..' in ruta.split('/') or '//' in ruta):
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO)
        if not consulta:
            return ruta
        if (not isinstance(consulta, dict) or len(consulta) > MAXIMO_CONSULTA
                or not all(isinstance(k, str) and isinstance(v, (str, int))
                           and not isinstance(v, bool)
                           and len(str(v)) <= MAXIMO_VALOR_CONSULTA
                           for k, v in consulta.items())):
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO)
        return ruta + '?' + urlencode({k: str(v) for k, v in consulta.items()},
                                      quote_via=quote)

    def _cuerpo(self, metodo, cuerpo):
        if cuerpo is None:
            return None
        if metodo not in METODOS_CON_CUERPO:
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO)
        try:
            datos = json.dumps(cuerpo, separators=(',', ':')).encode('ascii')
        except (TypeError, ValueError, RecursionError):
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO) from None
        if len(datos) > MAXIMO_CUERPO_BYTES:
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO)
        return datos

    def _enviar(self, metodo, ruta, cabeceras, cuerpo):
        contexto = self._api._contexto()
        if contexto is None:
            raise self._fallo(MOTIVO_TLS)
        try:
            ips = resolver_seguro(self._destino.host, self._destino.puerto,
                                  self._api._getaddrinfo)
        except DestinoNoPermitido:
            raise self._fallo(MOTIVO_DESTINO_NO_PERMITIDO) from None
        except ErrorResolucion:
            raise FalloDeConector(transitorio(MOTIVO_RED)) from None
        respuesta = self._api._enviar(ips, metodo, ruta, cabeceras, cuerpo,
                                      contexto, True)
        if isinstance(respuesta, ResultadoProveedor):
            raise FalloDeConector(respuesta)
        return respuesta

    def solicitar(self, metodo, ruta, *, cuerpo=None, consulta=None,
                  auth=ESQUEMA_BEARER, aceptar=()):
        """Una petición al destino; `RespuestaScript` o `FalloDeConector`.

        - `ruta`: de `[A-Za-z0-9._~/:-]`, sin `..`; no lleva valores variables
          (esos van en `consulta` o en `cuerpo`).
        - `cuerpo`: estructura JSON (solo POST, PUT o PATCH) de hasta
          `MAXIMO_CUERPO_BYTES`.
        - `auth`: `bearer` o `basic` con la credencial del YAML, o `None`.
        - `aceptar`: estados no 2xx que el script quiere recibir en lugar de
          un fallo.
        """
        if metodo not in METODOS:
            raise self._fallo(MOTIVO_VALOR_NO_VALIDO)
        self._llamadas += 1
        if self._llamadas > MAXIMO_LLAMADAS:
            raise self._fallo(MOTIVO_CONFIGURACION_INVALIDA)
        ruta_final = self._ruta(ruta, consulta)
        datos = self._cuerpo(metodo, cuerpo)
        cabeceras = {'Accept': 'application/json'}
        if datos is not None:
            cabeceras['Content-Type'] = 'application/json'
        if auth is not None:
            if auth not in AUTENTICACIONES:
                raise self._fallo(MOTIVO_CONFIGURACION_INVALIDA)
            cabecera = self._api._cabecera_auth({'esquema': auth})
            if cabecera is None or cabecera[0].lower() in (
                    CABECERAS_RESERVADAS - {'authorization'}):
                raise self._fallo(MOTIVO_CREDENCIAL_NO_ENCONTRADA)
            cabeceras[cabecera[0]] = cabecera[1]
        respuesta = self._enviar(metodo, ruta_final, cabeceras, datos)
        if not 200 <= respuesta.estado < 300 and respuesta.estado not in aceptar:
            raise FalloDeConector(ConectorApi._error_http(respuesta.estado))
        return RespuestaScript(respuesta.estado, self._json(respuesta))

    def _json(self, respuesta):
        if not respuesta.excedido and not respuesta.cuerpo.strip():
            return None
        try:
            return api_respuesta.parsear(respuesta)
        except api_respuesta.RespuestaNoValida:
            raise self._fallo(MOTIVO_RESPUESTA_NO_VALIDA) from None


class Contexto:
    """Ver el módulo. `solicitud` es la `SolicitudConector` del servidor."""

    __slots__ = ('cuenta', 'nivel', 'plataforma', 'params', 'http',
                 '_credencial', '_solicitud', '_uid')

    def __init__(self, solicitud: SolicitudConector, plataforma, params,
                 credencial, http):
        self.cuenta = solicitud.cuenta
        self.nivel = solicitud.nivel
        self.plataforma = plataforma
        self.params = params
        self.http = http
        self._credencial = credencial
        self._solicitud = solicitud
        self._uid = None

    def __repr__(self):
        return f'<Contexto plataforma={self.plataforma} nivel={self.nivel}>'

    @property
    def credencial(self):
        return self._credencial

    @property
    def usuario(self):
        """uid de LDAP de la cuenta; `FalloDeConector` si no se obtiene."""
        if self._uid is None:
            uid, error = ConectorApi._usuario_ldap(self._solicitud)
            if error is not None:
                raise FalloDeConector(error)
            self._uid = uid
        return self._uid


def cuenta_segura(solicitud):
    """`True` si la cuenta y el nivel pueden viajar al destino (mismas reglas
    que las plantillas del conector `api`)."""
    return _valores_seguros(solicitud)
