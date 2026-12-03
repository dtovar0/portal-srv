"""Migración 0027 (FNC-241): columnas de baja pendiente y códigos de confirmación."""
from alembic import command
from sqlalchemy import inspect, text

from tests.test_migraciones import migrar, motor_vacio  # noqa: F401 (fixture)


def _columnas(motor, tabla='users'):
    return {c['name']: c for c in inspect(motor).get_columns(tabla)}


def test_upgrade_agrega_columnas_nulas_y_la_tabla(motor_vacio):  # noqa: F811
    migrar(motor_vacio, command.upgrade, '0026')
    with motor_vacio.begin() as conexion:
        conexion.execute(text(
            "INSERT INTO users (email, role) VALUES ('a@pruebas.local', 'usuario')"))
    assert 'eliminacion_solicitada_at' not in _columnas(motor_vacio)

    migrar(motor_vacio, command.upgrade, '0027')

    columnas = _columnas(motor_vacio)
    assert columnas['eliminacion_solicitada_at']['nullable'] is True
    assert columnas['eliminacion_error']['nullable'] is True
    with motor_vacio.connect() as conexion:
        assert conexion.execute(text(
            'SELECT eliminacion_solicitada_at FROM users')).scalar() is None
    assert 'user_delete_confirmations' in inspect(motor_vacio).get_table_names()


def test_downgrade_quita_todo(motor_vacio):  # noqa: F811
    migrar(motor_vacio, command.upgrade, '0027')

    migrar(motor_vacio, command.downgrade, '0026')

    assert 'eliminacion_error' not in _columnas(motor_vacio)
    assert 'user_delete_confirmations' not in inspect(motor_vacio).get_table_names()
