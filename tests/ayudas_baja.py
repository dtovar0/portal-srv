"""Ayudas de las pruebas de baja de cuentas (FNC-241)."""
import pytest
from sqlalchemy import event

from app import db


@pytest.fixture
def llaves_foraneas(app):
    """Activa las llaves foráneas en SQLite para reproducir PostgreSQL."""
    def activar(conexion, _):
        conexion.execute('PRAGMA foreign_keys=ON')
    event.listen(db.engine, 'connect', activar)
    db.session.remove()
    db.engine.dispose()
    yield
    event.remove(db.engine, 'connect', activar)


def pedir_codigo(cliente, usuario_id):
    r = cliente.post(f'/api/v1/users/{usuario_id}/confirmacion-borrado')
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()['codigo']


def eliminar(cliente, usuario_id, codigo=None):
    """Pide el código (si no se da) y elimina la cuenta."""
    if codigo is None:
        codigo = pedir_codigo(cliente, usuario_id)
    return cliente.delete(f'/api/v1/users/{usuario_id}', json={'codigo': codigo})
