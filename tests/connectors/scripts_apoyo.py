"""Apoyo de las pruebas de los conectores en código (FNC-224)."""
import json
import socket
from pathlib import Path

from app.modules.connectors.http_transporte import RespuestaHttp
from tests.connectors.test_api_http import PUBLICA

HOST = 'zabbix.pruebas.local'
REFERENCIA = 'pokemon/zabbix-api'
SECRETO = 'Token-Ficticio-De-Prueba'
RAIZ = Path(__file__).resolve().parents[2]
SCRIPT_ZABBIX = RAIZ / 'conectores' / 'zabbix.py'

POR_NIVEL = {'usuario': {'rol': '1', 'grupo': '7'},
             'admin': {'rol': '3', 'grupo': '9'}}

SCRIPT_MINIMO = '''
from app.modules.provisioning.providers import ResultadoProveedor
from app.modules.provisioning.tipos import RESULTADO_EXITOSO


def otorgar(ctx):
    return ResultadoProveedor(RESULTADO_EXITOSO)


def revocar(ctx):
    return ResultadoProveedor(RESULTADO_EXITOSO)


def consultar(ctx):
    return ResultadoProveedor(RESULTADO_EXITOSO, presente=True)
'''


def yaml_zabbix(clave='zabbix', destino=HOST, credencial=REFERENCIA,
                activo='true', script='zabbix', extra=''):
    return f'''
{clave}:
  script: {script}
  destino: {destino}
  credencial: {credencial}
  activo: {activo}
  params:
    por_nivel:
      usuario: {{rol: "1", grupo: "7"}}
      admin: {{rol: "3", grupo: "9"}}
{extra}'''


def entorno(**extra):
    return {'CONNECTOR_ALLOWED_HOSTS': HOST, **extra}


def preparar(tmp_path, yaml_texto, scripts=None):
    """`(ruta_yaml, carpeta)` con el YAML y los scripts (`nombre: código`)."""
    carpeta = tmp_path / 'conectores'
    carpeta.mkdir(exist_ok=True)
    if scripts is None:
        scripts = {'zabbix': SCRIPT_ZABBIX.read_text(encoding='utf-8')}
    for nombre, codigo in scripts.items():
        (carpeta / f'{nombre}.py').write_text(codigo, encoding='utf-8')
    ruta = carpeta / 'conectores.yaml'
    ruta.write_text(yaml_texto, encoding='utf-8')
    return ruta, carpeta


class Transporte:
    """Responde `(estado, objeto)` o `estado`; guarda las llamadas."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def enviar(self, ip, host, puerto, metodo, ruta, cabeceras, cuerpo,
               tiempo_espera, contexto, limite_cuerpo=None):
        self.llamadas.append({'metodo': metodo, 'ruta': ruta, 'host': host,
                              'cabeceras': cabeceras,
                              'cuerpo': json.loads(cuerpo) if cuerpo else None,
                              'limite': limite_cuerpo})
        respuesta = self.respuestas.pop(0)
        if isinstance(respuesta, RespuestaHttp):
            return respuesta
        estado, contenido = respuesta if isinstance(respuesta, tuple) else (
            respuesta, None)
        datos = (contenido if isinstance(contenido, bytes)
                 else json.dumps(contenido).encode()
                 if contenido is not None else b'')
        return RespuestaHttp(estado, datos)


def resultado_rpc(valor):
    return 200, {'jsonrpc': '2.0', 'result': valor, 'id': 1}


def error_rpc(codigo=-32602, datos='Invalid params.'):
    return 200, {'jsonrpc': '2.0', 'id': 1,
                 'error': {'code': codigo, 'message': 'Invalid params.',
                           'data': datos}}


def dns_publico(host, puerto, **_):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (PUBLICA, puerto))]
