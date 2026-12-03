"""API v1 de áreas: alta, edición y baja (FNC-045).

Contrato: `docs/contratos/areas-y-roles.md`; matriz: Anexo A de
`docs/seguridad/LINEAMIENTOS.md`.

- Alta: superadmin o admin de área; el admin queda en `area_admins` del área
  nueva en la misma transacción.
- Edición y baja: admin (sus áreas) o superadmin; área ajena o inexistente
  → 404 (SEC-AUTHZ-03/04).
- Cada escritura audita en la misma transacción (SEC-AUD-06).

`PUT /areas/<id>/users` (FNC-029, movido de `api/crud.py`) asigna los
usuarios del área.
"""

import logging

from flask import Blueprint, jsonify
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app import db
from app.authz import (any_admin_required, area_admin_required, can_manage_area,
                       is_admin, is_area_admin, scoped_users)
from app.modules.api.helpers import (AREA_DUPLICADA, AREA_SIN_ADMIN, CUERPO_INVALIDO,
                                     NO_ENCONTRADO, SOLO_SUPERADMIN_SOLO_ADMIN,
                                     error_response, is_id_list, leer_cuerpo,
                                     validation_error)
from app.modules.access.area_solo_admin import cerrar_para_no_admins
from app.modules.areas import validacion
from app.modules.areas.baja import conflicto_de_baja, desligar_auditoria
from app.modules.audit.events import Evento
from app.modules.audit.services import add_audit_log
from app.modules.auth.models import User
from app.modules.core.models import Area
from app.modules.notifications.desactivacion import (
    ESTADO_INACTIVO, esta_activa, notificar_plataformas_desactivadas)
from app.modules.platforms import traslado_grupos

logger = logging.getLogger(__name__)

areas_api_bp = Blueprint('api_areas', __name__, url_prefix='/api/v1')

MODULO_AUDITORIA = 'Áreas'


def _entrada(es_alta, area=None):
    """(valores, None) con la entrada válida, o (None, respuesta de error)."""
    datos, error = leer_cuerpo(validacion.CAMPOS_PERMITIDOS)
    if error is not None:
        return None, error
    if area is not None:
        # Reenviar el valor que ya tiene no es un cambio: el formulario manda
        # todos los campos y un área heredada puede no cumplir el formato.
        datos = {k: v for k, v in datos.items() if getattr(area, k) != v}
    valores, errores = validacion.validar(datos, es_alta)
    if errores:
        return None, validation_error(errores)
    nombre = valores.get('name')
    if nombre and validacion.nombre_duplicado(
            nombre, excepto_id=area.id if area is not None else None):
        return None, error_response(*AREA_DUPLICADA)
    return valores, None


def _area_gestionable(area_id):
    """El área si quien llama la administra; si no, None (→ 404)."""
    area = db.session.get(Area, area_id)
    if area is None or not can_manage_area(area.id):
        return None
    return area


def _guardar():
    """Confirma la transacción; None si se guardó o la respuesta de error.

    Si otra petición ganó la carrera por el mismo nombre, la restricción
    única de `areas.name` falla: se deshace todo y se responde 409.
    """
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response(*AREA_DUPLICADA)
    return None


def _auditar(evento, area, status='success', area_id=None, antes=None,
             despues=None, detalle=None):
    add_audit_log(evento, status=status, module=MODULO_AUDITORIA,
                  target=area.name, area_id=area_id, before=antes,
                  after=despues, detail=detalle, commit=False)


@areas_api_bp.route('/areas', methods=['POST'])
@login_required
@any_admin_required
def create_area():
    """Alta de un área; el admin de área queda como su administrador."""
    valores, error = _entrada(es_alta=True)
    if error:
        return error
    # FNC-235: solo el superadmin puede dejar un área «solo administradores».
    if valores.get('solo_admin') and not is_admin():
        return error_response(*SOLO_SUPERADMIN_SOLO_ADMIN)

    area = Area(
        name=valores['name'],
        description=valores.get('description'),
        icon=valores.get('icon', validacion.ICONO_POR_OMISION),
        color=valores.get('color', validacion.COLOR_POR_OMISION),
        status=valores.get('status', validacion.ESTADO_POR_OMISION),
        solo_admin=valores.get('solo_admin', False),
    )
    # FNC-220: un área activa necesita admin; el admin de área que la crea
    # lo es desde el alta.
    if area.status != ESTADO_INACTIVO and not is_area_admin():
        return error_response(*AREA_SIN_ADMIN)
    db.session.add(area)
    if is_area_admin():
        current_user.managed_areas.append(area)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return error_response(*AREA_DUPLICADA)
    _auditar(Evento.AREA_CREADA, area, area_id=area.id,
             despues=area.to_dict())
    error = _guardar()
    if error:
        return error
    return jsonify({'status': 'success', 'area': area.to_dict()}), 201


