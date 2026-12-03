"""Conector `api` genérico con respuesta JSON, valores por nivel, `{usuario}` y
pasos encadenados (FNC-222). La configuración de Zabbix 7.2 (JSON-RPC) es solo
un `params`: no hay código específico de Zabbix. Sin red: transporte y DNS
falsos."""
import copy
import json
import socket

import pytest
from ldap3.core.exceptions import LDAPCommunicationError

from app import db
from app.authz import ROLE_ADMIN
from app.modules.connectors import api_http, usuario_directorio
from app.modules.connectors.api_http import ConectorApi, validar_params
from app.modules.connectors.base import (Destino, SolicitudConector,
                                         UsuarioNoResuelto)
from app.modules.connectors.credenciales import Credencial
from app.modules.connectors.http_transporte import RespuestaHttp
from app.modules.connectors.provider import ProveedorConector
from app.modules.connectors.tipos import TIPO_API
from app.modules.directory.ldap_client import (ErrorDirectorio,
                                               PersonaAmbigua,
                                               UsuarioDirectorio)
from app.modules.platforms.tipos import NIVEL_ADMIN, NIVEL_USUARIO
from app.modules.provisioning.providers import (Operacion, permanente,
                                                transitorio)
from app.modules.provisioning.tipos import (RESULTADO_ERROR_PERMANENTE,
                                            RESULTADO_ERROR_TRANSITORIO,
                                            RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)
from tests import fabricas
from tests.connectors.test_api_http import PUBLICA, dns

HOST = 'zabbix.pruebas.local'
SECRETO = 'Token-Ficticio-De-Prueba'
RUTA = '/api_jsonrpc.php'


def rpc(metodo, params):
    return {'jsonrpc': '2.0', 'method': metodo, 'params': params, 'id': 1}


def _paso_get():
    return {'metodo': 'POST', 'ruta': RUTA,
            'cuerpo': rpc('user.get', {'filter': {'username': '{usuario}'},
                                       'output': ['userid']})}


# Ejemplo del contrato (1.8): crear y borrar usuarios en Zabbix 7.2.
ZABBIX = {
    'auth': {'esquema': 'bearer'},
    'por_nivel': {'usuario': {'rol': '1', 'grupo': '7'},
                  'admin': {'rol': '2', 'grupo': '8'}},
    'otorgar': {
        'metodo': 'POST', 'ruta': RUTA,
        'cuerpo': rpc('user.create', {
            'username': '{usuario}', 'roleid': '{nivel.rol}',
            'usrgrps': [{'usrgrpid': '{nivel.grupo}'}]}),
        'evaluar': {'error': 'error', 'error_sin_cambios': ['already exists']}},
    'consultar': {**_paso_get(), 'evaluar': {'error': 'error',
                                             'ausente_si_vacio': 'result'}},
    'revocar': [
        {**_paso_get(), 'evaluar': {'error': 'error'},
         'capturar': {'userid': 'result.0.userid'},
         'si_falta_captura': 'sin_cambios'},
        {'metodo': 'POST', 'ruta': RUTA,
         'cuerpo': rpc('user.delete', ['{capturado.userid}']),
         'evaluar': {'error': 'error'}}],
}


def zabbix(**cambios):
    valores = copy.deepcopy(ZABBIX)
    valores.update(cambios)
    return valores


def uid(valor='ana.ruiz'):
    return lambda: valor


def solicitud(nivel=NIVEL_USUARIO, usuario_ldap=uid()):
    return SolicitudConector(id_operacion='1', clave_idempotencia='c-1',
                             operacion='otorgar', nivel=nivel,
                             plataforma_id=7, cuenta='ana.ruiz@pruebas.local',
                             usuario_ldap=usuario_ldap)


