"""Áreas «solo administradores» (FNC-235): visibilidad, solicitudes,
revocación al activar y quién cambia el interruptor."""
import pytest

from app import db
from app.authz import ROLE_AREA_ADMIN
from app.modules.access.area_solo_admin import (MOTIVO_AREA_SOLO_ADMIN,
                                                MOTIVO_SOLICITUD_CERRADA)
from app.modules.access.tipos import ESTADO_ACTIVO, ESTADO_REVOCANDO
from app.modules.access_requests.models import PlatformAccessRequest
from app.modules.access_requests.tipos import (ESTADO_PENDIENTE,
                                               ESTADO_RECHAZADA)
from app.modules.audit.events import Evento
from app.modules.audit.models import AuditLog
from tests import fabricas
from tests.access.conftest import recargar

A = '/api/v1'


def _activar(escena, valor=True):
    escena['area'].solo_admin = valor
    db.session.commit()


def _ids(respuesta, clave='id'):
    return {fila[clave] for fila in respuesta.get_json()}


def _pendiente(usuario, plataforma):
    solicitud = PlatformAccessRequest(
        user_id=usuario.id, platform_id=plataforma.id, level='usuario',
        status=ESTADO_PENDIENTE)
    solicitud.sincronizar_slot()
    db.session.add(solicitud)
    db.session.commit()
    return solicitud


# --- Visibilidad ----------------------------------------------------------

def test_sin_el_interruptor_todo_se_ve_como_antes(escena, cliente_como):
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    cliente = cliente_como(escena['usuario'])

    assert escena['area'].id in _ids(cliente.get(f'{A}/areas'))
    assert escena['plataforma'].id in _ids(cliente.get(f'{A}/platforms'))
    assert 'Contabilidad' in str(
        cliente.get(f'{A}/access-requests/catalog').get_json())


def test_usuario_no_ve_el_area_ni_sus_plataformas(escena, cliente_como):
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    _activar(escena)
    cliente = cliente_como(escena['usuario'])

    assert escena['area'].id not in _ids(cliente.get(f'{A}/areas'))
    assert escena['plataforma'].id not in _ids(cliente.get(f'{A}/platforms'))
    assert cliente.get(f'{A}/favorites').get_json() == []
    assert cliente.post(
        f"{A}/platforms/{escena['plataforma'].id}/visit").status_code == 404
    assert cliente.post(
        f"{A}/platforms/{escena['plataforma'].id}/favorite").status_code == 404


def test_usuario_no_la_ve_en_el_catalogo(escena, cliente_como):
    _activar(escena)

    respuesta = cliente_como(escena['usuario']).get(
        f'{A}/access-requests/catalog')

    assert respuesta.status_code == 200
    assert 'Contabilidad' not in str(respuesta.get_json())


def test_usuario_no_la_ve_en_el_perfil(escena, cliente_como):
    _activar(escena)

    cuerpo = cliente_como(escena['usuario']).get(f'{A}/me').get_json()

    assert cuerpo['areas'] == []


@pytest.mark.parametrize('quien', ['super', 'admin', 'admin2'])
def test_superadmin_y_admins_del_area_la_ven(escena, cliente_como, quien):
    _activar(escena)
    cliente = cliente_como(escena[quien])

    assert escena['area'].id in _ids(cliente.get(f'{A}/areas'))
    assert escena['plataforma'].id in _ids(cliente.get(f'{A}/platforms'))


def test_admin_de_otra_area_no_la_ve(escena, cliente_como):
    _activar(escena)
    cliente = cliente_como(escena['admin_otra'])

    assert escena['area'].id not in _ids(cliente.get(f'{A}/areas'))
    assert escena['plataforma'].id not in _ids(cliente.get(f'{A}/platforms'))


def test_admin_de_otra_area_que_pertenece_a_ella_tampoco(escena, cliente_como):
    """Pertenecer al área no basta: hay que administrarla."""
    miembro = fabricas.crear_usuario(
        ROLE_AREA_ADMIN, areas=[escena['area']],
        areas_administradas=[escena['otra']])
    _activar(escena)

    assert escena['area'].id not in _ids(
        cliente_como(miembro).get(f'{A}/areas'))


def test_el_resumen_del_panel_no_cuenta_el_area_oculta(escena, cliente_como):
    _activar(escena)
    cuerpo = cliente_como(escena['admin_otra']).get(f'{A}/stats').get_json()

    assert cuerpo['areas'] == 1 and cuerpo['platforms'] == 0  # solo Ventas, sin plataformas


def test_el_resumen_del_panel_del_superadmin_cuenta_todo(escena, cliente_como):
    _activar(escena)

    cuerpo = cliente_como(escena['super']).get(f'{A}/stats').get_json()

    assert cuerpo['areas'] == 2 and cuerpo['platforms'] == 1


