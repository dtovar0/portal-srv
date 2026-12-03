"""Baja de una cuenta (FNC-241; antes FNC-234 la bloqueaba).

Flujo de `DELETE /users/<id>` (tras validar alcance y, si hay historial, el
código de confirmación):
1. Se bloquea la fila de la cuenta (varias revocaciones terminan a la vez).
2. Las solicitudes pendientes se rechazan por el sistema (patrón de FNC-235) y
   los accesos que ocupan una plataforma se revocan con el mecanismo de accesos
   (`services.revocar`, como FNC-152 y FNC-235), como el sistema y con el motivo
   `MOTIVO_CUENTA_ELIMINADA`: sacan a la cuenta de los grupos LDAP y los
   conectores borran sus cuentas externas.
3. Sin revocaciones en curso se da de baja de inmediato (`200`); con
   revocaciones la cuenta queda inactiva y «eliminación pendiente» (`202`).
4. Al terminar la última revocación, `access.manejadores` llama a
   `completar_baja` y la baja se aplica en esa misma transacción. Si una
   revocación u otorgamiento falla definitivamente, la cuenta NO se da de baja
   y `users.eliminacion_error` guarda el motivo.

Dos clases de baja:
- Con historial (algún acceso, de cualquier estado, o alguna solicitud): baja
  LÓGICA (`marcar_eliminada`). La fila se conserva con `deleted_at`; `email`
  pasa a `eliminada-<id>@eliminada.invalid` (no choca con la restricción única
  y deja libre el correo para un alta nueva) y el original queda en
  `deleted_email`, que el historial muestra (`User.email_mostrado`). Se quitan
  contraseña, vínculo OIDC, áreas, plataformas, favoritos y áreas
  administradas; se borran sus notificaciones, lecturas, entrega de
  credenciales y códigos de confirmación (no son historial de accesos). Accesos,
  solicitudes y auditoría se conservan intactos. Desaparece de los listados
  (`authz.scoped_users`), no se administra (`can_manage_user`) y su sesión se
  cierra (`user_loader`).
- Sin historial: borrado FÍSICO (`borrar_cuenta`), con las mismas
  notificaciones y entrega borradas. Las columnas de actor (`granted_by`,
  `revoked_by`, `decided_by`) y `provisioning_jobs.user_id` de lo que apuntaba a
  ella quedan en NULL; la auditoría, por la base (SEC-AUD-03).
- El directorio LDAP no se toca (ya no se tocaba): la cuenta externa la retiran
  la revocación y los conectores; la entrada de la persona sigue allí.
"""
from sqlalchemy.exc import IntegrityError

from app import db
from app.authz import is_admin, managed_area_ids
from app.modules.api.helpers import NO_ENCONTRADO
from app.modules.access import services
from app.modules.access.models import PlatformAccessGrant
from app.modules.access.tipos import (ESTADO_ACTIVO, ESTADO_EN_PROCESO,
                                      ESTADO_FALLIDO,
                                      ESTADO_FALLO_REVOCACION,
                                      ESTADO_REVOCANDO, ESTADOS_OCUPANTES)
from app.modules.access_requests.approvals import cerrar_por_sistema
from app.modules.access_requests.models import PlatformAccessRequest
from app.modules.access_requests.tipos import ESTADO_PENDIENTE
from app.modules.audit.services import add_audit_log
from app.modules.auth.models import User
from app.modules.core.models import Platform
from app.modules.notifications.models import InAppNotification, NotificationRead
from app.modules.provisioning.models import ProvisioningJob
from app.modules.provisioning.reloj import ahora
from app.modules.users.models import ConfirmacionBaja, EntregaCredenciales

MOTIVO_CUENTA_ELIMINADA = 'cuenta_eliminada'
# `rejection_reason` de la solicitud pendiente que cierra la baja.
MOTIVO_SOLICITUD_CERRADA = 'La cuenta fue eliminada.'
# Correo de la fila eliminada: no choca con la restricción única (lleva el id) y
# `.invalid` nunca se entrega (RFC 2606); cabe en `users.email` (120).
CORREO_ELIMINADA = 'eliminada-{id}@eliminada.invalid'
LARGO_ERROR = 255

REVOCACION_FALLIDA = (
    'Hay una revocación de acceso fallida: reintenta el trabajo en Ejecuciones '
    'y la cuenta se eliminará al terminar.', 409, 'revocacion_fallida')
ACCESO_FALLIDO = (
    'Hay un acceso fallido sin resolver: reintenta o resuélvelo en Ejecuciones '
    'antes de eliminar la cuenta.', 409, 'acceso_fallido')
DEPENDENCIAS = (
    'Otros datos dependen de la cuenta y no se pudo eliminar.', 409,
    'conflicto_de_datos')


