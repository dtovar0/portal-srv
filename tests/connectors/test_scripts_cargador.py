"""Cargador de `conectores/conectores.yaml` y sus scripts (FNC-224)."""
import pytest

from app.modules.connectors import scripts_cargador
from app.modules.connectors.scripts_cargador import (ErrorScript,
                                                     cargar_catalogo,
                                                     revisar_codigo)
from app.modules.connectors.scripts_config import (Definicion,
                                                   leer_definiciones,
                                                   ruta_del_archivo)
from tests.connectors.scripts_apoyo import (HOST, RAIZ, SCRIPT_MINIMO,
                                            entorno, preparar, yaml_zabbix)


def catalogo(tmp_path, yaml_texto, scripts=None, **env):
    ruta, carpeta = preparar(tmp_path, yaml_texto, scripts)
    return cargar_catalogo(ruta, entorno(**env), carpeta)


def mensajes(cat, clave='zabbix'):
    return ' | '.join(cat.entradas[clave].problemas)


def test_un_yaml_valido_deja_la_entrada_lista(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix())
    entrada = cat.entradas['zabbix']
    assert cat.problemas() == []
    assert entrada.lista
    assert entrada.definicion == Definicion(
        clave='zabbix', script='zabbix', destino=HOST,
        credencial='pokemon/zabbix-api',
        params={'directorio': '1'})


def test_un_archivo_vacio_no_tiene_conectores(tmp_path):
    cat = catalogo(tmp_path, '')
    assert cat.entradas == {} and cat.problemas() == []


def test_el_campo_se_llama_host_y_destino_ya_no_se_acepta(tmp_path):
    """FNC-233: `host` reemplaza a `destino` (sin alias: no había conectores en producción)."""
    cat = catalogo(tmp_path, yaml_zabbix().replace('  host: ', '  destino: '))
    assert 'Campo no admitido' in mensajes(cat)
    assert 'Falta `host`' in mensajes(cat)
    assert not cat.entradas['zabbix'].lista


def test_una_clave_desconocida_es_un_error(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(extra='  nuevo: 1\n'))
    assert 'Campo no admitido (revisa la indentación)' in mensajes(cat)
    # FNC-229 (B1): el nombre del campo no se repite (podría ser un secreto).
    assert 'nuevo' not in mensajes(cat)
    assert not cat.entradas['zabbix'].lista


def test_faltan_campos_obligatorios(tmp_path):
    cat = catalogo(tmp_path, 'zabbix:\n  activo: true\n')
    texto = mensajes(cat)
    for campo in ('script', 'host', 'credencial'):
        assert f'Falta `{campo}`' in texto


@pytest.mark.parametrize('clave', ['Zabbix', 'mi plataforma', 'conta_general',
                                   'zabbix-'])
def test_la_clave_debe_ser_la_del_grupo(tmp_path, clave):
    cat = catalogo(tmp_path, yaml_zabbix(clave=f'"{clave}"'))
    assert 'La clave debe ser la de la plataforma' in mensajes(cat, clave)


def test_la_clave_usa_la_misma_derivacion_que_el_grupo(tmp_path):
    from app.modules.platforms.grupos import identificador
    clave = identificador('Contabilidad Génerál')
    cat = catalogo(tmp_path, yaml_zabbix(clave=clave))
    assert clave == 'contabilidad-general' and cat.entradas[clave].lista


def test_script_inexistente(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(script='fantasma'))
    assert 'no existe en la carpeta' in mensajes(cat)


@pytest.mark.parametrize('script', ['../zabbix', 'a/b', 'zabbix.py', 'Zabbix',
                                    '/etc/passwd', 'os.path', '_x'])
def test_nombres_de_script_con_ruta_o_punto_se_rechazan(tmp_path, script):
    cat = catalogo(tmp_path, yaml_zabbix(script=f'"{script}"'))
    assert '`script` debe ser el nombre de un módulo' in mensajes(cat)


def test_script_fuera_de_la_carpeta_por_enlace_simbolico(tmp_path):
    ruta, carpeta = preparar(tmp_path, yaml_zabbix(), scripts={})
    fuera = tmp_path / 'fuera.py'
    fuera.write_text(SCRIPT_MINIMO, encoding='utf-8')
    (carpeta / 'zabbix.py').symlink_to(fuera)
    cat = cargar_catalogo(ruta, entorno(), carpeta)
    assert 'no existe en la carpeta' in mensajes(cat)
    with pytest.raises(ErrorScript):
        scripts_cargador.ruta_del_script('zabbix', carpeta)


def test_host_fuera_de_la_lista_blanca(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(destino='otro.pruebas.local'))
    assert 'no está en CONNECTOR_ALLOWED_HOSTS' in mensajes(cat)