@areas_api_bp.route('/areas/<int:area_id>', methods=['PUT'])
@login_required
@any_admin_required
def update_area(area_id):
    area = _area_gestionable(area_id)
    if area is None:
        return error_response(*NO_ENCONTRADO)
    # Bloquea la fila del área: el otorgamiento concurrente la relee (FNC-235).
    db.session.query(Area).filter_by(id=area.id).with_for_update().first()
    valores, error = _entrada(es_alta=False, area=area)
    if error:
        return error

    if not valores:
        return jsonify({'status': 'success', 'area': area.to_dict()})
    # FNC-235: el interruptor «solo administradores» es del superadmin.
    if 'solo_admin' in valores and not is_admin():
        return error_response(*SOLO_SUPERADMIN_SOLO_ADMIN)
    # FNC-220: no se activa un área inactiva sin admin de área.
    if (valores.get('status') == validacion.ESTADO_ACTIVO
            and area.status == ESTADO_INACTIVO and not area.admins):
        return error_response(*AREA_SIN_ADMIN)
    antes = area.to_dict()
    # FNC-210: plataformas que dejan de estar activas si el área se desactiva.
    estaba_activa = area.status != ESTADO_INACTIVO
    afectadas = [p for p in area.platforms if esta_activa(p)]
    for campo, valor in valores.items():
        setattr(area, campo, valor)
    detalle = None
    if valores.get('solo_admin'):
        # Se activó: quien no administra el área pierde accesos y solicitudes.
        accesos, solicitudes = cerrar_para_no_admins(area)
        detalle = (f'Solo administradores activado: {accesos} acceso(s) '
                   f'revocado(s) y {solicitudes} solicitud(es) cerrada(s).')
    _auditar(Evento.AREA_EDITADA, area, area_id=area.id, antes=antes,
             despues=area.to_dict(), detalle=detalle)
    # Área inactiva o reactivada: los grupos de sus plataformas se mueven a la
    # OU de inactivos o regresan (FNC-163; solo si la función está encendida).
    traslados = (traslado_grupos.conciliar(area.platforms)
                 if 'status' in valores else [])
    error = _guardar()
    if error:
        return error
    traslado_grupos.despertar(traslados)
    if estaba_activa and area.status == ESTADO_INACTIVO and afectadas:
        try:  # después del commit; un fallo no rompe la petición
            notificar_plataformas_desactivadas(afectadas, area)
        except Exception:
            logger.exception('Aviso plataforma_desactivada no enviado '
                             '(área %s).', area.id)
    return jsonify({'status': 'success', 'area': area.to_dict()})


@areas_api_bp.route('/areas/<int:area_id>', methods=['DELETE'])
@login_required
@any_admin_required
def delete_area(area_id):
    """Baja de un área (P11): admin de esa área o superadmin."""
    area = _area_gestionable(area_id)
    if area is None:
        return error_response(*NO_ENCONTRADO)
    conflicto = conflicto_de_baja(area, current_user)
    if conflicto:
        return error_response(*conflicto)

    # Sin `area_id`: la fila del área desaparece y la referencia quedaría en
    # NULL; el nombre y el estado previo quedan en `target` y `before`.
    _auditar(Evento.AREA_ELIMINADA, area, status='warning',
             antes=area.to_dict())
    desligar_auditoria(area)
    db.session.delete(area)
    db.session.commit()
    return jsonify({'status': 'success'})


@areas_api_bp.route('/areas/<int:area_id>/users', methods=['PUT'])
@login_required
@area_admin_required('area_id')
def set_area_users(area_id):
    """Define qué usuarios pertenecen al área."""
    area = Area.query.get_or_404(area_id)
    datos, error = leer_cuerpo(None)
    if error is not None:
        return error
    user_ids = datos.get('user_ids') or []
    if not is_id_list(user_ids):
        return error_response(*CUERPO_INVALIDO)

    # Solo usuarios dentro del alcance de quien administra.
    allowed = {u.id for u in scoped_users().all()}
    rejected = [i for i in user_ids if i not in allowed]
    if rejected:
        return error_response('Hay usuarios fuera de tu alcance.', 403)

    current = list(area.area_users or [])
    # Conserva a quien esté fuera del alcance (p. ej. un superadmin).
    keep = [u for u in current if u.id not in allowed]
    area.area_users = keep + User.query.filter(User.id.in_(user_ids)).all()
    # Quien sale del área pierde sus accesos en las plataformas del área (FNC-152).
    from app.modules.access.salida_de_area import revocar_por_salida
    nuevos = {u.id for u in area.area_users}
    for saliente in (u for u in current if u.id not in nuevos):
        revocar_por_salida(saliente.id, [area.id])
    db.session.commit()
    add_audit_log(f"ACTUALIZAR USUARIOS DE ÁREA: {area.name}", module='Áreas',
                  target=area.name, status='success')
    return jsonify({'status': 'success',
                    'user_ids': [u.id for u in area.area_users]})