class BajaRechazada(Exception):
    """La baja no puede avanzar; `respuesta` = `(mensaje, http, codigo)`."""

    def __init__(self, respuesta):
        super().__init__(respuesta[0])
        self.respuesta = respuesta


def resumen(user_id):
    """Lo que la baja revoca: `{accesos_activos}` (los que ocupan una
    plataforma). El historial se conserva y no se cuenta."""
    activos = PlatformAccessGrant.query.filter(
        PlatformAccessGrant.user_id == user_id,
        PlatformAccessGrant.status.in_(ESTADOS_OCUPANTES)).count()
    return {'accesos_activos': activos}


def fuera_de_las_areas(user_id, actor):
    """True si un admin de área no puede dar de baja la cuenta porque tiene
    accesos (de cualquier estado) o solicitudes en plataformas de áreas que no
    administra: la baja revoca como el sistema y no debe saltarse su alcance
    (auditoría de seguridad de FNC-241). El superadmin no tiene límite."""
    if is_admin(actor):
        return False
    propias = set(managed_area_ids(actor))
    for modelo in (PlatformAccessGrant, PlatformAccessRequest):
        ajenas = (db.session.query(modelo.id)
                  .join(Platform, Platform.id == modelo.platform_id)
                  .filter(modelo.user_id == user_id,
                          ~Platform.area_id.in_(propias) if propias
                          else db.true()))
        if db.session.query(ajenas.exists()).scalar():
            return True
    return False


def tiene_historial(user_id):
    """True si la cuenta tiene accesos (de cualquier estado) o solicitudes:
    se da de baja de forma lógica y pide el código de confirmación."""
    for modelo in (PlatformAccessGrant, PlatformAccessRequest):
        consulta = db.session.query(modelo.id).filter(modelo.user_id == user_id)
        if db.session.query(consulta.exists()).scalar():
            return True
    return False


def _bloquear(user_id):
    return (User.query.filter_by(id=user_id).with_for_update()
            .populate_existing().first())


def _accesos(user_id, *estados):
    consulta = PlatformAccessGrant.query.filter(
        PlatformAccessGrant.user_id == user_id)
    if estados:
        consulta = consulta.filter(PlatformAccessGrant.status.in_(estados))
    return consulta.all()


def _en_curso(user_id):
    """Accesos que aún deben terminar: `revocando` y `en_proceso`."""
    return PlatformAccessGrant.query.filter(
        PlatformAccessGrant.user_id == user_id,
        PlatformAccessGrant.status.in_((ESTADO_REVOCANDO,
                                        ESTADO_EN_PROCESO))).count()


def iniciar_baja(cuenta):
    """Revoca lo que ocupa plataformas y borra o deja pendiente la cuenta.

    Devuelve el número de revocaciones en curso (0 = ya se borró). Sin commit.
    Lanza `BajaRechazada` si un acceso fallido impide avanzar.
    """
    cuenta = _bloquear(cuenta.id)
    if cuenta is None or cuenta.deleted_at is not None:
        raise BajaRechazada(NO_ENCONTRADO)  # otra baja se adelantó
    if _accesos(cuenta.id, ESTADO_FALLO_REVOCACION):
        raise BajaRechazada(REVOCACION_FALLIDA)
    for acceso in _accesos(cuenta.id, ESTADO_FALLIDO):
        if not services.registro_manual(acceso.platform):
            raise BajaRechazada(ACCESO_FALLIDO)
    for acceso in _accesos(cuenta.id, *ESTADOS_OCUPANTES):
        manual = services.registro_manual(acceso.platform)
        if acceso.status == ESTADO_EN_PROCESO and not manual:
            continue  # su trabajo `otorgar` decide; se revoca al confirmarse
        services.revocar(acceso, actor=None, motivo=MOTIVO_CUENTA_ELIMINADA,
                         manual=manual)
    for solicitud in PlatformAccessRequest.query.filter_by(
            user_id=cuenta.id, status=ESTADO_PENDIENTE).all():
        cerrar_por_sistema(solicitud, MOTIVO_SOLICITUD_CERRADA)
    pendientes = _en_curso(cuenta.id)
    if pendientes == 0:
        _aplicar_baja(cuenta)
        return 0
    cuenta.is_active = False
    cuenta.eliminacion_solicitada_at = ahora()
    cuenta.eliminacion_error = None
    return pendientes


def revocar_si_en_baja(acceso):
    """Un acceso recién confirmado (`activo`) de una cuenta en baja se revoca
    de inmediato (cubre los `en_proceso` que `iniciar_baja` dejó a su trabajo
    `otorgar`)."""
    cuenta = db.session.get(User, acceso.user_id)
    if (cuenta is None or cuenta.eliminacion_solicitada_at is None
            or acceso.status != ESTADO_ACTIVO):
        return
    services.revocar(acceso, actor=None, motivo=MOTIVO_CUENTA_ELIMINADA,
                     manual=services.registro_manual(acceso.platform))