IP_LITERAL = '.'.join(('203', '0', '113', '5'))


@pytest.mark.parametrize('destino', [
    f'"{IP_LITERAL}"', f'"https://{IP_LITERAL}"', '"x.local:8080"',
    '"https://x.local:8443"', '"https://x.local/api"', '"https://u@x.local"',
    '"ftp://x.local"', '""'])
def test_host_que_no_es_un_nombre_de_servidor(tmp_path, destino):
    cat = catalogo(tmp_path, yaml_zabbix(destino=destino))
    assert '`host` debe ser el nombre del servidor' in mensajes(cat)


@pytest.mark.parametrize('destino', [
    'HOST', '"https://HOST"', '"https://HOST/"', '"HTTPS://HOST"'])
def test_host_acepta_el_nombre_con_o_sin_https(tmp_path, destino):
    """FNC-233: con o sin `https://` (y `/` final) es el mismo host, por HTTPS."""
    cat = catalogo(tmp_path, yaml_zabbix(destino=destino.replace('HOST', HOST)))
    assert cat.problemas() == []
    assert cat.entradas['zabbix'].definicion.destino == HOST


def test_host_con_http_se_rechaza(tmp_path):
    """FNC-233 (dueño): `http://` se reconoce pero no se permite."""
    cat = catalogo(tmp_path, yaml_zabbix(destino=f'"http://{HOST}"'))
    assert 'no está permitido: la credencial viajaría sin cifrar' in mensajes(cat)
    assert not cat.entradas['zabbix'].lista


@pytest.mark.parametrize('credencial', ['', '"con espacio"', '"../x"',
                                        '"a__b"', '"/abs"', '123', 'null'])
def test_credencial_mal_formada(tmp_path, credencial):
    cat = catalogo(tmp_path, yaml_zabbix(credencial=credencial))
    assert 'referencia del ítem en el gestor' in mensajes(cat)


def test_credencial_reservada_del_directorio(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(credencial='pokemon/ldap-bind'),
                   LDAP_BIND_PASSWORD_REF='pokemon/ldap-bind')
    assert 'reservada para el directorio' in mensajes(cat)


def test_credenciales_equivalentes_entre_entradas(tmp_path):
    texto = (yaml_zabbix(credencial='pokemon/erp-api')
             + yaml_zabbix(clave='otra', credencial='pokemon/erp_api'))
    cat = catalogo(tmp_path, texto)
    assert 'equivale a la de otra entrada' in mensajes(cat)
    assert 'equivale a la de otra entrada' in mensajes(cat, 'otra')


def test_params_con_un_secreto_se_rechazan(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(extra='    password: x\n'))
    assert 'parece un secreto' in mensajes(cat)


def test_yaml_invalido_es_un_problema_general_sin_detalle(tmp_path):
    cat = catalogo(tmp_path, 'zabbix: [sin cerrar\n  x: "')
    assert cat.entradas == {}
    assert cat.problemas_generales and 'no es un YAML válido' in (
        cat.problemas_generales[0])


def test_clave_repetida_es_un_error(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix() + yaml_zabbix(destino='b.local'))
    assert 'repite una clave' in cat.problemas_generales[0]


def test_una_etiqueta_de_objeto_python_no_se_ejecuta(tmp_path):
    cat = catalogo(tmp_path, 'zabbix: !!python/object/apply:os.system ["x"]\n')
    assert cat.entradas == {} and cat.problemas_generales


def test_el_raiz_debe_ser_un_objeto(tmp_path):
    cat = catalogo(tmp_path, '- zabbix\n')
    assert 'debe ser un objeto' in cat.problemas_generales[0]


def test_archivo_explicito_inexistente_es_un_problema(tmp_path):
    lectura = leer_definiciones(tmp_path / 'no-existe.yaml', entorno())
    assert lectura.problemas_generales
    # Sin la variable, la ausencia del archivo por omisión no es un problema.
    ruta, explicita = ruta_del_archivo({})
    assert ruta.parts[-2:] == ('conectores', 'conectores.yaml')
    assert explicita is False


def test_la_ruta_del_archivo_es_configurable(tmp_path):
    ruta, explicita = ruta_del_archivo({'CONNECTOR_SCRIPTS_FILE': '/x/y.yaml'})
    assert str(ruta) == '/x/y.yaml' and explicita


def test_un_script_con_imports_prohibidos_no_se_importa(tmp_path):
    malo = 'import socket\n' + SCRIPT_MINIMO
    cat = catalogo(tmp_path, yaml_zabbix(), scripts={'zabbix': malo})
    assert 'import no permitido: socket' in mensajes(cat)
    assert cat.entradas['zabbix'].modulo is None


