"""`conectores/zabbix.py` y el contexto de los scripts (FNC-224).

Transporte y DNS simulados: nunca se sale a la red.
"""
import pytest

from app.modules.connectors.base import Destino, SolicitudConector
from app.modules.connectors.credenciales import Credencial
from app.modules.connectors.scripts_cargador import cargar_script
from app.modules.connectors.scripts_conector import ConectorScript
from app.modules.connectors.scripts_contexto import (ClienteHttp, Contexto,
                                                     FalloDeConector)
from app.modules.connectors.base import UsuarioNoResuelto
from app.modules.provisioning.providers import permanente
from app.modules.provisioning.tipos import (RESULTADO_ERROR_PERMANENTE,
                                            RESULTADO_ERROR_TRANSITORIO,
                                            RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)
from tests.connectors.scripts_apoyo import (HOST, PARAMS_ZABBIX, SECRETO, Transporte,
                                            dns_publico, error_rpc,
                                            resultado_rpc)

CORREO = 'ana.ruiz@pruebas.local'


@pytest.fixture(scope='module')
def zabbix():
    return cargar_script('zabbix')


def solicitud(nivel='usuario', uid='ana.ruiz', cuenta=CORREO):
    return SolicitudConector(id_operacion='1', clave_idempotencia='c-1',
                             operacion='otorgar', nivel=nivel,
                             plataforma_id=7, cuenta=cuenta,
                             usuario_ldap=lambda: uid)


def conector(zabbix, transporte, params=None):
    destino = Destino(host=HOST, puerto=443, tiempo_espera=5,
                      params=dict(PARAMS_ZABBIX) if params is None
                      else params)
    return ConectorScript(destino, Credencial(secreto=SECRETO), zabbix,
                          'zabbix', transporte=transporte,
                          getaddrinfo=dns_publico)


def cuerpo(llamada):
    return llamada['cuerpo']


def test_otorgar_crea_el_usuario_sin_permisos_y_pide_aprovisionarlo(zabbix):
    """FNC-227: los permisos los da el mapeo LDAP de Zabbix (user.provision)."""
    transporte = Transporte(resultado_rpc({'userids': ['5']}),
                            resultado_rpc({'userids': ['5']}))
    resultado = conector(zabbix, transporte).otorgar(solicitud('admin'))
    assert resultado.resultado == RESULTADO_EXITOSO
    crear, aprovisionar = transporte.llamadas
    assert crear['metodo'] == 'POST' and crear['ruta'] == '/api_jsonrpc.php'
    assert crear['host'] == HOST
    assert crear['cabeceras']['Authorization'] == f'Bearer {SECRETO}'
    assert cuerpo(crear) == {'jsonrpc': '2.0', 'method': 'user.create', 'id': 1,
                             'params': {'username': 'ana.ruiz',
                                        'userdirectoryid': '1'}}
    for campo in ('passwd', 'roleid', 'usrgrps'):
        assert campo not in cuerpo(crear)['params']
    assert cuerpo(aprovisionar)['method'] == 'user.provision'
    assert cuerpo(aprovisionar)['params'] == ['5']


def test_grupo_base_opcional_se_envia_al_crear(zabbix):
    transporte = Transporte(resultado_rpc({'userids': ['5']}),
                            resultado_rpc({'userids': ['5']}))
    conector(zabbix, transporte, params={'directorio': '1', 'grupo_base': '7'}).otorgar(solicitud())
    assert cuerpo(transporte.llamadas[0])['params'] == {
        'username': 'ana.ruiz', 'userdirectoryid': '1', 'usrgrps': [{'usrgrpid': '7'}]}


