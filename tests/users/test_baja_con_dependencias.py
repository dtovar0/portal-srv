"""Baja de un usuario con historial: 409 y sugerencia de desactivar, nunca 500.

Reporte del dueño 2026-12-03 (toast «error 500» al eliminar). PostgreSQL
(producción) aplica las llaves foráneas; SQLite de pruebas solo con el PRAGMA.
"""
import pytest
from sqlalchemy import event

from app import db
from app.authz import ROLE_ADMIN, ROLE_USER
from app.modules.auth.models import User
from app.modules.notifications.models import InAppNotification
from tests import fabricas

RUTA = '/api/v1/users/{}'
CODIGO = 'usuario_con_historial'


@pytest.fixture(autouse=True)
def llaves_foraneas(app):
    """Activa las llaves foráneas en SQLite para reproducir PostgreSQL."""
    def activar(conexion, _):
        conexion.execute('PRAGMA foreign_keys=ON')
    event.listen(db.engine, 'connect', activar)
    db.session.remove()
    db.engine.dispose()
    yield
    event.remove(db.engine, 'connect', activar)


@pytest.fixture
def escena(app):
    area = fabricas.crear_area('Finanzas')
    plataforma = fabricas.crear_plataforma(area, 'ERP')
    usuario = fabricas.crear_usuario(ROLE_USER, email='ana@pruebas.local', areas=[area])
    return plataforma, usuario


def _eliminar(cliente_como, usuario):
    return cliente_como(fabricas.crear_usuario(ROLE_ADMIN)).delete(RUTA.format(usuario.id))


def _bloqueada(r, user_id):
    cuerpo = r.get_json()
    assert r.status_code == 409, r.get_data(as_text=True)[:300]
    assert cuerpo['code'] == CODIGO
    assert 'desactívalo' in cuerpo['message']
    db.session.remove()
    assert db.session.get(User, user_id) is not None


def test_baja_de_usuario_sin_historial(app, cliente_como, escena):
    _, usuario = escena
    user_id = usuario.id
    r = _eliminar(cliente_como, usuario)
    assert r.status_code == 200, r.get_json()
    assert db.session.get(User, user_id) is None


@pytest.mark.parametrize('estado', ['activo', 'revocado'])
def test_baja_con_acceso_se_bloquea(app, cliente_como, escena, estado):
    plataforma, usuario = escena
    fabricas.crear_acceso(usuario, plataforma, estado=estado)
    _bloqueada(_eliminar(cliente_como, usuario), usuario.id)


def test_otra_referencia_responde_409_y_no_500(app, cliente_como, escena):
    """Red de seguridad: una llave foránea no prevista no termina en 500."""
    _, usuario = escena
    db.session.add(InAppNotification(user_id=usuario.id, title='Aviso', message='Hola'))
    db.session.commit()
    _bloqueada(_eliminar(cliente_como, usuario), usuario.id)