class Transporte:
    """Responde `(estado, objeto)` o `estado`; guarda las llamadas."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def enviar(self, ip, host, puerto, metodo, ruta, cabeceras, cuerpo,
               tiempo_espera, contexto, limite_cuerpo=None):
        self.llamadas.append({'metodo': metodo, 'ruta': ruta,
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


def conector(transporte, params=None):
    destino = Destino(host=HOST, puerto=443, params=params or zabbix(),
                      tiempo_espera=5)
    return ConectorApi(destino, Credencial(secreto=SECRETO),
                       transporte=transporte, getaddrinfo=dns(PUBLICA))


def ok(resultado=None):
    return (200, {'jsonrpc': '2.0', 'result': resultado, 'id': 1})


def error_rpc(mensaje='Invalid params.', data='detalle', codigo=-32602):
    return (200, {'jsonrpc': '2.0', 'id': 1,
                  'error': {'code': codigo, 'message': mensaje, 'data': data}})


# --------------------------------------------------------------------------- #
# Zabbix simulado
# --------------------------------------------------------------------------- #

def test_el_ejemplo_de_zabbix_es_un_params_valido():
    assert validar_params(ZABBIX) == {}


def test_otorgar_crea_el_usuario_sin_contrasena_y_por_nivel():
    transporte = Transporte(ok({'userids': ['9']}))
    resultado = conector(transporte).otorgar(solicitud(NIVEL_ADMIN))
    assert resultado.resultado == RESULTADO_EXITOSO
    (llamada,) = transporte.llamadas
    assert (llamada['metodo'], llamada['ruta']) == ('POST', RUTA)
    assert llamada['cabeceras']['Authorization'] == f'Bearer {SECRETO}'
    assert llamada['cuerpo'] == rpc('user.create', {
        'username': 'ana.ruiz', 'roleid': '2', 'usrgrps': [{'usrgrpid': '8'}]})
    assert 'passwd' not in json.dumps(llamada['cuerpo'])
    assert llamada['limite'] == api_http.MAXIMO_RESPUESTA_BYTES


def test_otorgar_nivel_usuario_usa_sus_valores():
    transporte = Transporte(ok({'userids': ['9']}))
    conector(transporte).otorgar(solicitud(NIVEL_USUARIO))
    parametros = transporte.llamadas[0]['cuerpo']['params']
    assert (parametros['roleid'], parametros['usrgrps']) == (
        '1', [{'usrgrpid': '7'}])


def test_otorgar_usuario_que_ya_existe_es_sin_cambios():
    transporte = Transporte(error_rpc(
        'Invalid params.', 'User with username "ana.ruiz" already exists.'))
    resultado = conector(transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS


def test_error_jsonrpc_es_permanente_sin_guardar_el_texto_del_tercero():
    transporte = Transporte(error_rpc('Datos-Privados-Del-Tercero',
                                      'otro-dato-privado'))
    resultado = conector(transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'http_rechazado'
    assert 'Privados' not in resultado.detalle
    assert 'privado' not in resultado.detalle
    assert resultado.detalle == 'error de la API (código -32602)'


def test_consultar_presente_y_ausente():
    presente = conector(Transporte(ok([{'userid': '5'}]))).consultar(
        solicitud())
    ausente = conector(Transporte(ok([]))).consultar(solicitud())
    assert (presente.resultado, presente.presente) == (RESULTADO_EXITOSO, True)
    assert (ausente.resultado, ausente.presente) == (RESULTADO_EXITOSO, False)


def test_consultar_con_error_jsonrpc_es_error():
    resultado = conector(Transporte(error_rpc())).consultar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE


def test_consultar_con_resultado_que_no_es_lista_es_respuesta_no_valida():
    resultado = conector(Transporte(ok({'a': 1}))).consultar(solicitud())
    assert resultado.motivo == 'respuesta_no_valida'


def test_revocar_en_dos_pasos_usa_el_userid_capturado():
    transporte = Transporte(ok([{'userid': '42'}]), ok(['42']))
    resultado = conector(transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_EXITOSO
    consulta, baja = transporte.llamadas
    assert consulta['cuerpo']['method'] == 'user.get'
    assert consulta['cuerpo']['params']['filter'] == {'username': 'ana.ruiz'}
    assert baja['cuerpo'] == rpc('user.delete', ['42'])
    assert baja['cabeceras']['Authorization'] == f'Bearer {SECRETO}'


def test_revocar_inexistente_es_sin_cambios_y_no_llama_a_user_delete():
    transporte = Transporte(ok([]))
    resultado = conector(transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS
    assert len(transporte.llamadas) == 1


def test_error_en_el_segundo_paso_lo_indica_en_el_detalle():
    transporte = Transporte(ok([{'userid': '42'}]), error_rpc())
    resultado = conector(transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.detalle.endswith('(paso 2)')


def test_estado_http_del_segundo_paso_se_clasifica_con_su_paso():
    resultado = conector(Transporte(ok([{'userid': '42'}]), 503)).revocar(
        solicitud())
    assert resultado.resultado == RESULTADO_ERROR_TRANSITORIO
    assert resultado.detalle == 'HTTP 503 (paso 2)'


def test_un_404_en_el_primer_paso_de_revocar_es_sin_cambios():
    resultado = conector(Transporte(404)).revocar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS


@pytest.mark.parametrize('cuerpo', [b'esto no es json', b'', b'[' * 5000,
                                    b'\xff\xfe'])
def test_json_invalido_es_permanente(cuerpo):
    resultado = conector(Transporte((200, cuerpo))).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'respuesta_no_valida'


def test_respuesta_mayor_que_el_limite_es_permanente():
    transporte = Transporte(RespuestaHttp(200, b'', True))
    resultado = conector(transporte).otorgar(solicitud())
    assert resultado.motivo == 'respuesta_no_valida'


@pytest.mark.parametrize('userid', ['1/../2', 'a?b', 'a#b', 'a\nb', '..', '.',
                                    'a\\b', '', 'x' * 101, True, {'a': 1}])
def test_valor_capturado_inseguro_no_llega_al_segundo_paso(userid):
    transporte = Transporte(ok([{'userid': userid}]), ok(['x']))
    resultado = conector(transporte).revocar(solicitud())
    assert resultado.motivo == 'respuesta_no_valida'
    assert len(transporte.llamadas) == 1


def test_valor_capturado_numerico_se_convierte_a_texto():
    transporte = Transporte(ok([{'userid': 42}]), ok(['42']))
    conector(transporte).revocar(solicitud())
    assert transporte.llamadas[1]['cuerpo']['params'] == ['42']


def test_captura_codificada_en_la_ruta_y_la_consulta():
    params = zabbix(revocar=[
        {'metodo': 'POST', 'ruta': RUTA, 'cuerpo': {'a': 'b'},
         'capturar': {'id': 'id'}},
        {'metodo': 'DELETE', 'ruta': '/u/{capturado.id}',
         'consulta': {'q': '{capturado.id}'}}])
    transporte = Transporte((200, {'id': 'a b%2F&'}), 204)
    conector(transporte, params).revocar(solicitud())
    assert transporte.llamadas[1]['ruta'] == '/u/a%20b%252F%26?q=a%20b%252F%26'


def test_captura_ausente_sin_la_opcion_es_error():
    params = zabbix()
    del params['revocar'][0]['si_falta_captura']
    resultado = conector(Transporte(ok([])), params).revocar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'respuesta_no_valida'


def test_error_sin_cambios_por_codigo_entero():
    params = zabbix()
    params['otorgar']['evaluar']['error_sin_cambios'] = [-32602]
    resultado = conector(Transporte(error_rpc()), params).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS


def test_error_sin_cambios_no_distingue_mayusculas_en_message():
    params = zabbix()
    params['otorgar']['evaluar']['error_sin_cambios'] = ['ALREADY EXISTS']
    transporte = Transporte(error_rpc('Already exists', 'x'))
    assert conector(transporte, params).otorgar(
        solicitud()).resultado == RESULTADO_SIN_CAMBIOS


def test_el_secreto_nunca_va_en_el_cuerpo_ni_en_el_detalle():
    transporte = Transporte(error_rpc())
    resultado = conector(transporte).otorgar(solicitud())
    assert SECRETO not in json.dumps(transporte.llamadas[0]['cuerpo'])
    assert SECRETO not in (resultado.detalle or '')


def test_sin_redireccion_en_un_paso_es_permanente():
    resultado = conector(Transporte(302)).otorgar(solicitud())
    assert resultado.motivo == 'redireccion_no_permitida'


# --------------------------------------------------------------------------- #
# Marca {usuario}
# --------------------------------------------------------------------------- #

def test_usuario_resuelto_va_en_el_cuerpo():
    transporte = Transporte(ok())
    conector(transporte).otorgar(solicitud(usuario_ldap=uid('jperez')))
    assert transporte.llamadas[0]['cuerpo']['params']['username'] == 'jperez'


def test_sin_resolutor_de_usuario_es_permanente_y_no_llama():
    transporte = Transporte(ok())
    resultado = conector(transporte).otorgar(solicitud(usuario_ldap=None))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'usuario_inexistente'
    assert transporte.llamadas == []


def test_usuario_no_resuelto_termina_con_el_resultado_del_directorio():
    def falla():
        raise UsuarioNoResuelto(transitorio('directorio'))
    transporte = Transporte(ok())
    resultado = conector(transporte).otorgar(solicitud(usuario_ldap=falla))
    assert resultado.resultado == RESULTADO_ERROR_TRANSITORIO
    assert transporte.llamadas == []


@pytest.mark.parametrize('valor', ['', '..', 'a/..', 'a\nb', None, 5,
                                   'x' * 201])
def test_usuario_con_valor_no_valido_es_permanente(valor):
    transporte = Transporte(ok())
    resultado = conector(transporte).otorgar(
        solicitud(usuario_ldap=lambda: valor))
    assert resultado.motivo == 'valor_no_valido'
    assert transporte.llamadas == []


def test_usuario_con_caracteres_especiales_se_escapa_en_el_cuerpo():
    transporte = Transporte(ok())
    conector(transporte).otorgar(solicitud(usuario_ldap=uid('a"b\\c')))
    assert transporte.llamadas[0]['cuerpo']['params']['username'] == 'a"b\\c'


def test_usuario_en_la_ruta_se_codifica():
    params = zabbix(consultar={'metodo': 'GET', 'ruta': '/u/{usuario}'})
    transporte = Transporte(200)
    conector(transporte, params).consultar(solicitud(
        usuario_ldap=uid('a b/c?')))
    assert transporte.llamadas[0]['ruta'] == '/u/a%20b%2Fc%3F'


def test_sin_la_marca_no_se_consulta_el_directorio():
    def no_debe_llamarse():
        raise AssertionError('no se debe consultar LDAP')
    params = {'auth': {'esquema': 'bearer'},
              'otorgar': {'metodo': 'POST', 'ruta': '/u',
                          'cuerpo': {'e': '{correo}'}},
              'revocar': {'metodo': 'DELETE', 'ruta': '/u/{correo}'}}
    transporte = Transporte(201)
    resultado = conector(transporte, params).otorgar(
        solicitud(usuario_ldap=no_debe_llamarse))
    assert resultado.resultado == RESULTADO_EXITOSO


def test_nivel_sin_valores_en_por_nivel_es_permanente():
    params = zabbix()
    del params['por_nivel']['admin']
    transporte = Transporte(ok())
    resultado = conector(transporte, params).otorgar(solicitud(NIVEL_ADMIN))
    assert resultado.motivo == 'valor_no_valido'
    assert transporte.llamadas == []


# --------------------------------------------------------------------------- #
# Resolución del uid en el directorio
# --------------------------------------------------------------------------- #

class ClienteFalso:
    persona = UsuarioDirectorio(dn='uid=ana.ruiz,ou=x', identificador='ana.ruiz')
    error = None
    llamadas = []

    def __init__(self, configuracion=None):
        pass

    def buscar_por_correo(self, correo):
        ClienteFalso.llamadas.append(correo)
        if ClienteFalso.error:
            raise ClienteFalso.error
        return ClienteFalso.persona


@pytest.fixture
def directorio(monkeypatch):
    ClienteFalso.persona = UsuarioDirectorio(dn='uid=ana.ruiz,ou=x',
                                             identificador='ana.ruiz')
    ClienteFalso.error, ClienteFalso.llamadas = None, []
    monkeypatch.setattr(usuario_directorio, 'ClienteDirectorio', ClienteFalso)
    monkeypatch.setattr(usuario_directorio, 'directorio_activo',
                        lambda *a: True)
    monkeypatch.setattr(usuario_directorio, 'cargar_configuracion',
                        lambda *a: None)
    return ClienteFalso


def test_resolver_uid_usa_el_identificador_del_directorio(directorio):
    assert usuario_directorio.resolver_uid('ana.ruiz@pruebas.local') == (
        'ana.ruiz')
    assert directorio.llamadas == ['ana.ruiz@pruebas.local']


def test_resolver_uid_sin_persona_es_permanente_y_no_usa_el_correo(directorio):
    directorio.persona = None
    with pytest.raises(UsuarioNoResuelto) as exc:
        usuario_directorio.resolver_uid('ana.ruiz@pruebas.local')
    assert exc.value.resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert exc.value.resultado.motivo == 'usuario_inexistente'


def test_resolver_uid_ambiguo_es_permanente(directorio):
    directorio.error = PersonaAmbigua('ambigua')
    with pytest.raises(UsuarioNoResuelto) as exc:
        usuario_directorio.resolver_uid('a@b.c')
    assert exc.value.resultado.motivo == 'persona_ambigua'


def test_resolver_uid_con_directorio_caido_es_transitorio(directorio):
    directorio.error = ErrorDirectorio('x', LDAPCommunicationError('x'))
    with pytest.raises(UsuarioNoResuelto) as exc:
        usuario_directorio.resolver_uid('a@b.c')
    assert exc.value.resultado.resultado == RESULTADO_ERROR_TRANSITORIO


def test_resolver_uid_sin_directorio_configurado_es_permanente(directorio,
                                                               monkeypatch):
    monkeypatch.setattr(usuario_directorio, 'directorio_activo',
                        lambda *a: False)
    with pytest.raises(UsuarioNoResuelto) as exc:
        usuario_directorio.resolver_uid('a@b.c')
    assert exc.value.resultado.motivo == 'directorio_no_configurado'


def test_resolver_uid_con_configuracion_invalida_es_permanente(directorio,
                                                               monkeypatch):
    from app.modules.directory.configuracion import ErrorConfiguracionDirectorio

    def invalida(*a):
        raise ErrorConfiguracionDirectorio('x')
    monkeypatch.setattr(usuario_directorio, 'cargar_configuracion', invalida)
    with pytest.raises(UsuarioNoResuelto) as exc:
        usuario_directorio.resolver_uid('a@b.c')
    assert exc.value.resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert exc.value.resultado.motivo == 'directorio_no_configurado'


def test_resolver_uid_con_identificador_vacio_es_error(directorio):
    directorio.persona = UsuarioDirectorio(dn='uid=,ou=x', identificador='  ')
    with pytest.raises(UsuarioNoResuelto):
        usuario_directorio.resolver_uid('a@b.c')


# --------------------------------------------------------------------------- #
# Proveedor y endpoints de prueba con el formato nuevo
# --------------------------------------------------------------------------- #

@pytest.fixture
def zabbix_configurado(conector_noop, directorio, monkeypatch):
    plataforma, configuracion, usuario = conector_noop
    configuracion.type = TIPO_API
    configuracion.params = ZABBIX
    db.session.commit()
    transporte = Transporte()
    monkeypatch.setattr(api_http, 'TransporteHttps', lambda: transporte)
    monkeypatch.setattr(api_http.socket, 'getaddrinfo', lambda h, p, **_: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', (PUBLICA, p))])
    return plataforma, configuracion, usuario, transporte


def operacion(plataforma, usuario, nombre, nivel=NIVEL_USUARIO):
    return Operacion(id_operacion='1', clave_idempotencia='c-1',
                     operacion=nombre, nivel=nivel,
                     plataforma_id=plataforma.id, usuario_id=usuario.id)


def test_el_proveedor_resuelve_el_uid_en_ldap_al_otorgar(zabbix_configurado,
                                                         directorio):
    plataforma, _, usuario, transporte = zabbix_configurado
    transporte.respuestas = [ok({'userids': ['3']})]
    resultado = ProveedorConector().otorgar(
        operacion(plataforma, usuario, 'otorgar', NIVEL_ADMIN))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert directorio.llamadas == ['ana.ruiz@pruebas.local']
    assert transporte.llamadas[0]['cuerpo']['params']['username'] == 'ana.ruiz'
    assert transporte.llamadas[0]['cuerpo']['params']['roleid'] == '2'


def test_el_proveedor_sin_uid_falla_sin_llamar_a_la_api(zabbix_configurado,
                                                        directorio):
    plataforma, _, usuario, transporte = zabbix_configurado
    directorio.persona = None
    resultado = ProveedorConector().revocar(
        operacion(plataforma, usuario, 'revocar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'usuario_inexistente'
    assert transporte.llamadas == []


def test_el_proveedor_revoca_en_dos_pasos(zabbix_configurado):
    plataforma, _, usuario, transporte = zabbix_configurado
    transporte.respuestas = [ok([{'userid': '11'}]), ok(['11'])]
    resultado = ProveedorConector().revocar(
        operacion(plataforma, usuario, 'revocar'))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert transporte.llamadas[1]['cuerpo']['params'] == ['11']


def test_probar_por_plataforma_con_el_formato_nuevo(zabbix_configurado,
                                                    cliente_como):
    plataforma, _, _, transporte = zabbix_configurado
    transporte.respuestas = [ok([])]
    superadmin = cliente_como(fabricas.crear_usuario(ROLE_ADMIN,
                                                     email='sa@pruebas.local'))
    respuesta = superadmin.post(
        f'/api/v1/platforms/{plataforma.id}/connector/test', json={})
    assert respuesta.status_code == 200
    assert respuesta.get_json()['result'] == 'ok'
    assert transporte.llamadas[0]['cuerpo']['method'] == 'user.get'


def test_probar_por_conector_con_el_formato_nuevo(zabbix_configurado,
                                                  cliente_como):
    _, configuracion, _, transporte = zabbix_configurado
    configuracion.name = 'Zabbix'
    db.session.commit()
    transporte.respuestas = [ok([{'userid': '1'}])]
    superadmin = cliente_como(fabricas.crear_usuario(ROLE_ADMIN,
                                                     email='sa@pruebas.local'))
    respuesta = superadmin.post(
        f'/api/v1/connectors/{configuracion.id}/test', json={})
    assert respuesta.status_code == 200
    assert respuesta.get_json()['result'] == 'ok'


def test_probar_con_error_jsonrpc_informa_error(zabbix_configurado,
                                                cliente_como):
    plataforma, _, _, transporte = zabbix_configurado
    transporte.respuestas = [error_rpc()]
    superadmin = cliente_como(fabricas.crear_usuario(ROLE_ADMIN,
                                                     email='sa@pruebas.local'))
    respuesta = superadmin.post(
        f'/api/v1/platforms/{plataforma.id}/connector/test', json={})
    assert respuesta.get_json()['result'] == 'error'


def test_put_acepta_y_rechaza_el_formato_nuevo(zabbix_configurado,
                                               cliente_como):
    plataforma, configuracion, _, _ = zabbix_configurado
    superadmin = cliente_como(fabricas.crear_usuario(ROLE_ADMIN,
                                                     email='sa@pruebas.local'))
    cuerpo = {'type': 'api', 'host': 'noop.pruebas.local', 'port': 443,
              'params': ZABBIX, 'credential_ref': configuracion.credential_ref,
              'active': True}
    url = f'/api/v1/platforms/{plataforma.id}/connector'
    assert superadmin.put(url, json=cuerpo).status_code == 200
    malo = copy.deepcopy(ZABBIX)
    malo['revocar'][1]['ruta'] = '/{capturado.otro}'
    respuesta = superadmin.put(url, json={**cuerpo, 'params': malo})
    assert respuesta.status_code == 422
    assert 'params.revocar.2.ruta' in respuesta.get_json()['fields']


# --------------------------------------------------------------------------- #
# Validación del esquema
# --------------------------------------------------------------------------- #

def invalido(modificar, *claves):
    params = copy.deepcopy(ZABBIX)
    modificar(params)
    errores = validar_params(params)
    assert errores, 'el esquema debería rechazarlo'
    for clave in claves:
        assert clave in errores, (clave, errores)


def test_clave_desconocida_en_un_paso():
    invalido(lambda p: p['revocar'][0].update(script='x'), 'revocar.1.script')


def test_clave_desconocida_en_evaluar():
    invalido(lambda p: p['otorgar']['evaluar'].update(regex='x'),
             'otorgar.evaluar.regex')


def test_clave_desconocida_en_params():
    invalido(lambda p: p.update(pasos=[]), 'pasos')


@pytest.mark.parametrize('ruta', ['$.result', 'result[0]', 'a..b', '.a', 'a.',
                                  'a b', 'a.b.c.d.e.f.g', '', 'a' * 101, 5,
                                  'result.*', 'a.(b)', 'a/b'])
def test_rutas_json_invalidas(ruta):
    invalido(lambda p: p['revocar'][0]['capturar'].update(userid=ruta),
             'revocar.1.capturar')
    invalido(lambda p: p['otorgar']['evaluar'].update(error=ruta),
             'otorgar.evaluar.error')
    invalido(lambda p: p['consultar']['evaluar'].update(ausente_si_vacio=ruta),
             'consultar.evaluar.ausente_si_vacio')


def test_demasiados_pasos():
    def mas(p):
        p['revocar'] = (copy.deepcopy(p['revocar'])
                        + [copy.deepcopy(p['revocar'][1])] * 2)
        assert len(p['revocar']) == api_http.MAXIMO_PASOS + 1
    invalido(mas, 'revocar')


def test_el_maximo_de_pasos_es_valido():
    params = copy.deepcopy(ZABBIX)
    params['revocar'] = (copy.deepcopy(ZABBIX['revocar'])
                         + [copy.deepcopy(ZABBIX['revocar'][1])])
    assert len(params['revocar']) == api_http.MAXIMO_PASOS
    assert validar_params(params) == {}


def test_lista_de_pasos_vacia_o_con_elementos_que_no_son_objetos():
    invalido(lambda p: p.update(revocar=[]), 'revocar')
    invalido(lambda p: p.update(revocar=['x']), 'revocar.1')


def test_captura_de_un_paso_que_aun_no_corre():
    # el paso 1 no puede usar lo que captura él mismo ni uno posterior
    invalido(lambda p: p['revocar'][0].update(ruta='/{capturado.userid}'),
             'revocar.1.ruta')
    invalido(lambda p: p['otorgar']['cuerpo'].update(
        x='{capturado.userid}'), 'otorgar.cuerpo')


def test_captura_con_nombre_repetido_entre_pasos():
    def repetir(p):
        p['revocar'][1]['capturar'] = {'userid': 'result.0'}
    invalido(repetir, 'revocar.2.capturar')


@pytest.mark.parametrize('capturar', [{}, {'A': 'a'}, {'1a': 'a'},
                                      {'a': 'a', 'b': 'b', 'c': 'c', 'd': 'd'},
                                      [], 'a', {'a b': 'a'}])
def test_capturar_invalido(capturar):
    invalido(lambda p: p['revocar'][0].update(capturar=capturar),
             'revocar.1.capturar')


@pytest.mark.parametrize('valor', ['otro', '', None, 3])
def test_si_falta_captura_invalido(valor):
    invalido(lambda p: p['revocar'][0].update(si_falta_captura=valor),
             'revocar.1.si_falta_captura')


def test_si_falta_captura_exige_capturar():
    invalido(lambda p: p['revocar'][1].update(si_falta_captura='error'),
             'revocar.2.si_falta_captura')


def test_ausente_si_vacio_solo_en_consultar_y_en_el_ultimo_paso():
    invalido(lambda p: p['otorgar']['evaluar'].update(ausente_si_vacio='r'),
             'otorgar.evaluar.ausente_si_vacio')
    invalido(lambda p: p.update(consultar=[
        {**p['consultar'], 'evaluar': {'ausente_si_vacio': 'result'}},
        p['consultar']]), 'consultar.1.evaluar.ausente_si_vacio')


def test_error_sin_cambios_exige_error_y_no_aplica_a_consultar():
    invalido(lambda p: p['otorgar']['evaluar'].pop('error'),
             'otorgar.evaluar.error_sin_cambios')
    invalido(lambda p: p['consultar']['evaluar'].update(
        error_sin_cambios=['x']), 'consultar.evaluar.error_sin_cambios')


@pytest.mark.parametrize('textos', [[], 'x', [[1]], [True], [''], ['x' * 101],
                                    ['x'] * 11, [1.5]])
def test_error_sin_cambios_invalido(textos):
    invalido(lambda p: p['otorgar']['evaluar'].update(error_sin_cambios=textos),
             'otorgar.evaluar.error_sin_cambios')


def test_evaluar_que_no_es_objeto():
    invalido(lambda p: p['otorgar'].update(evaluar=['error']),
             'otorgar.evaluar')


@pytest.mark.parametrize('marca', ['{nivel.otro}', '{nivel.}', '{capturado}',
                                   '{usuario.x}', '{Usuario}', '{ nivel.rol}',
                                   '{{usuario}}', '{usuario'])
def test_marcas_no_permitidas(marca):
    invalido(lambda p: p['otorgar']['cuerpo']['params'].update(x=marca),
             'otorgar.cuerpo')


def test_nivel_con_campo_sin_por_nivel_es_invalido():
    def quitar(p):
        del p['por_nivel']
    invalido(quitar, 'otorgar.cuerpo')


@pytest.mark.parametrize('por_nivel', [
    {}, [], 'x', {'otro': {'rol': '1'}}, {'usuario': {}},
    {'usuario': {'rol': '{usuario}'}}, {'usuario': {'rol': 'a}'}},
    {'usuario': {'Rol': '1'}}, {'usuario': {'1rol': '1'}},
    {'usuario': {'rol': 1}}, {'usuario': {'rol': ''}},
    {'usuario': {'rol': 'a\nb'}}, {'usuario': {'rol': 'x' * 201}},
    {'usuario': {'rol': '1'}, 'admin': {'otro': '2'}},
    {'usuario': {f'c{i}': '1' for i in range(11)}},
    {'usuario': 'texto'}])
def test_por_nivel_invalido(por_nivel):
    invalido(lambda p: p.update(por_nivel=por_nivel), 'por_nivel')


@pytest.mark.parametrize('valor', ['..', '.', 'a/..', '../x', 'a\\..\\b'])
def test_por_nivel_no_recorre_la_ruta_remota(valor):
    invalido(lambda p: p['por_nivel']['usuario'].update(rol=valor),
             'por_nivel')


def test_por_nivel_con_un_solo_nivel_es_valido():
    params = copy.deepcopy(ZABBIX)
    del params['por_nivel']['admin']
    assert validar_params(params) == {}


def test_los_valores_de_por_nivel_no_son_plantillas():
    # `{nivel.rol}` dentro de un valor no se reinterpreta: se rechaza al guardar
    invalido(lambda p: p['por_nivel']['usuario'].update(rol='{nivel.grupo}'),
             'por_nivel')


def test_el_valor_por_nivel_con_comillas_se_escapa_en_el_cuerpo():
    params = zabbix(por_nivel={'usuario': {'rol': 'a"b', 'grupo': '7'}})
    transporte = Transporte(ok())
    conector(transporte, params).otorgar(solicitud())
    assert transporte.llamadas[0]['cuerpo']['params']['roleid'] == 'a"b'


def test_el_secreto_no_puede_ir_en_params():
    # la validación general de `params` rechaza claves que parezcan secretos
    from app.modules.connectors.validacion import validar_configuracion
    params = copy.deepcopy(ZABBIX)
    params['otorgar']['cuerpo']['params']['password'] = 'x'
    _, errores = validar_configuracion(
        {'type': 'api', 'host': 'noop.pruebas.local', 'port': 443,
         'params': params, 'credential_ref': 'pokemon/zabbix-api'},
        entorno={'APP_ENV': 'development',
                 'CONNECTOR_ALLOWED_HOSTS': 'noop.pruebas.local'})
    assert any(k.startswith('params.') for k in errores)


def test_el_ejemplo_de_zabbix_pasa_la_validacion_completa(app):
    # `app` registra los tipos de conector; sin ella dependía del orden (FNC-240).
    from app.modules.connectors.validacion import validar_configuracion
    _, errores = validar_configuracion(
        {'type': 'api', 'host': 'noop.pruebas.local', 'port': 443,
         'params': ZABBIX, 'credential_ref': 'pokemon/zabbix-api'},
        entorno={'APP_ENV': 'development',
                 'CONNECTOR_ALLOWED_HOSTS': 'noop.pruebas.local'})
    assert errores == {}


def test_params_revalidados_en_cada_operacion():
    params = copy.deepcopy(ZABBIX)
    params['revocar'][1]['ruta'] = '/{capturado.nada}'
    transporte = Transporte(ok())
    resultado = conector(transporte, params).revocar(solicitud())
    assert resultado.motivo == 'configuracion_invalida'
    assert transporte.llamadas == []


# --------------------------------------------------------------------------- #
# Compatibilidad: los conectores `api` existentes no cambian
# --------------------------------------------------------------------------- #

PARAMS_ANTERIORES = {
    'base_path': '/api/v1', 'auth': {'esquema': 'bearer'},
    'otorgar': {'metodo': 'POST', 'ruta': '/usuarios',
                'cuerpo': {'email': '{correo}', 'rol': '{nivel}'}},
    'revocar': {'metodo': 'DELETE', 'ruta': '/usuarios/{correo}'},
    'consultar': {'metodo': 'GET', 'ruta': '/usuarios',
                  'consulta': {'email': '{correo}'}}}


def test_params_anteriores_siguen_siendo_validos():
    assert validar_params(PARAMS_ANTERIORES) == {}


def test_params_anteriores_no_leen_el_cuerpo_ni_consultan_ldap():
    transporte = Transporte(201, 404, 200, (404, b'no es json'))
    api = conector(transporte, PARAMS_ANTERIORES)
    sin_ldap = solicitud(usuario_ldap=None)
    assert api.otorgar(sin_ldap).resultado == RESULTADO_EXITOSO
    assert api.revocar(sin_ldap).resultado == RESULTADO_SIN_CAMBIOS
    consulta = api.consultar(sin_ldap)
    assert (consulta.resultado, consulta.presente) == (RESULTADO_EXITOSO, True)
    assert api.consultar(sin_ldap).presente is False
    assert all(llamada['limite'] is None for llamada in transporte.llamadas)


def test_un_cuerpo_no_json_con_2xx_no_afecta_a_un_conector_sin_evaluar():
    transporte = Transporte((200, b'<html>no json</html>'))
    api = conector(transporte, PARAMS_ANTERIORES)
    assert api.otorgar(solicitud(usuario_ldap=None)).resultado == (
        RESULTADO_EXITOSO)
