"""Migración 0026 (FNC-236): `platforms.clave` única y NOT NULL, rellenada con
el identificador del nombre (la ligadura actual del conector); las repetidas, todas con sufijo."""
import importlib

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from tests.test_migraciones import migrar, motor_vacio  # noqa: F401 (fixture)

M = importlib.import_module('migrations.versions.0026_clave_plataforma')
BASE = 'ou=plataformas,dc=pruebas,dc=local'


def _sembrar(motor, plataformas):
    """`plataformas`: [(id, nombre, dn_usuario)]."""
    with motor.begin() as c:
        c.execute(text("INSERT INTO areas (id, name) VALUES (1, 'Área')"))
        for pid, nombre, dn in plataformas:
            c.execute(text(
                'INSERT INTO platforms (id, name, description, area_id, '
                "ldap_group_user_dn) VALUES (:i, :n, 'd', 1, :dn)"),
                {'i': pid, 'n': nombre, 'dn': dn})


def _claves(motor):
    with motor.connect() as c:
        return [f[0] for f in c.execute(text(
            'SELECT clave FROM platforms ORDER BY id')).all()]


def _subir(motor, plataformas):
    migrar(motor, command.upgrade, '0024')
    _sembrar(motor, plataformas)
    migrar(motor, command.upgrade, '0026')
    return _claves(motor)


def test_la_clave_es_el_identificador_del_nombre_y_no_toca_los_dn(
        motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [
        (1, 'Contabilidad General', f'cn=app-otro-users,{BASE}'),
        (2, 'Nómina Ñandú', None),
        (3, 'Zabbix', f'cn=zabbix-operadores,{BASE}'),
        (4, '¡¡', None)])
    assert claves == ['contabilidad-general', 'nomina-nandu', 'zabbix',
                      'plataforma']
    with motor_vacio.connect() as c:
        dns = [f[0] for f in c.execute(text(
            'SELECT ldap_group_user_dn FROM platforms ORDER BY id'))]
    assert dns[0] == f'cn=app-otro-users,{BASE}' and dns[3] is None


def test_poc_h1_el_cn_del_grupo_ya_no_decide_la_clave(motor_vacio):  # noqa: F811
    """Auditoría FNC-236 (H1): el conector `zabbix` era de la plataforma
    llamada «Zabbix»; el `cn` de otra no se lo quita ni una renombrada lo gana."""
    claves = _subir(motor_vacio, [
        (1, 'Herramienta B', f'cn=app-zabbix-users,{BASE}'),
        (2, 'Zabbix', f'cn=app-monitoreo-users,{BASE}')])
    assert claves == ['herramienta-b', 'zabbix']


def test_poc_h1_las_que_chocan_reciben_sufijo_y_ninguna_la_base(
        motor_vacio, caplog):  # noqa: F811
    with caplog.at_level('WARNING', logger='alembic.runtime.migration'):
        claves = _subir(motor_vacio, [
            (1, 'Zabbix', None), (2, 'ZABBIX', None), (3, 'Zábbix', None),
            (4, 'ERP', None)])
    # Ninguna se queda con `zabbix`: la entrada del YAML sigue sin dueño.
    assert claves == ['zabbix-1', 'zabbix-2', 'zabbix-3', 'erp']
    assert 'zabbix' not in claves
    registrado = [r.getMessage() for r in caplog.records]
    assert len(registrado) == 3 and all('zabbix' in m for m in registrado)
    assert not any('ERP' in m or 'erp' in m for m in registrado)


def test_el_sufijo_salta_claves_ya_tomadas(motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [
        (1, 'ERP', None), (2, 'erp', None), (3, 'erp-1', None)])
    assert claves == ['erp-2', 'erp-3', 'erp-1']


def test_un_nombre_largo_se_recorta_a_la_clave_maxima(motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [(1, 'a' * 60, None), (2, 'a' * 60, None)])
    assert len(claves[0]) == M.LARGO_CLAVE
    assert len(claves[1]) == M.LARGO_CLAVE and claves[1].endswith('-2')
    assert claves[0].endswith('-1')
    assert claves[0] != claves[1]


def test_la_clave_queda_unica_y_obligatoria(motor_vacio):  # noqa: F811
    _subir(motor_vacio, [(1, 'ERP', None)])
    with pytest.raises(IntegrityError):
        _sembrar_otra(motor_vacio, 2, 'erp')
    with pytest.raises(IntegrityError):
        with motor_vacio.begin() as c:
            c.execute(text("INSERT INTO platforms (id, name, description, "
                           "area_id) VALUES (3, 'X', 'd', 1)"))


def _sembrar_otra(motor, pid, clave):
    with motor.begin() as c:
        c.execute(text("INSERT INTO platforms (id, name, description, area_id, "
                       "clave) VALUES (:i, 'Y', 'd', 1, :c)"),
                  {'i': pid, 'c': clave})


def test_downgrade_quita_la_columna_y_vuelve_a_subir(motor_vacio):  # noqa: F811
    _subir(motor_vacio, [(1, 'ERP', None)])
    migrar(motor_vacio, command.downgrade, '0024')
    columnas = {c['name'] for c in inspect(motor_vacio).get_columns('platforms')}
    assert 'clave' not in columnas
    migrar(motor_vacio, command.upgrade, '0026')
    assert _claves(motor_vacio) == ['erp']


def test_el_sufijo_salta_las_claves_de_conectores_yaml(
        motor_vacio, monkeypatch, tmp_path):  # noqa: F811
    """FNC-239: un sufijo no debe ligar una entrada del YAML sin plataforma."""
    from app.modules.connectors.scripts_catalogo import limpiar_catalogo
    from tests.connectors import scripts_apoyo as apoyo
    ruta, carpeta = apoyo.preparar(tmp_path, apoyo.yaml_zabbix(
        clave='erp-1', destino=apoyo.HOST, credencial='pokemon/x-api'))
    monkeypatch.setenv('CONNECTOR_SCRIPTS_FILE', str(ruta))
    monkeypatch.setattr('app.modules.connectors.scripts_cargador.'
                        'CARPETA_SCRIPTS', carpeta)
    limpiar_catalogo()
    claves = _subir(motor_vacio, [(1, 'ERP', None), (2, 'erp', None)])
    assert claves == ['erp-2', 'erp-3']


def test_si_el_yaml_no_se_puede_leer_se_sigue_con_un_aviso(
        motor_vacio, monkeypatch, caplog):  # noqa: F811
    import app.modules.connectors.scripts_catalogo as catalogo

    def roto():
        raise RuntimeError('x')
    monkeypatch.setattr(catalogo, 'claves_en_codigo', roto)
    with caplog.at_level('WARNING', logger='alembic.runtime.migration'):
        claves = _subir(motor_vacio, [(1, 'ERP', None), (2, 'erp', None)])
    assert claves == ['erp-1', 'erp-2']
    assert any('flask conectores validar' in r.getMessage()
               for r in caplog.records)
