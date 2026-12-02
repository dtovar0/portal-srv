"""Credenciales escritas en `conectores/conectores.yaml` (FNC-229).

La forma texto (referencia del gestor) sigue igual; la forma objeto lleva
`token` y/o `usuario` y `password`. Los valores nunca aparecen en salidas,
mensajes, `repr` ni log. Sin red: transporte y DNS simulados.
"""
import base64
import logging

import pytest

from app.modules.connectors import noop, scripts_config
from app.modules.connectors.credenciales import Credencial
from app.modules.connectors.provider import ProveedorConector
from app.modules.connectors.scripts_cargador import cargar_catalogo
from app.modules.connectors.scripts_catalogo import obtener_catalogo
from app.modules.connectors.scripts_config import leer_definiciones
from app.modules.connectors.scripts_credencial import (CredencialEnValor,
                                                       es_plantilla)
from app.modules.provisioning.tipos import (RESULTADO_ERROR_PERMANENTE,
                                            RESULTADO_EXITOSO)
from tests.connectors.conftest import (HOST_PERMITIDO, REFERENCIA,  # noqa: F401
                                       entorno_conector)
from tests.connectors.scripts_apoyo import (RAIZ, entorno, error_rpc,
                                            preparar, resultado_rpc,
                                            yaml_zabbix)
from tests.connectors.test_scripts_ejecucion import (cli, escena,  # noqa: F401
                                                     operacion)

TOKEN = 'Centinela-Token-Z9q81'
USUARIO = 'centinela-usuario-k4'
PASSWORD = 'Centinela-Password-m7x52'
SENTINELAS = (TOKEN, USUARIO, PASSWORD)

SCRIPT_BASIC = '''
from app.modules.provisioning.providers import ResultadoProveedor
from app.modules.provisioning.tipos import RESULTADO_EXITOSO


def otorgar(ctx):
    ctx.http.solicitar('GET', '/ping', auth='basic')
    return ResultadoProveedor(RESULTADO_EXITOSO)


def revocar(ctx):
    return ResultadoProveedor(RESULTADO_EXITOSO)


def consultar(ctx):
    return ResultadoProveedor(RESULTADO_EXITOSO, presente=True)
'''


def yaml_con(credencial, **campos):
    campos.setdefault('destino', HOST_PERMITIDO)
    return yaml_zabbix(credencial=credencial, **campos)


def catalogo(tmp_path, texto, modo=0o600, **env):
    ruta, carpeta = preparar(tmp_path, texto)
    ruta.chmod(modo)
    env.setdefault('CONNECTOR_ALLOWED_HOSTS', HOST_PERMITIDO)
    return cargar_catalogo(ruta, entorno(**env), carpeta)


def problemas(cat, clave='zabbix'):
    return ' | '.join(cat.entradas[clave].problemas)


def sin_sentinelas(texto):
    return not any(s in texto for s in SENTINELAS)


# --- esquema -------------------------------------------------------------------

@pytest.mark.parametrize('credencial,secreto,usuario', [
    (f'{{token: "{TOKEN}"}}', TOKEN, None),
    (f'{{usuario: "{USUARIO}", password: "{PASSWORD}"}}', PASSWORD, USUARIO),
    (f'{{usuario: "{USUARIO}", token: "{TOKEN}"}}', TOKEN, USUARIO),
])
def test_combinaciones_validas_llegan_como_credencial(tmp_path, credencial,
                                                      secreto, usuario):
    cat = catalogo(tmp_path, yaml_con(credencial))
    entrada = cat.entradas['zabbix']
    assert entrada.lista, entrada.problemas
    definicion = entrada.definicion
    assert definicion.credencial is None
    assert definicion.valores.credencial() == Credencial(secreto, usuario)
    assert definicion.valores.credencial().usuario == usuario


