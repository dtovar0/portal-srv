"""Al activar «solo administradores» en un área se cierran los accesos y las
solicitudes de quien ya no puede verla (FNC-235).

- Alcanza a las cuentas que no son superadmin ni admin de esa área.
- Accesos: reutiliza `salida_de_area.revocar_por_salida` (FNC-152) con el
  motivo `area_solo_admin`; revoca como el sistema y en la misma transacción.
- Solicitudes `pendiente` en las plataformas del área: pasan a `rechazada` por
  el sistema (`approvals.cerrar_por_sistema`) con el mismo motivo.
- Sin `commit`: lo confirma quien llama (`PUT /areas/<id>`).
- Desactivar el interruptor no restaura nada.
"""
from app.modules.access import services
from app.modules.access.models import PlatformAccessGrant
from app.modules.access.salida_de_area import revocar_por_salida
from app.modules.access.tipos import ESTADO_ACTIVO, ESTADOS_OCUPANTES
from app.modules.access_requests.approvals import cerrar_por_sistema
from app.modules.access_requests.models import PlatformAccessRequest
from app.modules.access_requests.tipos import ESTADO_PENDIENTE
from app.modules.areas.visibilidad import no_admin
from app.modules.auth.models import User
from app.modules.core.models import Platform

MOTIVO_AREA_SOLO_ADMIN = 'area_solo_admin'
# `rejection_reason` de la solicitud cerrada (lo lee quien la hizo).
MOTIVO_SOLICITUD_CERRADA = 'El área pasó a ser solo para administradores.'


def _cuentas(area, modelo, *filtros):
    """Cuentas con filas de `modelo` en las plataformas de `area`."""
    ids = (modelo.query.with_entities(modelo.user_id)
           .join(Platform, Platform.id == modelo.platform_id)
           .filter(Platform.area_id == area.id, *filtros).distinct().all())
    return User.query.filter(User.id.in_([i for (i,) in ids])).all() if ids else []


def revocar_si_quedo_oculto(acceso):
    """Un acceso recién confirmado (`activo`) en un área «solo admin» de una
    cuenta que no la administra se revoca de inmediato (cubre los `en_proceso`
    que `revocar_por_salida` deja a su trabajo `otorgar`)."""
    area = acceso.platform.area
    if (acceso.status == ESTADO_ACTIVO and area is not None and area.solo_admin
            and no_admin(acceso.user, area)):
        services.revocar(acceso, actor=None, motivo=MOTIVO_AREA_SOLO_ADMIN,
                         manual=services.registro_manual(acceso.platform))


def cerrar_para_no_admins(area):
    """Revoca los accesos y cierra las solicitudes pendientes de las cuentas
    que no administran `area`; devuelve `(accesos, solicitudes)` cerrados."""
    accesos = 0
    for cuenta in _cuentas(area, PlatformAccessGrant,
                           PlatformAccessGrant.status.in_(ESTADOS_OCUPANTES)):
        if no_admin(cuenta, area):
            accesos += revocar_por_salida(cuenta.id, [area.id],
                                          motivo=MOTIVO_AREA_SOLO_ADMIN)
    solicitudes = 0
    pendientes = (PlatformAccessRequest.query
                  .join(Platform, Platform.id == PlatformAccessRequest.platform_id)
                  .filter(Platform.area_id == area.id,
                          PlatformAccessRequest.status == ESTADO_PENDIENTE)
                  .all())
    for solicitud in pendientes:
        if no_admin(solicitud.requester, area) and cerrar_por_sistema(
                solicitud, MOTIVO_SOLICITUD_CERRADA):
            solicitudes += 1
    return accesos, solicitudes
