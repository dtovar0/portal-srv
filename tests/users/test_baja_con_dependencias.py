"""Baja de un usuario con historial (FNC-241; sustituye a FNC-234).

FNC-234 respondía 409 `usuario_con_historial`; el dueño cambió la decisión
(2026-12-03): la cuenta y su historial se borran. PostgreSQL (producción)
aplica las llaves foráneas; SQLite de pruebas solo con el PRAGMA.
"""
from app import db
from app.authz import ROLE_ADMIN, ROLE_USER
from app.modules.access.models import PlatformAccessGrant
from app.modules.access_requests.models import PlatformAccessRequest
from app.modules.audit.models import AuditLog
from app.modules.auth.models import User
from app.modules.notifications.models import InAppNotification, NotificationRead
from app.modules.users.models import EntregaCredenciales
from tests import fabricas
from tests.ayudas_baja import eliminar, llaves_foraneas  # noqa: F401


def _escena():
    area = fabricas.crear_area('Finanzas')
    plataforma = fabricas.crear_plataforma(area, 'ERP')
    usuario = fabricas.crear_usuario(ROLE_USER, email='ana@pruebas.local', areas=[area])
    return plataforma, usuario


def test_baja_de_usuario_sin_historial(app, llaves_foraneas, cliente_como):
    _, usuario = _escena()
    user_id = usuario.id
    r = eliminar(cliente_como(fabricas.crear_usuario(ROLE_ADMIN)), user_id)
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {'status': 'success', 'eliminado': True}
    assert db.session.get(User, user_id) is None


def test_baja_con_historial_es_logica_y_lo_conserva(
        app, llaves_foraneas, cliente_como):
    """Acceso revocado y solicitudes: se conservan; la cuenta queda marcada.
    Notificaciones, entrega y lecturas sí se borran."""
    plataforma, usuario = _escena()
    otro = fabricas.crear_usuario(ROLE_USER, areas=[plataforma.area])
    uid, otro_id = usuario.id, otro.id
    propio = fabricas.crear_acceso(usuario, plataforma, estado='revocado')
    db.session.add_all([
        PlatformAccessRequest(user_id=uid, platform_id=plataforma.id,
                              level='usuario', status='aprobada'),
        InAppNotification(user_id=uid, title='Aviso', message='Hola'),
        EntregaCredenciales(user_id=uid, uid='ana', max_attempts=3),
    ])
    glob = InAppNotification(user_id=None, title='Global', message='Todos')
    db.session.add(glob)
    db.session.commit()
    db.session.add(NotificationRead(notification_id=glob.id, user_id=uid))
    db.session.commit()
    propio_id = propio.id

    r = eliminar(cliente_como(fabricas.crear_usuario(ROLE_ADMIN)), uid)

    assert r.status_code == 200, r.get_json()
    db.session.remove()
    cuenta = db.session.get(User, uid)
    assert cuenta.deleted_at is not None and cuenta.is_active is False
    assert cuenta.deleted_email == 'ana@pruebas.local'
    assert cuenta.email == f'eliminada-{uid}@eliminada.invalid'
    assert cuenta.email_mostrado == 'ana@pruebas.local'
    assert cuenta.areas == []
    assert db.session.get(PlatformAccessGrant, propio_id).user_id == uid
    assert PlatformAccessRequest.query.filter_by(user_id=uid).count() == 1
    assert InAppNotification.query.filter_by(user_id=uid).count() == 0
    assert NotificationRead.query.filter_by(user_id=uid).count() == 0
    assert EntregaCredenciales.query.filter_by(user_id=uid).count() == 0
    assert db.session.get(User, otro_id) is not None


def test_borrado_fisico_sin_historial_limpia_lo_propio(
        app, llaves_foraneas, cliente_como):
    """Sin accesos ni solicitudes: borrado físico; los actores de lo que otros
    recibieron quedan en NULL y notificaciones y entrega se borran."""
    plataforma, usuario = _escena()
    otro = fabricas.crear_usuario(ROLE_USER, areas=[plataforma.area])
    uid, otro_id = usuario.id, otro.id
    ajeno = fabricas.crear_acceso(otro, plataforma, estado='activo')
    ajeno.granted_by, ajeno.revoked_by = uid, uid
    db.session.add_all([
        PlatformAccessRequest(user_id=otro_id, platform_id=plataforma.id,
                              level='usuario', status='aprobada', decided_by=uid),
        InAppNotification(user_id=uid, title='Aviso', message='Hola'),
        EntregaCredenciales(user_id=uid, uid='ana', max_attempts=3),
    ])
    db.session.commit()
    ajeno_id = ajeno.id

    r = eliminar(cliente_como(fabricas.crear_usuario(ROLE_ADMIN)), uid)

    assert r.status_code == 200, r.get_json()
    db.session.remove()
    assert db.session.get(User, uid) is None
    assert InAppNotification.query.filter_by(user_id=uid).count() == 0
    assert EntregaCredenciales.query.filter_by(user_id=uid).count() == 0
    sobreviviente = db.session.get(PlatformAccessGrant, ajeno_id)
    assert (sobreviviente.granted_by, sobreviviente.revoked_by) == (None, None)
    assert PlatformAccessRequest.query.filter_by(user_id=otro_id).one().decided_by is None


def test_la_bitacora_conserva_la_baja(app, llaves_foraneas, cliente_como):
    _, usuario = _escena()
    admin = fabricas.crear_usuario(ROLE_ADMIN)
    r = eliminar(cliente_como(admin), usuario.id)
    assert r.status_code == 200
    db.session.remove()
    assert AuditLog.query.filter_by(
        action='ELIMINAR USUARIO: ana@pruebas.local').count() == 1


def test_otra_referencia_responde_409_y_no_500(app, llaves_foraneas,
                                               cliente_como, monkeypatch):
    """Red de seguridad: una llave foránea no prevista no termina en 500."""
    from sqlalchemy.exc import IntegrityError
    from app.modules.users import baja

    _, usuario = _escena()
    uid = usuario.id
    db.session.add(InAppNotification(user_id=uid, title='Aviso', message='Hola'))
    db.session.commit()

    def falla(cuenta, como_sistema=False):
        raise IntegrityError('DELETE', {}, Exception('fk'))
    monkeypatch.setattr(baja, 'borrar_cuenta', falla)
    r = eliminar(cliente_como(fabricas.crear_usuario(ROLE_ADMIN)), uid)
    assert r.status_code == 409
    assert r.get_json()['code'] == 'conflicto_de_datos'
    db.session.remove()
    assert db.session.get(User, uid) is not None