@pytest.mark.parametrize('credencial', [
    '{}',
    f'{{usuario: "{USUARIO}"}}',
    f'{{password: "{PASSWORD}"}}',
    f'{{token: "{TOKEN}", password: "{PASSWORD}"}}',
    f'{{usuario: "{USUARIO}", token: "{TOKEN}", password: "{PASSWORD}"}}',
])
def test_combinaciones_no_admitidas(tmp_path, credencial):
    cat = catalogo(tmp_path, yaml_con(credencial))
    assert not cat.entradas['zabbix'].lista
    assert 'debe ser' in problemas(cat) and sin_sentinelas(problemas(cat))


@pytest.mark.parametrize('credencial', [
    f'{{token: "{TOKEN}", extra: "{PASSWORD}"}}',
    f'{{Token: "{TOKEN}"}}',
    f'{{{PASSWORD}: "{TOKEN}"}}',
])
def test_claves_desconocidas_son_un_error_sin_nombrarlas(tmp_path, credencial):
    cat = catalogo(tmp_path, yaml_con(credencial))
    assert not cat.entradas['zabbix'].lista
    assert 'clave no admitida' in problemas(cat)
    assert sin_sentinelas(problemas(cat)) and 'extra' not in problemas(cat)


@pytest.mark.parametrize('credencial,texto', [
    ('{token: 12345}', 'texto'),
    ('{token: ""}', 'entre 4'),
    ('{token: "   "}', 'entre 4'),
    ('{token: "abc"}', 'entre 4'),
    ('{token: ~}', 'texto'),
    ('{token: [a]}', 'texto'),
    (f'{{token: "{"x" * 513}"}}', 'entre 4'),
    ('{token: "abcd\\nefg"}', 'saltos de línea'),
])
def test_los_valores_son_texto_no_vacio_y_acotado(tmp_path, credencial, texto):
    cat = catalogo(tmp_path, yaml_con(credencial))
    assert not cat.entradas['zabbix'].lista
    assert texto in problemas(cat)
    assert 'xxxxx' not in problemas(cat) and '12345' not in problemas(cat)


def test_el_largo_maximo_exacto_se_acepta(tmp_path):
    assert catalogo(tmp_path, yaml_con(f'{{token: "{"x" * 512}"}}')
                    ).entradas['zabbix'].lista


# --- plantilla sin llenar --------------------------------------------------------

@pytest.mark.parametrize('valor', ['<TOKEN_DE_API>', '<x>', ' <TOKEN> '])
def test_es_plantilla(valor):
    assert es_plantilla(valor)


@pytest.mark.parametrize('valor', ['abc', 'a<b>', '<a>b', '<<a>>', '<>x', None, 5])
def test_no_es_plantilla(valor):
    assert not es_plantilla(valor)


def test_plantilla_sin_llenar_en_entrada_activa_es_mal_configurada(tmp_path):
    cat = catalogo(tmp_path, yaml_con('{token: "<TOKEN_DE_API>"}'))
    entrada = cat.entradas['zabbix']
    assert not entrada.lista and entrada.definicion is None
    assert 'sin llenar' in problemas(cat) and '<TOKEN_DE_API>' not in problemas(cat)


def test_plantilla_a_medias_tambien_cuenta(tmp_path):
    cat = catalogo(tmp_path, yaml_con(
        f'{{usuario: "{USUARIO}", password: "<PASSWORD>"}}'))
    assert 'sin llenar' in problemas(cat)


def test_plantilla_sin_llenar_en_entrada_inactiva_solo_valida_estructura(tmp_path):
    cat = catalogo(tmp_path, yaml_con('{token: "<TOKEN_DE_API>"}',
                                      activo='false'))
    entrada = cat.entradas['zabbix']
    assert entrada.problemas == () and entrada.definicion is not None


def test_inactiva_con_estructura_mala_sigue_siendo_error(tmp_path):
    cat = catalogo(tmp_path, yaml_con('{token: "<T>", otra: "<O>"}',
                                      activo='false'))
    assert 'clave no admitida' in problemas(cat)


# --- ejecución -------------------------------------------------------------------