def test_un_script_sin_funciones_se_rechaza(tmp_path):
    cat = catalogo(tmp_path, yaml_zabbix(), scripts={'zabbix': 'X = 1\n'})
    assert 'faltan: otorgar, revocar, consultar' in mensajes(cat)


def test_un_script_que_falla_al_importarse_no_filtra_el_texto(tmp_path):
    codigo = 'raise ValueError("secreto-123")\n'
    cat = catalogo(tmp_path, yaml_zabbix(), scripts={'zabbix': codigo})
    assert 'falló al importarse' in mensajes(cat)
    assert 'secreto-123' not in mensajes(cat)


def test_validar_params_del_script_se_aplica_a_las_entradas_activas(tmp_path):
    texto = yaml_zabbix().replace('directorio: "1"', 'directorio: "x"')
    cat = catalogo(tmp_path, texto)
    assert '`params.directorio`' in mensajes(cat)
    assert not cat.entradas['zabbix'].lista


def test_una_entrada_inactiva_solo_valida_la_estructura(tmp_path):
    texto = yaml_zabbix(destino='zabbix.ejemplo.local', activo='false'
                        ).replace('rol: "1"', 'rol: "ID_ROL"')
    cat = catalogo(tmp_path, texto)
    assert cat.problemas() == []
    assert cat.entradas['zabbix'].activo is False
    assert cat.entradas['zabbix'].lista is False


def test_un_problema_en_una_entrada_no_afecta_a_las_demas(tmp_path):
    texto = yaml_zabbix() + yaml_zabbix(clave='rota', script='fantasma')
    cat = catalogo(tmp_path, texto)
    assert cat.entradas['zabbix'].lista and not cat.entradas['rota'].lista
    assert [c for c, _ in cat.problemas()] == ['rota']


def test_la_plantilla_del_repositorio_es_valida(tmp_path):
    """FNC-229: el repositorio lleva `conectores.example.yaml`; el real no."""
    plantilla = RAIZ / 'conectores' / 'conectores.example.yaml'
    cat = cargar_catalogo(ruta=plantilla, entorno=entorno())
    assert cat.problemas() == []
    assert 'zabbix' in cat.entradas and cat.entradas['zabbix'].activo is False


# --- revisión del código de los scripts -------------------------------------

@pytest.mark.parametrize('codigo', [
    'import socket',
    'import subprocess',
    'import requests',
    'import urllib.request',
    'from urllib import request',
    'import os\nos.system("x")',
    'from os import system',
    'import http.client',
    'import ssl',
    'import importlib',
    'import ctypes',
    'from app import db',
    'from app.modules.connectors import http_transporte',
    'from app.modules.provisioning import saneo',
    'from app.modules.provisioning.providers import Provisioner',
    'from app.modules.provisioning.saneo import os',
    'from json import *',
    'from . import x',
    'eval("1")',
    'exec("1")',
    'open("/etc/passwd")',
    '__import__("os")',
    'getattr(ctx, "x")',
    'ctx._credencial',
    '().__class__',
    # Alcanzar `sys`/`os` por los módulos permitidos (auditor-seguridad H2).
    'from enum import sys',
    'from typing import sys',
    'import enum\nenum.sys.modules["os"]',
    'import typing\ntyping.sys',
    'import typing\ntyping.get_type_hints(f)',
    'import dataclasses\ndataclasses.sys.modules["os"].system("id")',
    '__builtins__["open"]("/etc/passwd")',
    '"{0._credencial.secreto}".format(ctx)',
    '"{0}".format_map(ctx)',
    'match ctx:\n    case object(x=1):\n        pass',
])
def test_revisar_codigo_rechaza_lo_prohibido(codigo):
    assert revisar_codigo(codigo)


def test_revisar_codigo_acepta_lo_permitido():
    assert revisar_codigo(
        'import json\nimport re\nfrom dataclasses import dataclass\n'
        'from app.modules.provisioning.providers import '
        'ResultadoProveedor, permanente\n'
        'from app.modules.provisioning.saneo import MOTIVO_RED\n'
        'from app.modules.provisioning.tipos import RESULTADO_EXITOSO\n'
    ) == []


def test_revisar_codigo_con_sintaxis_invalida():
    assert revisar_codigo('def (') == ['el módulo no se puede analizar']


def test_se_ejecuta_el_texto_revisado_y_no_un_pyc_ni_el_archivo(tmp_path):
    ruta, carpeta = preparar(tmp_path, yaml_zabbix(),
                             scripts={'zabbix': SCRIPT_MINIMO})
    pycache = carpeta / '__pycache__'
    pycache.mkdir()
    (pycache / 'zabbix.cpython-312.pyc').write_bytes(b'basura')
    modulo = scripts_cargador.cargar_script('zabbix', carpeta)
    assert callable(modulo.otorgar)
    assert modulo.__name__.startswith('conectores_en_codigo.')
