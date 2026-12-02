"""Ejecución y CLI de los conectores en código (FNC-224).

El conector del YAML manda sobre el de la base de datos si la plataforma está
en el YAML; si no, se usa el de la base de datos. Sin red: transporte y DNS
simulados.
"""
import socket

import pytest

from app import db
from app.modules.connectors import api_http, noop, provider
from app.modules.connectors.consultas import conector_disponible
from app.modules.connectors.provider import ProveedorConector
from app.modules.connectors.scripts_catalogo import (entrada_en_codigo,
                                                     limpiar_catalogo,
                                                     obtener_catalogo)
from app.modules.platforms.tipos import NIVEL_USUARIO, TIPO_CONECTOR
from app.modules.provisioning.providers import Operacion
from app.modules.provisioning.tipos import (RESULTADO_ERROR_PERMANENTE,
                                            RESULTADO_EXITOSO)
from tests import fabricas
from tests.connectors import scripts_apoyo as apoyo
from tests.connectors.conftest import (HOST_PERMITIDO, REFERENCIA,
                                       crear_conector, entorno_conector)  # noqa: F401
from tests.connectors.test_api_http import PUBLICA
from tests.connectors.scripts_apoyo import (Transporte, error_rpc, preparar,
                                            resultado_rpc, yaml_zabbix)


@pytest.fixture
def escena(app, entorno_conector, monkeypatch, tmp_path):
    """Plataforma «Zabbix» con conector en la base de datos (`noop`), el
    transporte simulado y la carpeta de scripts de la prueba."""
    area = fabricas.crear_area()
    plataforma = fabricas.crear_plataforma(area, nombre='Zabbix',
                                           integration_type=TIPO_CONECTOR,
                                           status='Activo')
    configuracion = crear_conector(plataforma)
    usuario = fabricas.crear_usuario(email='ana.ruiz@pruebas.local',
                                     areas=[area])
    transporte = Transporte()
    monkeypatch.setattr(api_http, 'TransporteHttps', lambda: transporte)
    monkeypatch.setattr(api_http.socket, 'getaddrinfo', lambda h, p, **_: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', (PUBLICA, p))])
    monkeypatch.setattr(provider, 'resolver_uid', lambda correo: 'ana.ruiz')
    monkeypatch.setenv('CONNECTOR_ALLOWED_HOSTS', HOST_PERMITIDO)

    class Escena:
        pass
    e = Escena()
    e.plataforma, e.configuracion, e.usuario = plataforma, configuracion, usuario
    e.transporte = transporte

    def declarar(yaml_texto, scripts=None):
        ruta, carpeta = preparar(tmp_path, yaml_texto, scripts)
        monkeypatch.setenv('CONNECTOR_SCRIPTS_FILE', str(ruta))
        monkeypatch.setattr('app.modules.connectors.scripts_cargador.'
                            'CARPETA_SCRIPTS', carpeta)
        limpiar_catalogo()
    e.declarar = declarar
    return e


def yaml_de_la_escena(**campos):
    campos.setdefault('destino', HOST_PERMITIDO)
    campos.setdefault('credencial', REFERENCIA)
    return yaml_zabbix(**campos)


def operacion(escena, nombre):
    return Operacion(id_operacion='1', clave_idempotencia='c-1',
                     operacion=nombre, nivel=NIVEL_USUARIO,
                     plataforma_id=escena.plataforma.id,
                     usuario_id=escena.usuario.id)


def test_el_yaml_manda_sobre_la_base_de_datos(escena):
    escena.declarar(yaml_de_la_escena())
    escena.transporte.respuestas = [resultado_rpc({'userids': ['5']}),
                                    resultado_rpc({'userids': ['5']})]
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert escena.transporte.llamadas[0]['cuerpo']['method'] == 'user.create'
    assert not noop._CUENTAS  # el conector de la base de datos no se usó


def test_la_credencial_del_yaml_se_resuelve_por_su_referencia(escena):
    escena.declarar(yaml_de_la_escena())
    escena.transporte.respuestas = [resultado_rpc([])]
    ProveedorConector().consultar(operacion(escena, 'consultar'))
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        'Bearer Cr3dencial-Ficticia-De-Prueba')


def test_sin_entrada_en_el_yaml_se_usa_la_base_de_datos(escena):
    escena.declarar(yaml_de_la_escena(clave='otra-plataforma'))
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert escena.transporte.llamadas == []
    assert noop._CUENTAS  # lo ejecutó el conector de la base de datos


def test_sin_yaml_y_sin_base_de_datos_no_hay_conector(escena):
    escena.declarar('')
    db.session.delete(escena.configuracion)
    db.session.commit()
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.motivo == 'conector_no_disponible'
    assert conector_disponible(escena.plataforma) is False


def test_una_entrada_inactiva_no_cae_a_la_base_de_datos(escena):
    escena.declarar(yaml_de_la_escena(activo='false'))
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.motivo == 'conector_no_disponible'
    assert conector_disponible(escena.plataforma) is False
    assert escena.transporte.llamadas == []