def test_token_en_valor_llega_como_bearer(escena):
    escena.declarar(yaml_con(f'{{token: "{TOKEN}"}}'))
    escena.transporte.respuestas = [resultado_rpc([])]
    resultado = ProveedorConector().consultar(operacion(escena, 'consultar'))
    assert resultado.exito
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        f'Bearer {TOKEN}')


def test_usuario_y_password_en_valor_llegan_como_basic(escena):
    escena.declarar(yaml_con(f'{{usuario: "{USUARIO}", password: "{PASSWORD}"}}',
                             script='basico'),
                    scripts={'basico': SCRIPT_BASIC})
    escena.transporte.respuestas = [200]
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_EXITOSO, resultado
    esperado = base64.b64encode(f'{USUARIO}:{PASSWORD}'.encode()).decode()
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        f'Basic {esperado}')


def test_usuario_y_token_en_basic_usan_el_token_como_secreto(escena):
    escena.declarar(yaml_con(f'{{usuario: "{USUARIO}", token: "{TOKEN}"}}',
                             script='basico'),
                    scripts={'basico': SCRIPT_BASIC})
    escena.transporte.respuestas = [200]
    ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    esperado = base64.b64encode(f'{USUARIO}:{TOKEN}'.encode()).decode()
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        f'Basic {esperado}')


def test_la_referencia_del_gestor_sigue_funcionando(escena):
    escena.declarar(yaml_con(REFERENCIA))
    escena.transporte.respuestas = [resultado_rpc([])]
    ProveedorConector().consultar(operacion(escena, 'consultar'))
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        'Bearer Cr3dencial-Ficticia-De-Prueba')


def test_plantilla_sin_llenar_activa_falla_con_conector_mal_configurado(escena):
    escena.declarar(yaml_con('{token: "<TOKEN_DE_API>"}'))
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    assert resultado.motivo == 'conector_mal_configurado'
    assert escena.transporte.llamadas == []


def test_dos_entradas_con_el_mismo_token_no_chocan(tmp_path):
    texto = (yaml_con(f'{{token: "{TOKEN}"}}')
             + yaml_con(f'{{token: "{TOKEN}"}}', clave='otra'))
    cat = catalogo(tmp_path, texto)
    assert cat.entradas['zabbix'].lista and cat.entradas['otra'].lista


# --- archivo real ausente ----------------------------------------------------------

def test_sin_archivo_real_no_hay_conectores_ni_error(tmp_path, monkeypatch):
    monkeypatch.setattr(scripts_config, 'RAIZ_PROYECTO', tmp_path)
    lectura = leer_definiciones(entorno=entorno())
    assert lectura.entradas == {} and lectura.problemas_generales == ()


def test_sin_archivo_real_el_proveedor_usa_la_base_de_datos(escena, tmp_path,
                                                           monkeypatch):
    monkeypatch.setattr(noop, '_CUENTAS', set())
    monkeypatch.delenv('CONNECTOR_SCRIPTS_FILE', raising=False)
    monkeypatch.setattr(scripts_config, 'RAIZ_PROYECTO', tmp_path)
    resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
    assert resultado.resultado == RESULTADO_EXITOSO
    assert escena.transporte.llamadas == []


def test_cli_validar_sin_archivo_real_no_falla(app, escena, tmp_path,
                                               monkeypatch):
    monkeypatch.delenv('CONNECTOR_SCRIPTS_FILE', raising=False)
    monkeypatch.setattr(scripts_config, 'RAIZ_PROYECTO', tmp_path)
    resultado = cli(app, 'validar')
    assert resultado.exit_code == 0, resultado.output


def test_la_ruta_por_omision_es_el_archivo_real():
    assert scripts_config.ARCHIVO_POR_OMISION == 'conectores/conectores.yaml'
    assert scripts_config.ARCHIVO_PLANTILLA == 'conectores/conectores.example.yaml'
    assert (RAIZ / scripts_config.ARCHIVO_PLANTILLA).is_file()


