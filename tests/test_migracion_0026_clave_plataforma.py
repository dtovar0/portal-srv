"""Migración 0026 (FNC-236): `platforms.clave` única y NOT NULL, rellenada con
el `cn` del grupo de usuarios o, si no se puede, con el identificador del nombre."""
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


def test_rellena_con_el_cn_sin_prefijo_ni_sufijo(motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [
        (1, 'Contabilidad General', f'cn=app-conta-gral-users,{BASE}'),
        (2, 'Nómina', f'cn=nomina-usuario,{BASE}'),
        (3, 'Mesa', f'CN=APP-Mesa-Users,{BASE}'),
        (4, 'Zabbix', f'cn=zabbix,{BASE}')])
    assert claves == ['conta-gral', 'nomina', 'mesa', 'zabbix']


def test_sin_dn_o_con_cn_invalido_usa_el_identificador_del_nombre(
        motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [
        (1, 'Contabilidad General', None),
        (2, 'Nómina Ñandú', f'cn=app-con espacio-users,{BASE}'),
        (3, 'uid raro', 'uid=algo,dc=x'),
        (4, '¡¡', None)])
    assert claves == ['contabilidad-general', 'nomina-nandu', 'uid-raro',
                      'plataforma']


def test_las_colisiones_llevan_sufijo_numerico_por_orden_de_id(
        motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [
        (1, 'ERP', f'cn=app-erp-users,{BASE}'),
        (2, 'erp', None),
        (3, 'Erp', None),
        (4, 'Otra', f'cn=erp-usuario,{BASE}')])
    assert claves == ['erp', 'erp-2', 'erp-3', 'erp-4']


def test_un_nombre_largo_se_recorta_a_la_clave_maxima(motor_vacio):  # noqa: F811
    claves = _subir(motor_vacio, [(1, 'a' * 60, None), (2, 'a' * 60, None)])
    assert len(claves[0]) == M.LARGO_CLAVE
    assert len(claves[1]) == M.LARGO_CLAVE and claves[1].endswith('-2')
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
