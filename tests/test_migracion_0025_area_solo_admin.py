"""Migración 0025 (FNC-235): `areas.solo_admin`."""
from alembic import command
from sqlalchemy import inspect, text

from tests.test_migraciones import migrar, motor_vacio  # noqa: F401 (fixture)


def _columnas(motor):
    return {c['name']: c for c in inspect(motor).get_columns('areas')}


def test_upgrade_agrega_la_columna_en_falso_para_las_areas_existentes(
        motor_vacio):  # noqa: F811
    migrar(motor_vacio, command.upgrade, '0024')
    with motor_vacio.begin() as conexion:
        conexion.execute(text("INSERT INTO areas (name) VALUES ('Finanzas')"))
    assert 'solo_admin' not in _columnas(motor_vacio)

    migrar(motor_vacio, command.upgrade, '0025')

    assert _columnas(motor_vacio)['solo_admin']['nullable'] is False
    with motor_vacio.connect() as conexion:
        valor = conexion.execute(text('SELECT solo_admin FROM areas')).scalar()
    assert not valor


def test_downgrade_quita_la_columna(motor_vacio):  # noqa: F811
    migrar(motor_vacio, command.upgrade, '0025')

    migrar(motor_vacio, command.downgrade, '0024')

    assert 'solo_admin' not in _columnas(motor_vacio)
