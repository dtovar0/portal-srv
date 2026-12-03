"""Baja de una cuenta con accesos por revocar (FNC-241).

Plataforma LDAP (con trabajo `revocar`) y, para el caso manual, una sin
conector. Llaves foráneas activas como en PostgreSQL.
"""
from app import db
from app.modules.access.models import PlatformAccessGrant
from app.modules.access.tipos import (ESTADO_ACTIVO, ESTADO_EN_PROCESO,
                                      ESTADO_FALLIDO,
                                      ESTADO_FALLO_REVOCACION, ESTADO_REVOCADO,
                                      ESTADO_REVOCANDO)
from app.modules.auth.models import User
from app.modules.platforms.tipos import TIPO_CONECTOR
from app.modules.provisioning.providers import permanente
from app.modules.provisioning.models import ProvisioningJob
from app.modules.users.baja import MOTIVO_CUENTA_ELIMINADA
from tests import fabricas
from tests.access.conftest import recargar
from tests.ayudas_baja import eliminar, llaves_foraneas  # noqa: F401


def _cuenta(uid):
    db.session.expire_all()
    return db.session.get(User, uid)


def _eliminada(uid):
    """Baja lógica aplicada: la fila sigue, marcada, y el historial intacto."""
    cuenta = _cuenta(uid)
    return cuenta is not None and cuenta.deleted_at is not None