# --- los valores nunca se muestran ----------------------------------------------------

def test_repr_de_las_estructuras_no_lleva_valores(tmp_path):
    texto = yaml_con(f'{{usuario: "{USUARIO}", password: "{PASSWORD}"}}')
    ruta, carpeta = preparar(tmp_path, texto)
    ruta.chmod(0o600)
    env = entorno(CONNECTOR_ALLOWED_HOSTS=HOST_PERMITIDO)
    lectura = leer_definiciones(ruta, env)
    cat = cargar_catalogo(ruta, env, carpeta)
    entrada = cat.entradas['zabbix']
    for objeto in (lectura, cat, entrada, entrada.definicion,
                   entrada.definicion.valores, lectura.entradas['zabbix'],
                   entrada.definicion.valores.credencial()):
        assert sin_sentinelas(repr(objeto)) and sin_sentinelas(str(objeto))
    assert repr(entrada.definicion.valores) == '<CredencialEnValor>'


def test_repr_de_la_credencial_y_la_configuracion_no_lleva_valores():
    assert sin_sentinelas(repr(Credencial(PASSWORD, USUARIO)))
    assert sin_sentinelas(repr(CredencialEnValor(token=TOKEN)))


def test_la_configuracion_en_codigo_no_muestra_los_valores(tmp_path):
    from app.modules.connectors.scripts_conector import \
        configuracion_de_entrada
    cat = catalogo(tmp_path, yaml_con(f'{{token: "{TOKEN}"}}'))
    configuracion = configuracion_de_entrada(cat.entradas['zabbix'], 1)
    assert configuracion.credential_ref is None
    assert sin_sentinelas(repr(configuracion))


@pytest.mark.parametrize('credencial', [
    f'{{token: "{TOKEN}", password: "{PASSWORD}", usuario: "{USUARIO}"}}',
    f'{{token: "{TOKEN}", extra: "{PASSWORD}"}}',
    f'{{token: "{TOKEN * 40}"}}',
    f'{{password: "{PASSWORD}"}}',
    f'{{token: "{TOKEN}\\n{PASSWORD}"}}',
])
def test_los_mensajes_del_cargador_no_llevan_valores(tmp_path, credencial):
    cat = catalogo(tmp_path, yaml_con(credencial))
    texto = ' '.join(m for _, m in cat.problemas()) + repr(cat)
    assert sin_sentinelas(texto)


def test_un_yaml_roto_con_valores_no_los_muestra(tmp_path):
    cat = catalogo(tmp_path, f'zabbix:\n  credencial: {{token: "{TOKEN}"\n')
    assert cat.problemas_generales and sin_sentinelas(
        ' '.join(cat.problemas_generales))


def test_el_log_y_las_salidas_de_una_ejecucion_no_llevan_valores(escena,
                                                                 caplog):
    escena.declarar(yaml_con(f'{{usuario: "{USUARIO}", token: "{TOKEN}"}}'))
    escena.transporte.respuestas = [error_rpc(-1, f'{TOKEN} {USUARIO}'),
                                    error_rpc(-1, TOKEN)]
    with caplog.at_level(logging.DEBUG):
        obtener_catalogo()
        resultado = ProveedorConector().otorgar(operacion(escena, 'otorgar'))
        otro = ProveedorConector().consultar(operacion(escena, 'consultar'))
    assert resultado.resultado == RESULTADO_ERROR_PERMANENTE
    for texto in (repr(resultado), repr(otro), caplog.text):
        assert TOKEN not in texto and PASSWORD not in texto


def test_cli_validar_y_probar_no_muestran_valores(app, escena):
    escena.declarar(yaml_con(f'{{usuario: "{USUARIO}", token: "{TOKEN}"}}')
                    + yaml_con(f'{{token: "{PASSWORD}", x: "{TOKEN}"}}',
                               clave='rota'))
    validar = cli(app, 'validar')
    escena.transporte.respuestas = [error_rpc(-1, f'{TOKEN} {USUARIO}')]
    probar = cli(app, 'probar', 'zabbix', '--correo', 'ana.ruiz@pruebas.local')
    for salida in (validar, probar):
        assert sin_sentinelas(salida.output)
        assert sin_sentinelas(repr(salida.exception))
    assert validar.exit_code == 1 and 'clave no admitida' in validar.output