def completar_baja(user_id, exito=True, acceso=None):
    """Lo llama el resultado de un trabajo de accesos (sin commit).

    - Cuenta que no está en baja: no hace nada.
    - Con un fallo (`exito=False`): anota el motivo y no borra.
    - Sin accesos `revocando`, `en_proceso` ni fallidos: borra la cuenta.
    """
    if user_id is None:
        return False
    cuenta = db.session.get(User, user_id)
    if cuenta is None or cuenta.eliminacion_solicitada_at is None:
        return False  # sin baja en curso no se bloquea la fila
    cuenta = _bloquear(user_id)
    if cuenta is None or cuenta.eliminacion_solicitada_at is None:
        return False
    if not exito:
        plataforma = (db.session.get(Platform, acceso.platform_id)
                      if acceso is not None else None)
        donde = f' en {plataforma.name}' if plataforma else ''
        cuenta.eliminacion_error = (
            f'No se pudo revocar el acceso{donde}; reintenta el trabajo en '
            'Ejecuciones y la cuenta se eliminará al terminar.'
            if acceso is not None and acceso.status == ESTADO_FALLO_REVOCACION
            else f'No se pudo otorgar el acceso{donde}; resuélvelo en '
                 'Ejecuciones para poder eliminar la cuenta.')[:LARGO_ERROR]
        return False
    if _en_curso(cuenta.id) or _accesos(cuenta.id, ESTADO_FALLO_REVOCACION,
                                        ESTADO_FALLIDO):
        return False
    cuenta.eliminacion_error = None
    try:
        with db.session.begin_nested():  # un fallo no revierte el resultado del trabajo
            _aplicar_baja(cuenta, como_sistema=True)
    except IntegrityError:
        db.session.expire_all()
        cuenta = _bloquear(user_id)
        cuenta.eliminacion_error = DEPENDENCIAS[0]
        return False
    return True


def _aplicar_baja(cuenta, como_sistema=False):
    if tiene_historial(cuenta.id):
        marcar_eliminada(cuenta, como_sistema)
    else:
        borrar_cuenta(cuenta, como_sistema)


def _borrar_datos_propios(cuenta):
    """Notificaciones, lecturas, entrega de credenciales y códigos: no son
    historial de accesos."""
    uid = cuenta.id
    db.session.flush()  # lo pendiente del resultado del trabajo, antes de borrar
    for modelo in (NotificationRead, InAppNotification, EntregaCredenciales):
        modelo.query.filter_by(user_id=uid).delete()
    db.session.expire(cuenta, ['credential_delivery'])
    ConfirmacionBaja.query.filter(
        (ConfirmacionBaja.target_id == uid)
        | (ConfirmacionBaja.actor_id == uid)).delete()


def _auditar(email, detalle, como_sistema, target_user_id=None):
    add_audit_log(f'ELIMINAR USUARIO: {email}', module='Usuarios', target=email,
                  status='warning', detail=detalle, as_system=como_sistema,
                  target_user_id=target_user_id, commit=False)


def marcar_eliminada(cuenta, como_sistema=False):
    """Baja lógica: conserva la fila y su historial (ver el módulo). Sin commit."""
    original = cuenta.email
    _borrar_datos_propios(cuenta)
    cuenta.deleted_email = original
    cuenta.email = CORREO_ELIMINADA.format(id=cuenta.id)
    cuenta.deleted_at = ahora()
    cuenta.is_active = False
    cuenta.password_hash = None
    cuenta.oidc_sub = None
    cuenta.eliminacion_solicitada_at = None
    cuenta.eliminacion_error = None
    cuenta.areas, cuenta.platforms = [], []
    cuenta.favorites, cuenta.managed_areas = [], []
    db.session.flush()
    _auditar(original, 'Baja lógica: se conserva el historial.', como_sistema,
             cuenta.id)


def borrar_cuenta(cuenta, como_sistema=False):
    """Borrado físico de una cuenta sin historial, sin `commit` (ver el módulo)."""
    uid, email = cuenta.id, cuenta.email
    _borrar_datos_propios(cuenta)
    PlatformAccessRequest.query.filter_by(decided_by=uid).update(
        {'decided_by': None})
    for columna in ('granted_by', 'revoked_by'):
        PlatformAccessGrant.query.filter(
            getattr(PlatformAccessGrant, columna) == uid).update(
            {columna: None})
    ProvisioningJob.query.filter_by(user_id=uid).update({'user_id': None})
    db.session.delete(cuenta)
    db.session.flush()
    _auditar(email, None, como_sistema)