def test_una_entrada_mal_configurada_falla_con_un_motivo_claro(escena):
    escena.declarar(yaml_de_la_escena(script='fantasma'))
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'conector_mal_configurado'
    assert conector_disponible(escena.plataforma) is True
    assert escena.transporte.llamadas == []


def test_un_yaml_roto_no_tumba_el_portal_y_deja_la_base_de_datos(escena, caplog):
    escena.declarar('zabbix: [sin cerrar')
    with caplog.at_level('ERROR'):
        resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert 'no es un YAML válido' in caplog.text


def test_host_fuera_de_la_lista_blanca_se_revalida_al_ejecutar(escena,
                                                              monkeypatch):
    escena.declarar(yaml_de_la_escena())
    obtener_catalogo()
    monkeypatch.setenv('CONNECTOR_ALLOWED_HOSTS', 'otro.pruebas.local')
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert escena.transporte.llamadas == []


def test_la_credencial_inexistente_falla_sin_llamar(escena, monkeypatch):
    escena.declarar(yaml_de_la_escena(credencial='pokemon/no-existe'))
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.motivo == 'credencial_no_encontrada'
    assert escena.transporte.llamadas == []


def test_el_error_del_script_no_filtra_el_secreto_en_el_detalle(escena):
    escena.declarar(yaml_de_la_escena())
    escena.transporte.respuestas = [error_rpc(
        -1, 'Cr3dencial-Ficticia-De-Prueba')]
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert 'Cr3dencial' not in repr(resultado)


def test_un_cambio_en_el_yaml_se_toma_sin_reiniciar(escena, tmp_path):
    escena.declarar(yaml_de_la_escena(activo='false'))
    assert entrada_en_codigo(escena.plataforma).activo is False
    ruta = tmp_path / 'conectores' / 'conectores.yaml'
    ruta.write_text(yaml_de_la_escena(activo='true') + '\n# cambio\n',
                    encoding='utf-8')
    assert entrada_en_codigo(escena.plataforma).activo is True


def test_un_script_que_lanza_una_excepcion_es_transitorio_sin_su_texto(
        escena):
    malo = apoyo.SCRIPT_MINIMO.replace(
        'def otorgar(ctx):\n    return ResultadoProveedor(RESULTADO_EXITOSO)',
        'def otorgar(ctx):\n    raise ValueError("texto-del-script")')
    escena.declarar(yaml_de_la_escena(script='malo'), scripts={'malo': malo})
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == 'error_transitorio'
    assert 'texto-del-script' not in repr(resultado)


# --- CLI ----------------------------------------------------------------------

def cli(app, *args):
    return app.test_cli_runner().invoke(args=['conectores', *args])


def test_cli_validar_sin_problemas(app, escena):
    escena.declarar(yaml_de_la_escena())
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 0, resultado.output
    assert 'zabbix: ok (activo)' in resultado.output


def test_cli_validar_lista_los_problemas(app, escena):
    escena.declarar(yaml_de_la_escena(script='fantasma')
                    + yaml_de_la_escena(clave='b', destino='x.pruebas.local'))
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 1
    assert 'zabbix: CON PROBLEMAS' in resultado.output
    assert '[zabbix] El script no existe' in resultado.output
    assert 'no está en CONNECTOR_ALLOWED_HOSTS' in resultado.output


def test_cli_validar_entrada_activa_sin_plataforma_es_problema(app, escena):
    """FNC-226: una clave mal escrita (sin plataforma) no pasa en silencio."""
    escena.declarar(yaml_de_la_escena() + yaml_de_la_escena(clave='zabix'))
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 1
    assert '[zabix] No hay ninguna plataforma con esta clave' in resultado.output
    assert '[zabbix]' not in resultado.output


def test_cli_validar_entrada_inactiva_sin_plataforma_solo_avisa(app, escena):
    escena.declarar(yaml_de_la_escena() + yaml_de_la_escena(clave='zabix', activo='false'))
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 0, resultado.output
    assert '[zabix] Aviso: no hay ninguna plataforma con esta clave' in resultado.output


def test_cli_validar_no_imprime_una_clave_que_parece_secreto(app, escena, caplog):
    """FNC-229 (B1): un secreto pegado como clave de entrada no sale en la
    salida de `validar` ni en el log."""
    centinela = 'Tok3n-Centinela-XYZ'
    escena.declarar(yaml_de_la_escena() + f'\n"{centinela}": {{}}\n')
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 1
    assert centinela not in resultado.output
    assert '<clave no válida>' in resultado.output
    assert centinela not in caplog.text


def test_cli_validar_con_el_yaml_roto(app, escena):
    escena.declarar('zabbix: [sin cerrar')
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 1
    assert 'no es un YAML válido' in resultado.output