# --- Solicitudes ----------------------------------------------------------

def test_no_puede_solicitar_acceso_a_una_plataforma_oculta(escena, cliente_como):
    _activar(escena)

    respuesta = cliente_como(escena['usuario']).post(
        f'{A}/access-requests',
        json={'platform_id': escena['plataforma'].id, 'level': 'usuario'})

    assert respuesta.status_code == 404
    assert PlatformAccessRequest.query.count() == 0


# --- Activar el interruptor -----------------------------------------------

def test_al_activar_se_revocan_los_accesos_de_los_no_admin(
        escena, cliente_como, cola_falsa):
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    de_otra = fabricas.crear_acceso(
        escena['usuario'], fabricas.crear_plataforma(escena['otra'], 'CRM'))

    respuesta = cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    assert respuesta.status_code == 200
    assert respuesta.get_json()['area']['solo_admin'] is True
    revocado = recargar(acceso.id)
    assert revocado.status == ESTADO_REVOCANDO
    assert revocado.revoke_reason == MOTIVO_AREA_SOLO_ADMIN
    assert recargar(de_otra.id).status == ESTADO_ACTIVO


def test_al_activar_los_admins_del_area_conservan_sus_accesos(
        escena, cliente_como, cola_falsa):
    del_admin = fabricas.crear_acceso(escena['admin2'], escena['plataforma'])

    cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    assert recargar(del_admin.id).status == ESTADO_ACTIVO


def test_al_activar_se_cierran_las_solicitudes_pendientes(
        escena, cliente_como, cola_falsa):
    solicitud = _pendiente(escena['usuario'], escena['plataforma'])
    de_otra = _pendiente(escena['ajeno'], fabricas.crear_plataforma(
        escena['otra'], 'CRM'))

    cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    db.session.expire_all()
    cerrada = db.session.get(PlatformAccessRequest, solicitud.id)
    assert cerrada.status == ESTADO_RECHAZADA
    assert cerrada.rejection_reason == MOTIVO_SOLICITUD_CERRADA
    assert cerrada.decided_by is None and cerrada.slot_pendiente is None
    assert db.session.get(PlatformAccessRequest,
                          de_otra.id).status == ESTADO_PENDIENTE
    registro = AuditLog.query.filter_by(
        action=Evento.SOLICITUD_RECHAZADA.value).one()
    assert registro.user == 'sistema'