def test_si_el_aprovisionamiento_falla_es_error(zabbix):
    transporte = Transporte(resultado_rpc({'userids': ['5']}), error_rpc(-32500))
    resultado = conector(zabbix, transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE


@pytest.mark.parametrize('creado', [resultado_rpc({}), resultado_rpc({'userids': []}),
                                    resultado_rpc({'userids': ['x']})])
def test_una_creacion_sin_id_valido_es_respuesta_no_valida(zabbix, creado):
    resultado = conector(zabbix, Transporte(creado)).otorgar(solicitud())
    assert resultado.motivo == 'respuesta_no_valida'


YA_EXISTE = error_rpc(datos='User with username "ana.ruiz" already exists.')


def existente(directorio='1'):
    return resultado_rpc([{'userid': '5', 'userdirectoryid': directorio}])


def test_ya_existe_ligado_al_directorio_se_reaprovisiona_sin_cambios(zabbix):
    transporte = Transporte(YA_EXISTE, existente(),
                            resultado_rpc({'userids': ['5']}))
    resultado = conector(zabbix, transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS
    assert [cuerpo(l)['method'] for l in transporte.llamadas] == [
        'user.create', 'user.get', 'user.provision']


@pytest.mark.parametrize('encontrado', [existente('0'), existente(None),
                                        existente('2'), resultado_rpc([])])
def test_no_adopta_una_cuenta_local_ni_de_otro_directorio(zabbix, encontrado):
    transporte = Transporte(YA_EXISTE, encontrado)
    resultado = conector(zabbix, transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert 'user.provision' not in [cuerpo(l)['method'] for l in transporte.llamadas]


def test_error_jsonrpc_con_http_200_es_error_sin_guardar_su_texto(zabbix):
    transporte = Transporte(error_rpc(-32500, 'Tabla-Secreta-Interna'))
    resultado = conector(zabbix, transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'http_rechazado'
    assert resultado.detalle == 'error de la API (código -32500)'
    assert 'Tabla-Secreta-Interna' not in repr(resultado)


def test_consultar_presente(zabbix):
    transporte = Transporte(resultado_rpc([{'userid': '11'}]))
    resultado = conector(zabbix, transporte).consultar(solicitud())
    assert resultado.resultado == RESULTADO_EXITOSO
    assert resultado.presente is True
    assert transporte.llamadas[0]['cuerpo']['method'] == 'user.get'
    assert transporte.llamadas[0]['cuerpo']['params'] == {
        'filter': {'username': 'ana.ruiz'}, 'output': ['userid']}


def test_consultar_ausente(zabbix):
    resultado = conector(zabbix, Transporte(resultado_rpc([]))).consultar(
        solicitud())
    assert resultado.resultado == RESULTADO_EXITOSO
    assert resultado.presente is False


def test_revocar_en_dos_pasos(zabbix):
    transporte = Transporte(resultado_rpc([{'userid': '11'}]),
                            resultado_rpc(['11']))
    resultado = conector(zabbix, transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_EXITOSO
    metodos = [(c['cuerpo']['method'], c['cuerpo']['params'])
               for c in transporte.llamadas]
    assert metodos[1] == ('user.delete', ['11'])


def test_revocar_inexistente_es_sin_cambios(zabbix):
    transporte = Transporte(resultado_rpc([]))
    resultado = conector(zabbix, transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_SIN_CAMBIOS
    assert len(transporte.llamadas) == 1


def test_revocar_con_error_jsonrpc_en_el_borrado(zabbix):
    transporte = Transporte(resultado_rpc([{'userid': '11'}]), error_rpc())
    resultado = conector(zabbix, transporte).revocar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE


@pytest.mark.parametrize('respuesta', [
    (200, ['no', 'es', 'objeto']), (200, {'jsonrpc': '2.0', 'id': 1}),
    (200, b'no es json'), resultado_rpc({'raro': 1}),
    resultado_rpc([{'userid': '../x'}])])
def test_respuestas_fuera_de_formato_son_permanentes(zabbix, respuesta):
    resultado = conector(zabbix, Transporte(respuesta)).consultar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'respuesta_no_valida'


def test_http_503_es_transitorio_y_http_401_permanente(zabbix):
    assert conector(zabbix, Transporte(503)).consultar(
        solicitud()).resultado == RESULTADO_ERROR_TRANSITORIO
    assert conector(zabbix, Transporte(401)).consultar(
        solicitud()).resultado == RESULTADO_ERROR_PERMANENTE


def test_no_se_sigue_una_redireccion(zabbix):
    resultado = conector(zabbix, Transporte(302)).consultar(solicitud())
    assert resultado.motivo == 'redireccion_no_permitida'


def test_sin_uid_de_ldap_no_se_llama_a_zabbix(zabbix):
    def sin_uid():
        raise UsuarioNoResuelto(permanente('usuario_inexistente'))
    transporte = Transporte()
    peticion = SolicitudConector(
        id_operacion='1', clave_idempotencia='c', operacion='otorgar',
        nivel='usuario', plataforma_id=7, cuenta=CORREO, usuario_ldap=sin_uid)
    resultado = conector(zabbix, transporte).otorgar(peticion)
    assert resultado.motivo == 'usuario_inexistente'
    assert transporte.llamadas == []


def test_un_uid_con_ruta_remota_se_rechaza(zabbix):
    transporte = Transporte()
    resultado = conector(zabbix, transporte).otorgar(solicitud(uid='../root'))
    assert resultado.motivo == 'valor_no_valido'
    assert transporte.llamadas == []


def test_una_cuenta_sin_arroba_se_rechaza(zabbix):
    resultado = conector(zabbix, Transporte()).otorgar(
        solicitud(cuenta='sin-arroba'))
    assert resultado.motivo == 'valor_no_valido'


def test_params_invalidos_se_revalidan_en_cada_operacion(zabbix):
    transporte = Transporte()
    resultado = conector(zabbix, transporte, params={'otro': 1}).otorgar(
        solicitud())
    assert resultado.motivo == 'configuracion_invalida'
    assert transporte.llamadas == []


def test_already_exists_fuera_de_user_create_es_error(zabbix):
    """SEG-FNC227-02: «already exists» solo cuenta en `user.create`."""
    transporte = Transporte(YA_EXISTE, YA_EXISTE)
    resultado = conector(zabbix, transporte).otorgar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert 'user.provision' not in [cuerpo(l)['method'] for l in transporte.llamadas]


@pytest.mark.parametrize('params,valido', [
    ({}, False),
    ({'grupo_base': '7'}, False),
    ({'directorio': '1'}, True),
    ({'directorio': '1', 'grupo_base': '7'}, True),
    ({'directorio': 1}, False),
    ({'directorio': 'ID'}, False),
    ({'grupo_base': '7x'}, False),
    ({'por_nivel': {}}, False),
    ({'otro': 1}, False)])
def test_validar_params_de_zabbix(zabbix, params, valido):
    assert (zabbix.validar_params(params) == {}) is valido


# --- contexto y cliente ------------------------------------------------------

def contexto(transporte, uid='ana.ruiz', credencial=None, destino=None):
    destino = destino or Destino(host=HOST, puerto=443, tiempo_espera=5)
    credencial = credencial or Credencial(secreto=SECRETO)
    http = ClienteHttp(destino, credencial, transporte=transporte,
                       getaddrinfo=dns_publico)
    return Contexto(solicitud(uid=uid), 'zabbix', {}, credencial, http)


def test_el_contexto_y_la_credencial_no_muestran_el_secreto():
    ctx = contexto(Transporte())
    for texto in (repr(ctx), str(ctx), repr(ctx.credencial), str(ctx.credencial),
                  repr(ctx.http)):
        assert SECRETO not in texto
    assert ctx.credencial.secreto == SECRETO


def test_el_contexto_no_permite_atributos_nuevos_ni_cambiar_la_credencial():
    ctx = contexto(Transporte())
    with pytest.raises(AttributeError):
        ctx.otro = 1
    with pytest.raises(AttributeError):
        ctx.credencial = None


def test_el_cliente_siempre_va_al_host_del_destino():
    transporte = Transporte((200, {}))
    contexto(transporte).http.solicitar('GET', '/x')
    assert transporte.llamadas[0]['host'] == HOST


@pytest.mark.parametrize('ruta', ['x', '/../etc', '/a b', '/a?b=1', '//x',
                                  '/a%2e%2e', '/a#b', 'http://otro.local/x',
                                  '/' + 'a' * 300])
def test_rutas_no_seguras_se_rechazan_sin_enviar(ruta):
    transporte = Transporte()
    with pytest.raises(FalloDeConector) as exc:
        contexto(transporte).http.solicitar('GET', ruta)
    assert exc.value.resultado.motivo == 'valor_no_valido'
    assert transporte.llamadas == []


def test_la_consulta_se_codifica_y_el_cuerpo_va_en_ascii():
    transporte = Transporte((200, {}), (200, {}))
    ctx = contexto(transporte)
    ctx.http.solicitar('GET', '/u', consulta={'q': 'a b&c=d/é'})
    ctx.http.solicitar('POST', '/u', cuerpo={'n': 'ñ"\n'})
    assert transporte.llamadas[0]['ruta'] == '/u?q=a%20b%26c%3Dd%2F%C3%A9'
    assert transporte.llamadas[1]['cuerpo'] == {'n': 'ñ"\n'}


def test_metodo_invalido_y_cuerpo_en_get():
    ctx = contexto(Transporte())
    for args, kw in ((('TRACE', '/x'), {}), (('GET', '/x'), {'cuerpo': {}})):
        with pytest.raises(FalloDeConector):
            ctx.http.solicitar(*args, **kw)


def test_hay_un_tope_de_llamadas_por_operacion():
    transporte = Transporte(*[(200, {})] * 11)
    ctx = contexto(transporte)
    for _ in range(10):
        ctx.http.solicitar('GET', '/x')
    with pytest.raises(FalloDeConector) as exc:
        ctx.http.solicitar('GET', '/x')
    assert exc.value.resultado.motivo == 'configuracion_invalida'


def test_un_destino_que_resuelve_a_ip_privada_se_rechaza():
    transporte = Transporte()
    privada = '.'.join(('10', '0', '0', '5'))
    http = ClienteHttp(Destino(host=HOST, puerto=443, tiempo_espera=5),
                       Credencial(secreto=SECRETO), transporte=transporte,
                       getaddrinfo=lambda h, p, **_: [
                           (2, 1, 6, '', (privada, p))])
    with pytest.raises(FalloDeConector) as exc:
        http.solicitar('GET', '/x')
    assert exc.value.resultado.motivo == 'destino_no_permitido'
    assert transporte.llamadas == []


def test_el_limite_de_respuesta_se_pide_al_transporte():
    transporte = Transporte((200, {}))
    contexto(transporte).http.solicitar('GET', '/x')
    assert transporte.llamadas[0]['limite'] == 65536


def test_auth_none_no_envia_credencial():
    transporte = Transporte((200, {}))
    contexto(transporte).http.solicitar('GET', '/x', auth=None)
    assert 'Authorization' not in transporte.llamadas[0]['cabeceras']


def test_un_script_que_devuelve_algo_fuera_del_contrato_es_error(zabbix):
    class Roto:
        def otorgar(ctx):
            return 'ok'
        revocar = consultar = otorgar
    destino = Destino(host=HOST, puerto=443, tiempo_espera=5)
    resultado = ConectorScript(destino, Credencial(secreto=SECRETO), Roto,
                               'roto').otorgar(solicitud())
    assert resultado.motivo == 'inesperado'


def test_consultar_sin_presente_booleano_es_error():
    from app.modules.provisioning.providers import ResultadoProveedor

    class Modulo:
        @staticmethod
        def consultar(ctx):
            return ResultadoProveedor(RESULTADO_EXITOSO)
        otorgar = revocar = consultar
    destino = Destino(host=HOST, puerto=443, tiempo_espera=5)
    resultado = ConectorScript(destino, Credencial(secreto=SECRETO), Modulo,
                               'x').consultar(solicitud())
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE


def test_el_uid_de_ldap_se_busca_una_sola_vez_por_operacion():
    llamadas = []

    def uid():
        llamadas.append(1)
        return 'ana.ruiz'
    http = ClienteHttp(Destino(host=HOST, puerto=443, tiempo_espera=5),
                       Credencial(secreto=SECRETO))
    from dataclasses import replace
    ctx = Contexto(replace(solicitud(), usuario_ldap=uid), 'zabbix', {},
                   Credencial(secreto=SECRETO), http)
    assert ctx.usuario == ctx.usuario == 'ana.ruiz'
    assert len(llamadas) == 1