def test_cli_probar_presente_y_ausente_sin_modificar(app, escena):
    escena.declarar(yaml_de_la_escena())
    escena.transporte.respuestas = [resultado_rpc([{'userid': '3'}]),
                                    resultado_rpc([])]
    presente = cli(app, 'probar', 'zabbix', '--correo', 'ANA.ruiz@pruebas.local')
    ausente = cli(app, 'probar', 'zabbix', '--correo', 'ana.ruiz@pruebas.local')
    assert presente.exit_code == 0 and 'presente' in presente.output
    assert ausente.exit_code == 0 and 'ausente' in ausente.output
    assert {c['cuerpo']['method'] for c in escena.transporte.llamadas} == {
        'user.get'}


def test_cli_probar_con_error_sale_con_codigo_1_sin_secretos(app, escena):
    escena.declarar(yaml_de_la_escena())
    escena.transporte.respuestas = [error_rpc(-32500, 'dato-interno')]
    resultado = cli(app, 'probar', 'zabbix', '--correo',
                    'ana.ruiz@pruebas.local')
    assert resultado.exit_code == 1
    assert 'rechazó la operación' in resultado.output
    assert 'dato-interno' not in resultado.output
    assert 'Cr3dencial' not in resultado.output


@pytest.mark.parametrize('clave,correo,texto', [
    ('no-existe', 'ana.ruiz@pruebas.local', 'No hay un conector'),
    ('zabbix', 'nadie@pruebas.local', 'La cuenta no existe'),
])
def test_cli_probar_rechaza_datos_inexistentes(app, escena, clave, correo,
                                               texto):
    escena.declarar(yaml_de_la_escena())
    resultado = cli(app, 'probar', clave, '--correo', correo)
    assert resultado.exit_code == 1 and texto in resultado.output
    assert escena.transporte.llamadas == []


def test_cli_probar_con_conector_inactivo_o_roto(app, escena):
    escena.declarar(yaml_de_la_escena(activo='false'))
    assert 'inactivo' in cli(app, 'probar', 'zabbix', '--correo',
                             'ana.ruiz@pruebas.local').output
    escena.declarar(yaml_de_la_escena(script='fantasma'))
    assert 'flask conectores validar' in cli(
        app, 'probar', 'zabbix', '--correo', 'ana.ruiz@pruebas.local').output


def test_cli_probar_sin_plataforma_con_esa_clave(app, escena):
    escena.declarar(yaml_de_la_escena(clave='sin-plataforma'))
    resultado = cli(app, 'probar', 'sin-plataforma', '--correo',
                    'ana.ruiz@pruebas.local')
    assert resultado.exit_code == 1
    assert 'No existe una plataforma con esa clave' in resultado.output


# --- plataformas con la misma clave (auditor-seguridad H1) -------------------

def test_dos_plataformas_con_la_misma_clave_no_usan_el_conector(escena):
    escena.declarar(yaml_de_la_escena())
    fabricas.crear_plataforma(escena.plataforma.area, nombre='ZABBIX',
                              integration_type=TIPO_CONECTOR, status='Activo')
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.motivo == 'conector_mal_configurado'
    assert escena.transporte.llamadas == []


def test_cli_validar_avisa_de_una_clave_ambigua(app, escena):
    escena.declarar(yaml_de_la_escena())
    fabricas.crear_plataforma(escena.plataforma.area, nombre='Zábbix',
                              integration_type=TIPO_CONECTOR, status='Activo')
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 1
    assert 'más de una plataforma' in resultado.output


def test_un_admin_de_area_no_toma_un_nombre_del_yaml(escena, cliente_como):
    from app.authz import ROLE_AREA_ADMIN
    escena.declarar(yaml_de_la_escena())
    area = fabricas.crear_area()
    propia = fabricas.crear_plataforma(area, nombre='Ventas',
                                       integration_type=TIPO_CONECTOR,
                                       status='Activo')
    admin = fabricas.crear_usuario(ROLE_AREA_ADMIN, email='adm@pruebas.local',
                                   areas_administradas=[area])
    cliente = cliente_como(admin)
    for nombre in ('ZABBIX', ' zábbix '):
        respuesta = cliente.put(f'/api/v1/platforms/{propia.id}',
                                json={'name': nombre})
        assert respuesta.status_code == 422, respuesta.get_json()
        assert 'name' in respuesta.get_json()['fields']
    # Otro nombre sí se permite.
    assert cliente.put(f'/api/v1/platforms/{propia.id}',
                       json={'name': 'Ventas 2'}).status_code == 200


def test_un_admin_de_area_no_crea_una_plataforma_con_un_nombre_del_yaml(
        escena, cliente_como):
    from app.authz import ROLE_AREA_ADMIN
    escena.declarar(yaml_de_la_escena())
    area = fabricas.crear_area()
    admin = fabricas.crear_usuario(ROLE_AREA_ADMIN, email='adm@pruebas.local',
                                   areas_administradas=[area])
    respuesta = cliente_como(admin).post('/api/v1/platforms', json={
        'name': 'zabbix', 'description': 'x', 'area_id': area.id,
        'integration_type': TIPO_CONECTOR})
    assert respuesta.status_code == 422, respuesta.get_json()