def test_cli_probar_con_credencial_en_valor_funciona(app, escena):
    escena.declarar(yaml_con(f'{{token: "{TOKEN}"}}'))
    escena.transporte.respuestas = [resultado_rpc([{'userid': '3'}])]
    resultado = cli(app, 'probar', 'zabbix', '--correo',
                    'ana.ruiz@pruebas.local')
    assert resultado.exit_code == 0, resultado.output
    assert escena.transporte.llamadas[0]['cabeceras']['Authorization'] == (
        f'Bearer {TOKEN}')


# --- permisos del archivo real -----------------------------------------------------------

@pytest.mark.parametrize('modo', [0o644, 0o640, 0o660, 0o604, 0o666])
def test_archivo_con_credenciales_legible_por_otros_es_un_problema(tmp_path,
                                                                   modo):
    cat = catalogo(tmp_path, yaml_con(f'{{token: "{TOKEN}"}}'), modo=modo)
    assert len(cat.problemas_generales) == 1
    aviso = cat.problemas_generales[0]
    assert '600' in aviso and f'{modo:03o}' in aviso and sin_sentinelas(aviso)
    assert cat.entradas['zabbix'].lista  # no bloquea la entrada


@pytest.mark.parametrize('modo', [0o600, 0o400])
def test_archivo_con_credenciales_600_o_400_no_avisa(tmp_path, modo):
    cat = catalogo(tmp_path, yaml_con(f'{{token: "{TOKEN}"}}'), modo=modo)
    assert cat.problemas_generales == ()


def test_archivo_solo_con_plantilla_o_referencias_no_avisa_por_permisos(tmp_path):
    assert catalogo(tmp_path, yaml_con('{token: "<TOKEN_DE_API>"}', activo='false'),
                    modo=0o644).problemas_generales == ()
    assert catalogo(tmp_path, yaml_con('pokemon/zabbix-api'),
                    modo=0o644).problemas_generales == ()


def test_el_aviso_de_permisos_va_al_log_y_no_bloquea_la_ejecucion(escena,
                                                                   tmp_path,
                                                                   caplog):
    escena.declarar(yaml_con(f'{{token: "{TOKEN}"}}'))
    (tmp_path / 'conectores' / 'conectores.yaml').chmod(0o644)
    escena.transporte.respuestas = [resultado_rpc([])]
    with caplog.at_level(logging.WARNING):
        from app.modules.connectors.scripts_catalogo import limpiar_catalogo
        limpiar_catalogo()
        resultado = ProveedorConector().consultar(operacion(escena, 'consultar'))
    assert resultado.exito
    assert 'accesible a otros usuarios' in caplog.text
    assert TOKEN not in caplog.text


def test_cli_validar_avisa_de_los_permisos(app, escena, tmp_path):
    escena.declarar(yaml_con(f'{{token: "{TOKEN}"}}'))
    real = tmp_path / 'conectores' / 'conectores.yaml'
    real.chmod(0o644)
    malo = cli(app, 'validar')
    assert malo.exit_code == 1 and 'accesible a otros usuarios' in malo.output
    real.chmod(0o600)
    bueno = cli(app, 'validar')
    assert bueno.exit_code == 0, bueno.output


def test_cambiar_los_permisos_se_toma_sin_reiniciar(escena, tmp_path):
    escena.declarar(yaml_con(f'{{token: "{TOKEN}"}}'))
    real = tmp_path / 'conectores' / 'conectores.yaml'
    real.chmod(0o644)
    assert obtener_catalogo().problemas_generales
    real.chmod(0o600)
    assert obtener_catalogo().problemas_generales == ()