def test_con_acceso_activo_responde_202_y_desactiva(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    uid, aid = escena['usuario'].id, acceso.id

    r = eliminar(cliente_como(escena['super']), uid)

    assert r.status_code == 202, r.get_json()
    assert r.get_json() == {'status': 'accepted', 'eliminacion_pendiente': True,
                            'revocaciones': 1}
    cuenta = _cuenta(uid)
    assert cuenta is not None and cuenta.is_active is False
    assert cuenta.eliminacion_solicitada_at is not None
    assert recargar(aid).status == ESTADO_REVOCANDO
    assert recargar(aid).revoke_reason == MOTIVO_CUENTA_ELIMINADA


def test_al_terminar_la_revocacion_se_borra_la_cuenta(
        llaves_foraneas, escena, cliente_como, cola_falsa,  # noqa: F811
        proveedor_simulado):
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    uid, aid = escena['usuario'].id, acceso.id
    eliminar(cliente_como(escena['super']), uid)

    assert cola_falsa.procesar() == ['exitoso']

    assert _eliminada(uid)
    cuenta = _cuenta(uid)
    assert cuenta.deleted_email == 'ana@pruebas.local'
    assert cuenta.email != 'ana@pruebas.local' and not cuenta.is_active
    # El historial se conserva: el acceso revocado sigue a nombre de la cuenta.
    acceso = db.session.get(PlatformAccessGrant, aid)
    assert acceso.user_id == uid and acceso.status == ESTADO_REVOCADO
    assert [n for n, _ in proveedor_simulado.llamadas] == ['revocar']
    assert ProvisioningJob.query.filter_by(access_id=aid).one().user_id == uid


def test_con_dos_accesos_se_borra_al_terminar_el_ultimo(
        llaves_foraneas, escena, cliente_como, cola_falsa,  # noqa: F811
        proveedor_simulado):
    otra = fabricas.crear_plataforma(
        escena['area'], 'Nómina', integration_type=escena['plataforma'].integration_type,
        ldap_group_user_dn=escena['plataforma'].ldap_group_user_dn + 'x')
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    fabricas.crear_acceso(escena['usuario'], otra)
    uid = escena['usuario'].id

    r = eliminar(cliente_como(escena['super']), uid)
    assert r.get_json()['revocaciones'] == 2

    primero = cola_falsa.mensajes.pop(0)
    cola_falsa.mensajes.insert(0, primero)
    mensajes = list(cola_falsa.mensajes)
    cola_falsa.mensajes = mensajes[:1]
    cola_falsa.procesar()
    assert not _eliminada(uid)               # falta una
    cola_falsa.mensajes = mensajes[1:]
    cola_falsa.procesar()
    assert _eliminada(uid)


def test_si_la_revocacion_falla_no_se_borra_y_queda_el_motivo(
        llaves_foraneas, escena, cliente_como, cola_falsa,  # noqa: F811
        proveedor_simulado, sin_correo):
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    uid, aid = escena['usuario'].id, acceso.id
    eliminar(cliente_como(escena['super']), uid)
    proveedor_simulado.resultados = [permanente('rechazado')]

    assert cola_falsa.procesar() == ['fallido']

    assert recargar(aid).status == ESTADO_FALLO_REVOCACION
    cuenta = _cuenta(uid)
    assert cuenta is not None and cuenta.is_active is False
    assert cuenta.deleted_at is None
    assert 'No se pudo revocar el acceso en Contabilidad' in cuenta.eliminacion_error
    # El motivo es visible en el listado de usuarios.
    lista = cliente_como(escena['super']).get('/api/v1/users').get_json()
    fila = next(u for u in lista if u['id'] == uid)
    assert fila['deletion_pending'] is True
    assert 'No se pudo revocar' in fila['deletion_error']


def test_con_revocacion_fallida_previa_responde_409(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'],
                          estado=ESTADO_FALLO_REVOCACION)
    r = eliminar(cliente_como(escena['super']), escena['usuario'].id)
    assert r.status_code == 409
    assert r.get_json()['code'] == 'revocacion_fallida'
    assert _cuenta(escena['usuario'].id) is not None


def test_con_acceso_fallido_sin_resolver_responde_409(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'],
                          estado=ESTADO_FALLIDO)
    r = eliminar(cliente_como(escena['super']), escena['usuario'].id)
    assert r.status_code == 409
    assert r.get_json()['code'] == 'acceso_fallido'


def test_acceso_en_proceso_se_revoca_al_confirmarse(
        llaves_foraneas, escena, cliente_como, cola_falsa,  # noqa: F811
        proveedor_simulado):
    from app.modules.access import services
    from app.modules.access.tipos import ORIGEN_SOLICITUD
    acceso = services.otorgar(escena['usuario'], escena['plataforma'],
                              'usuario', ORIGEN_SOLICITUD,
                              actor=escena['admin'], request_id=1)
    db.session.commit()
    uid, aid = escena['usuario'].id, acceso.id
    assert recargar(aid).status == ESTADO_EN_PROCESO

    r = eliminar(cliente_como(escena['super']), uid)
    assert r.status_code == 202 and r.get_json()['revocaciones'] == 1

    assert cola_falsa.procesar() == ['exitoso']      # otorgar → activo → revocar
    assert recargar(aid).status == ESTADO_REVOCANDO
    assert not _eliminada(uid)
    assert cola_falsa.procesar() == ['exitoso']      # la revocación
    assert _eliminada(uid)


def test_plataforma_sin_conector_se_revoca_y_da_de_baja_de_inmediato(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    manual = fabricas.crear_plataforma(escena['area'], 'Sin conector',
                                       integration_type=TIPO_CONECTOR)
    fabricas.crear_acceso(escena['usuario'], manual)
    uid = escena['usuario'].id

    r = eliminar(cliente_como(escena['super']), uid)

    assert r.status_code == 200 and r.get_json()['eliminado'] is True
    assert _eliminada(uid)


def test_admin_de_area_solo_elimina_en_su_alcance(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    cliente = cliente_como(escena['admin'])

    ajeno = eliminar(cliente, escena['ajeno'].id, codigo='ABCDEF')
    assert ajeno.status_code == 404
    emitido = cliente.post(f"/api/v1/users/{escena['ajeno'].id}/confirmacion-borrado")
    assert emitido.status_code == 404

    propio = eliminar(cliente, escena['usuario'].id)
    assert propio.status_code == 202


def test_no_se_borra_a_si_mismo_ni_a_la_cuenta_maestra(
        llaves_foraneas, escena, cliente_como):  # noqa: F811
    from app.modules.users.roles import RESERVED_NAMES
    cliente = cliente_como(escena['super'])
    propio = escena['super'].id
    assert cliente.post(
        f'/api/v1/users/{propio}/confirmacion-borrado').status_code == 409
    assert cliente.delete(f'/api/v1/users/{propio}').status_code == 409
    maestra = fabricas.crear_usuario(email=sorted(RESERVED_NAMES)[0])
    assert cliente.delete(f'/api/v1/users/{maestra.id}').status_code == 403


def test_solicitudes_pendientes_se_rechazan_por_el_sistema(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    from app.modules.access_requests.models import PlatformAccessRequest
    solicitud = PlatformAccessRequest(
        user_id=escena['usuario'].id, platform_id=escena['plataforma'].id,
        level='usuario', status='pendiente', slot_pendiente=1)
    db.session.add(solicitud)
    db.session.commit()
    sid, uid = solicitud.id, escena['usuario'].id

    r = eliminar(cliente_como(escena['super']), uid)

    assert r.status_code == 200
    db.session.expire_all()
    cerrada = db.session.get(PlatformAccessRequest, sid)
    assert cerrada.status == 'rechazada' and cerrada.decided_by is None
    assert cerrada.rejection_reason == 'La cuenta fue eliminada.'
    assert _eliminada(uid)


def test_la_cuenta_eliminada_no_aparece_no_entra_y_se_puede_dar_de_alta_otra_vez(
        llaves_foraneas, escena, cliente_como, cola_falsa,  # noqa: F811
        proveedor_simulado):
    from app.modules.access_requests.serializacion import solicitud as serializar
    from app.modules.access_requests.models import PlatformAccessRequest
    db.session.add(PlatformAccessRequest(
        user_id=escena['usuario'].id, platform_id=escena['plataforma'].id,
        level='usuario', status='aprobada'))
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    db.session.commit()
    uid = escena['usuario'].id
    super_ = cliente_como(escena['super'])
    eliminar(super_, uid)
    cola_falsa.procesar()
    assert _eliminada(uid)

    # No aparece en el listado ni se puede administrar por id.
    ids = [u['id'] for u in super_.get('/api/v1/users').get_json()]
    assert uid not in ids
    assert super_.put(f'/api/v1/users/{uid}', json={'is_active': True}
                      ).status_code == 404
    assert super_.delete(f'/api/v1/users/{uid}').status_code == 404
    # No puede entrar: su sesión ya no vale y no tiene credenciales.
    from flask import current_app
    assert current_app.login_manager._user_callback(str(uid)) is None
    assert _cuenta(uid).password_hash is None and _cuenta(uid).oidc_sub is None
    # El historial conserva su correo original.
    registro = PlatformAccessRequest.query.filter_by(user_id=uid).one()
    assert serializar(registro)['requester']['email'] == 'ana@pruebas.local'
    # El correo queda libre para un alta nueva.
    nueva = super_.post('/api/v1/users', json={
        'email': 'ana@pruebas.local', 'role': 'usuario', 'area_ids': [escena['area'].id]})
    assert nueva.status_code in (200, 201), nueva.get_data(as_text=True)


def test_admin_de_area_no_da_de_baja_cuentas_con_accesos_de_otras_areas(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    """Auditoría de seguridad: la baja revoca como el sistema; no puede saltarse
    el alcance del admin de área."""
    otra = fabricas.crear_plataforma(escena['otra'], 'CRM',
                                     integration_type=TIPO_CONECTOR)
    escena['usuario'].areas.append(escena['otra'])
    fabricas.crear_acceso(escena['usuario'], otra)
    db.session.commit()
    uid = escena['usuario'].id
    cliente = cliente_como(escena['admin'])

    assert cliente.post(f'/api/v1/users/{uid}/confirmacion-borrado'
                        ).status_code == 404
    assert cliente.delete(f'/api/v1/users/{uid}',
                          json={'codigo': 'ABCDEF'}).status_code == 404
    db.session.expire_all()
    assert db.session.query(PlatformAccessGrant).filter_by(
        user_id=uid, platform_id=otra.id).one().status == 'activo'
    assert _cuenta(uid).deleted_at is None


def test_una_baja_repetida_no_da_500_ni_pisa_el_correo_original(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    from app.modules.users.baja import BajaRechazada, iniciar_baja
    import pytest
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'],
                          estado='revocado')
    uid = escena['usuario'].id
    assert eliminar(cliente_como(escena['super']), uid).status_code == 200
    cuenta = _cuenta(uid)
    with pytest.raises(BajaRechazada):
        iniciar_baja(cuenta)
    assert _cuenta(uid).deleted_email == 'ana@pruebas.local'


def test_endpoints_de_superadmin_dan_404_con_cuenta_eliminada(
        llaves_foraneas, escena, cliente_como, cola_falsa):  # noqa: F811
    fabricas.crear_acceso(escena['admin'], escena['plataforma'],
                          estado='revocado')
    aid = escena['admin'].id
    super_ = cliente_como(escena['super'])
    assert eliminar(super_, aid).status_code == 200
    assert super_.put(f'/api/v1/users/{aid}/managed-areas',
                      json={'area_ids': [escena['area'].id]}).status_code == 404
    assert super_.post(f'/api/v1/users/{aid}/rotar-contrasena').status_code == 404