def test_desactivar_no_restaura_nada(escena, cliente_como, cola_falsa):
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    cliente = cliente_como(escena['super'])
    cliente.put(f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    respuesta = cliente.put(f"{A}/areas/{escena['area'].id}",
                            json={'solo_admin': False})

    assert respuesta.status_code == 200
    assert respuesta.get_json()['area']['solo_admin'] is False
    assert recargar(acceso.id).status == ESTADO_REVOCANDO
    assert escena['area'].id in _ids(
        cliente_como(escena['usuario']).get(f'{A}/areas'))


def test_la_activacion_se_audita_con_los_conteos(escena, cliente_como, cola_falsa):
    fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    _pendiente(escena['ajeno'], escena['plataforma'])

    cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    registro = AuditLog.query.filter_by(
        action=Evento.AREA_EDITADA.value).one()
    assert '1 acceso(s)' in registro.detail and '1 solicitud(es)' in registro.detail


# --- Quién cambia el interruptor ------------------------------------------

def test_admin_de_area_no_puede_cambiar_el_interruptor(
        escena, cliente_como, cola_falsa):
    respuesta = cliente_como(escena['admin']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    assert respuesta.status_code == 403
    assert respuesta.get_json()['code'] == 'solo_superadmin'
    db.session.expire_all()
    assert escena['area'].solo_admin is False


def test_admin_de_area_puede_reenviar_el_valor_sin_cambio(escena, cliente_como):
    respuesta = cliente_como(escena['admin']).put(
        f"{A}/areas/{escena['area'].id}",
        json={'solo_admin': False, 'description': 'Nueva'})

    assert respuesta.status_code == 200


def test_el_valor_debe_ser_booleano(escena, cliente_como):
    respuesta = cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': 'si'})

    assert respuesta.status_code == 422


def test_alta_de_area_solo_admin_por_superadmin(escena, cliente_como):
    respuesta = cliente_como(escena['super']).post(
        f'{A}/areas', json={'name': 'Secreta', 'status': 'Inactivo',
                            'solo_admin': True})

    assert respuesta.status_code == 201
    assert respuesta.get_json()['area']['solo_admin'] is True


def test_alta_de_area_solo_admin_por_admin_de_area_es_403(escena, cliente_como):
    respuesta = cliente_como(escena['admin']).post(
        f'{A}/areas', json={'name': 'Secreta', 'solo_admin': True})

    assert respuesta.status_code == 403


def test_la_lectura_de_areas_expone_el_campo(escena, cliente_como):
    _activar(escena)

    filas = cliente_como(escena['super']).get(f'{A}/areas').get_json()

    por_id = {f['id']: f for f in filas}
    assert por_id[escena['area'].id]['solo_admin'] is True
    assert por_id[escena['otra'].id]['solo_admin'] is False


# --- Caminos que crean accesos --------------------------------------------

def test_no_se_otorga_acceso_directo_a_un_no_admin(escena, cliente_como):
    _activar(escena)

    respuesta = cliente_como(escena['super']).post(
        f"{A}/platforms/{escena['plataforma'].id}/access",
        json={'user_id': escena['usuario'].id, 'level': 'usuario'})

    assert respuesta.status_code == 404


def test_un_acceso_que_se_confirma_tras_activar_se_revoca(
        escena, cliente_como, cola_falsa):
    from app.modules.access.area_solo_admin import revocar_si_quedo_oculto
    acceso = fabricas.crear_acceso(escena['usuario'], escena['plataforma'])
    _activar(escena)

    revocar_si_quedo_oculto(acceso)
    db.session.commit()

    revocado = recargar(acceso.id)
    assert revocado.status == ESTADO_REVOCANDO
    assert revocado.revoke_reason == MOTIVO_AREA_SOLO_ADMIN


def test_un_admin_del_area_conserva_el_acceso_que_se_confirma(
        escena, cola_falsa):
    from app.modules.access.area_solo_admin import revocar_si_quedo_oculto
    acceso = fabricas.crear_acceso(escena['admin2'], escena['plataforma'])
    _activar(escena)

    revocar_si_quedo_oculto(acceso)

    assert recargar(acceso.id).status == ESTADO_ACTIVO


def test_la_lista_de_usuarios_no_revela_el_area_oculta(escena, cliente_como):
    otro = fabricas.crear_usuario(
        'usuario', areas=[escena['area'], escena['otra']])
    _activar(escena)

    filas = cliente_como(escena['admin_otra']).get(f'{A}/users').get_json()

    fila = next(f for f in (filas['items'] if isinstance(filas, dict) else filas)
                if f['id'] == otro.id)
    assert [a['name'] for a in fila['areas']] == ['Ventas']


# --- Dejar de administrar un área «solo admin» -----------------------------

def test_quitar_el_area_administrada_revoca_todo_y_no_falla(
        escena, cliente_como, cola_falsa):
    automatico = fabricas.crear_acceso(escena['admin2'], escena['plataforma'],
                                       nivel='admin', origen='admin_de_area')
    por_solicitud = fabricas.crear_acceso(
        escena['admin2'], fabricas.crear_plataforma(escena['area'], 'Otra'))
    _activar(escena)

    respuesta = cliente_como(escena['super']).put(
        f"{A}/users/{escena['admin2'].id}/managed-areas", json={'area_ids': []})

    assert respuesta.status_code == 200
    assert recargar(automatico.id).status == ESTADO_REVOCANDO
    assert recargar(por_solicitud.id).status in (ESTADO_REVOCANDO, 'revocado')


def test_cambiar_el_rol_a_usuario_en_area_solo_admin_no_falla(
        escena, cliente_como, cola_falsa):
    automatico = fabricas.crear_acceso(escena['admin2'], escena['plataforma'],
                                       nivel='admin', origen='admin_de_area')
    _activar(escena)

    respuesta = cliente_como(escena['super']).put(
        f"{A}/users/{escena['admin2'].id}", json={'role': 'usuario'})

    assert respuesta.status_code == 200
    assert recargar(automatico.id).status == ESTADO_REVOCANDO


# --- Re-auditoría de seguridad ---------------------------------------------

def test_reasignar_areas_no_revela_el_area_oculta_en_la_respuesta(
        escena, cliente_como):
    miembro = fabricas.crear_usuario(
        'usuario', areas=[escena['area']])
    _activar(escena)
    miembro.areas.append(escena['otra'])
    db.session.commit()

    respuesta = cliente_como(escena['admin_otra']).put(
        f"{A}/users/{miembro.id}/areas",
        json={'area_ids': [escena['otra'].id]})

    assert respuesta.status_code == 200
    assert [a['name'] for a in respuesta.get_json()['areas']] == ['Ventas']


def test_un_admin_inactivo_pierde_sus_accesos_al_activar(
        escena, cliente_como, cola_falsa):
    inactivo = fabricas.crear_usuario(
        ROLE_AREA_ADMIN, areas=[escena['area']],
        areas_administradas=[escena['area']], activo=False)
    acceso = fabricas.crear_acceso(inactivo, escena['plataforma'])

    cliente_como(escena['super']).put(
        f"{A}/areas/{escena['area'].id}", json={'solo_admin': True})

    assert recargar(acceso.id).status == ESTADO_REVOCANDO
