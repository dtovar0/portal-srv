"""API v1 de cuentas: áreas administradas (FNC-044) y alta en el directorio
(FNC-064).

- `PUT /api/v1/users/<id>/managed-areas`: solo el superadmin asigna las áreas
  que administra un `admin_area` (contrato `docs/contratos/areas-y-roles.md`).
- `POST /api/v1/users/directory`: superadmin y admins (sus áreas) crean la
  cuenta en OpenLDAP y en el portal con su contraseña inicial (contrato
  `docs/contratos/usuarios-directorio.md` v2); la lógica vive en
  `directory_accounts.py` y la entrega por Send en `entrega_credenciales.py`.
- `GET /api/v1/users/password-policy`: política de la contraseña inicial.
- `POST /api/v1/users/<id>/credentials`: retirado (FNC-161, `410`); la
  contraseña se cambia con `PUT /users/<id>`.
- `POST /api/v1/users/<id>/rotar-contrasena`: el superadmin rota la contraseña
  de una cuenta del directorio y la entrega por Send con código y correo
  (FNC-190, `rotar_contrasena.py`).
- Alta, edición y baja de cuentas y el endpoint retirado de plataformas
  (FNC-029, movidos de `api/crud.py`).
"""

from flask import Blueprint, jsonify
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app import db
from app.authz import (ROLE_AREA_ADMIN, admin_required, any_admin_required,
                       can_manage_user, normalized_role, scoped_areas)
from app.modules.api.helpers import (CAMPO_NO_PERMITIDO, NO_ENCONTRADO,
                                     OPERACION_PROPIA, REEMPLAZO_ASIGNACION,
                                     REEMPLAZO_CONTRASENA,
                                     ROL_NO_ADMIN, ROL_RESERVADO,
                                     campos_prohibidos, endpoint_retirado,
                                     error_response, json_object, leer_cuerpo,
                                     validation_error)
from app.modules.audit.services import add_audit_log
from app.modules.auth.acceso_local import (contrasena_local_permitida,
                                           origen_de_alta)
from app.modules.auth.models import User
from app.modules.core.models import Area
from app.modules.directory.configuracion import directorio_activo
from app.modules.directory.writer import EscritorDirectorio
from app.modules.users.areas_administradas import (CAMPO_AREAS,
                                                   asignar_areas_administradas,
                                                   validar_area_ids)
from app.modules.users.directory_accounts import (CAMPO_CONTRASENA,
                                                  CAMPOS_PERMITIDOS,
                                                  crear_cuenta_directorio,
                                                  validar_alta)
from app.modules.users.grupos_de_rol import sincronizar_grupo_de_rol
from app.modules.access.errores import ErrorDeAcceso
from app.modules.users.baja import (DEPENDENCIAS, BajaRechazada, iniciar_baja,
                                    resumen as resumen_de_baja,
                                    fuera_de_las_areas,
                                    tiene_historial as con_historial)
from app.modules.users.confirmacion_baja import consumir as consumir_codigo
from app.modules.users.confirmacion_baja import emitir
from app.modules.users.politica_contrasena import cargar_politica
from app.modules.users.restablecer_contrasena import (
    aplicar_cambio, es_cuenta_del_directorio, validar_cambio)
from app.modules.users.rol_en_directorio import (mover_grupo_de_rol,
                                                  revertir_grupo_de_rol)
from app.modules.users.roles import (CAMPOS_NO_PERMITIDOS, RESERVED_NAMES,
                                     cambiar_rol, es_el_mismo_rol,
                                     rol_asignable)
from app.modules.users.rotar_contrasena import (NO_ES_DEL_DIRECTORIO,
                                                rotar_y_enviar)
from app.modules.users.serializacion import usuario_gestionado
from app.utils.naming import sanitize_display_name

users_api_bp = Blueprint('api_users', __name__, url_prefix='/api/v1')


def _sincronizar_grupo_por_correo(correo, rol, quitar_del_otro=False):
    """Grupo de Authelia del rol para la persona con `correo` en LDAP; un
    fallo del directorio no detiene la petición (FNC-170)."""
    if not directorio_activo():
        return
    try:
        escritor = EscritorDirectorio()
        persona = escritor.cliente.buscar_por_correo(correo)
    except Exception as exc:  # solo el tipo: el texto puede nombrar a la persona
        logger.warning('Grupo de rol: búsqueda en LDAP fallida (%s).',
                       type(exc).__name__)
        return
    if persona is not None:
        sincronizar_grupo_de_rol(escritor, persona.dn, rol, quitar_del_otro)


@users_api_bp.route('/users/<int:user_id>/managed-areas', methods=['PUT'])
@login_required
@admin_required
def set_managed_areas(user_id):
    """Reemplaza la lista completa de áreas que administra un `admin_area`."""
    cuenta = db.session.get(User, user_id)
    if cuenta is None or cuenta.deleted_at is not None:  # FNC-241
        return error_response(*NO_ENCONTRADO)

    datos = json_object() or {}
    if set(datos) - {CAMPO_AREAS}:
        return error_response(*CAMPO_NO_PERMITIDO)
    if CAMPO_AREAS not in datos:
        return validation_error({CAMPO_AREAS: 'Es obligatorio.'})
    area_ids, problema = validar_area_ids(datos[CAMPO_AREAS])
    if problema:
        return validation_error({CAMPO_AREAS: problema})

    if normalized_role(cuenta) != ROLE_AREA_ADMIN:
        return error_response(*ROL_NO_ADMIN)

    asignar_areas_administradas(cuenta, area_ids)
    db.session.commit()
    return jsonify({'status': 'success', 'user': usuario_gestionado(cuenta)})


@users_api_bp.route('/users/directory', methods=['POST'])
@login_required
@any_admin_required
def create_directory_account():
    """Crea la cuenta en OpenLDAP (con su contraseña inicial) y en el portal."""
    datos, error = leer_cuerpo(CAMPOS_PERMITIDOS)
    if error is not None:
        return error
    alta, error, campos = validar_alta(datos)
    if error:
        return error_response(*error)
    if campos:
        return validation_error(campos)

    cuenta, error = crear_cuenta_directorio(alta)
    if error and error[1] == 422:  # `ppolicy` del directorio
        return validation_error({CAMPO_CONTRASENA: error[0]})
    if error:
        return error_response(*error)
    return jsonify({'status': 'success',
                    'user': usuario_gestionado(cuenta)}), 201


@users_api_bp.route('/users/password-policy', methods=['GET'])
@login_required
@any_admin_required
def password_policy():
    """Política de la contraseña inicial (la lee el generador del cliente)."""
    return jsonify({'status': 'success',
                    'policy': cargar_politica().publica()})


@users_api_bp.route('/users/<int:user_id>/credentials', methods=['POST'])
@login_required
@admin_required
def resend_credentials(user_id):
    """Retirado (FNC-161): la contraseña se cambia desde «Editar usuario»."""
    return endpoint_retirado(REEMPLAZO_CONTRASENA)


@users_api_bp.route('/users/<int:user_id>/rotar-contrasena', methods=['POST'])
@login_required
@admin_required
def rotate_password(user_id):
    """Rota la contraseña de una cuenta del directorio y la entrega por Send
    (con código) y correo. Sin cuerpo; la respuesta no lleva secretos."""
    _, error = leer_cuerpo()
    if error is not None:
        return error
    cuenta = db.session.get(User, user_id)
    if cuenta is None or cuenta.deleted_at is not None:  # FNC-241
        return error_response(*NO_ENCONTRADO)
    if not es_cuenta_del_directorio(cuenta):
        return error_response(*NO_ES_DEL_DIRECTORIO)
    estado, error = rotar_y_enviar(cuenta)
    if error:
        return error_response(*error)
    return jsonify({'status': 'success', 'entrega': {'estado': estado}})


@users_api_bp.route('/users', methods=['POST'])
@login_required
@any_admin_required
def create_user():
    data, error = leer_cuerpo(None)
    if error is not None:
        return error
    email = (data.get('email') or '').strip().lower()
    if not email:
        return error_response('El correo es obligatorio.')
    if email in RESERVED_NAMES:
        return error_response(
            'Ese identificador está reservado por el sistema.', 403)
    if User.query.filter(db.func.lower(User.email) == email).first():
        return error_response('El correo ya está registrado.', 409)
    if campos_prohibidos(data, CAMPOS_NO_PERMITIDOS):
        return error_response(*CAMPO_NO_PERMITIDO)
    # Sin contraseña local: la cuenta nace sin clave (FNC-077, SEG-02); solo
    # se acepta en desarrollo con LOGIN_LOCAL_TODAS_LAS_CUENTAS.
    if data.get('password') and not contrasena_local_permitida():
        return error_response(*CAMPO_NO_PERMITIDO)

    # Solo el superadmin crea admins de área; nadie crea superadmins (RF-04).
    role = data.get('role') or 'usuario'
    if not rol_asignable(role):
        return error_response(*ROL_RESERVADO)

    # Solo áreas dentro del alcance de quien crea.
    allowed = {a.id for a in scoped_areas().all()}
    area_ids = [i for i in (data.get('area_ids') or []) if i in allowed]

    user = User(
        email=email,
        nombre=sanitize_display_name(data.get('name'), fallback=email),
        role=role,
        # Cuenta de directorio salvo en desarrollo con la bandera (FNC-077).
        auth_source=origen_de_alta(),
        is_active=data.get('is_active', True),
    )
    if data.get('password'):
        user.set_password(data['password'])
    # Un admin_area nace sin áreas administradas: se asignan aparte con
    # `PUT /users/<id>/managed-areas` (solo superadmin).
    user.areas = Area.query.filter(Area.id.in_(area_ids)).all()

    db.session.add(user)
    db.session.commit()

    # Grupo de Authelia según el rol, si la persona ya está en LDAP (FNC-170).
    _sincronizar_grupo_por_correo(email, role)

    add_audit_log(f"CREAR USUARIO: {email}", module='Usuarios', target=email,
                  status='success')
    return jsonify({'status': 'success', 'id': user.id}), 201


@users_api_bp.route('/users/<int:user_id>', methods=['PUT'])
@login_required
@any_admin_required
def update_user(user_id):
    target = User.query.get_or_404(user_id)
    # Fuera de alcance (otra área, otro admin o el superadmin): 404 (SEC-AUTHZ-04).
    if not can_manage_user(target):
        return error_response(*NO_ENCONTRADO)

    data, error = leer_cuerpo(None)
    if error is not None:
        return error
    if campos_prohibidos(data, CAMPOS_NO_PERMITIDOS):
        return error_response(*CAMPO_NO_PERMITIDO)

    # Enviar el rol que ya tiene no es una asignación: se ignora.
    new_role = data.get('role')
    change_role = 'role' in data and not es_el_mismo_rol(target, new_role)
    if change_role:
        if target.id == current_user.id:
            return error_response(*OPERACION_PROPIA)
        if not rol_asignable(new_role):
            return error_response(*ROL_RESERVADO)

    # Contraseña (FNC-161): según el origen de la cuenta, en la BD (local) o
    # en el directorio (ldap, solo superadmin); nunca del SSO (SEG-05).
    contrasena = data.get('password')
    if contrasena:
        error = validar_cambio(target, contrasena)
        if error:
            return error_response(*error)

    rol_anterior = target.role
    if change_role:
        # FNC-184: primero el grupo de Authelia en LDAP; si no se puede mover,
        # el rol no cambia (si no, el siguiente login lo revertiría).
        error = mover_grupo_de_rol(target, new_role)
        if error:
            return error_response(*error)
        cambiar_rol(target, new_role)
    if 'name' in data:
        target.nombre = sanitize_display_name(data['name'], fallback=target.email)
    if 'is_active' in data:
        target.is_active = bool(data['is_active'])
    if contrasena:
        error = aplicar_cambio(target, contrasena)
        if error:
            db.session.rollback()
            if change_role:
                revertir_grupo_de_rol(target, rol_anterior)
            return error_response(*error)
        admin_correo = getattr(current_user, 'email', 'admin')
        add_audit_log('ADMIN: RESET PASSWORD', module='Usuarios',
                      target=target.email, status='success',
                      detail=f"Contraseña restablecida por administrador ({admin_correo}) para {target.email}")

    db.session.commit()
    add_audit_log(f"EDITAR USUARIO: {target.email}", module='Usuarios',
                  target=target.email, status='success')
    return jsonify({'status': 'success'})


MENSAJE_CONFIRMACION_REQUERIDA = (
    'La cuenta tiene accesos o solicitudes: se revocarán sus accesos y la '
    'cuenta se dará de baja (el historial se conserva). Pide el código de '
    'confirmación y escríbelo para eliminarla.')


def _objetivo_de_baja(user_id):
    """`(cuenta, None)` o `(None, respuesta de error)`: alcance y reglas de la
    baja (también las de pedir el código)."""
    target = User.query.get_or_404(user_id)
    if not can_manage_user(target) or fuera_de_las_areas(target.id,
                                                          current_user):
        return None, error_response(*NO_ENCONTRADO)
    if target.id == current_user.id:
        return None, error_response('No puedes eliminar tu propia cuenta.', 409)
    if target.email in RESERVED_NAMES:
        return None, error_response('La cuenta maestra no se puede eliminar.',
                                    403)
    return target, None


@users_api_bp.route('/users/<int:user_id>/confirmacion-borrado',
                    methods=['POST'])
@login_required
@any_admin_required
def pedir_confirmacion_borrado(user_id):
    """Código de 6 caracteres que el actor escribe para confirmar la baja
    (FNC-241, `confirmacion_baja.py`)."""
    _, error = leer_cuerpo()
    if error:
        return error
    target, error = _objetivo_de_baja(user_id)
    if error:
        return error
    codigo, vence = emitir(current_user.id, target.id)
    db.session.commit()
    return jsonify({'status': 'success', 'codigo': codigo,
                    'expira_en': vence.isoformat() + 'Z',
                    'resumen': resumen_de_baja(target.id)})


@users_api_bp.route('/users/<int:user_id>', methods=['DELETE'])
@login_required
@any_admin_required
def delete_user(user_id):
    """Elimina la cuenta (FNC-241): con accesos por revocar responde `202` y
    la baja se aplica al terminar las revocaciones; con historial es lógica."""
    datos, error = leer_cuerpo(('codigo',))
    if error:
        return error
    target, error = _objetivo_de_baja(user_id)
    if error:
        return error
    resumen = resumen_de_baja(target.id)
    if con_historial(target.id):
        # Con accesos o solicitudes se exige el código (FNC-241); sin nada la
        # cuenta se borra directo.
        codigo = datos.get('codigo')
        if codigo is None or (isinstance(codigo, str) and not codigo.strip()):
            return jsonify({'status': 'error', 'code': 'confirmacion_requerida',
                            'message': MENSAJE_CONFIRMACION_REQUERIDA,
                            'resumen': resumen}), 409
        mensaje = consumir_codigo(current_user.id, target.id, codigo)
        if mensaje:
            return validation_error({'codigo': mensaje})
    email = target.email
    try:
        revocaciones = iniciar_baja(target)
        db.session.commit()
    except BajaRechazada as rechazo:
        db.session.rollback()
        return error_response(*rechazo.respuesta)
    except ErrorDeAcceso as rechazo:
        db.session.rollback()
        return error_response(*rechazo.respuesta)
    except IntegrityError:
        # Otra referencia no prevista: se informa como conflicto, nunca 500.
        db.session.rollback()
        return error_response(*DEPENDENCIAS)
    if revocaciones:
        add_audit_log(f"ELIMINAR USUARIO (PENDIENTE): {email}", module='Usuarios',
                      target=email, status='warning',
                      detail=f'{revocaciones} revocación(es) en curso.',
                      target_user_id=target.id)
        return jsonify({'status': 'accepted', 'eliminacion_pendiente': True,
                        'revocaciones': revocaciones}), 202
    return jsonify({'status': 'success', 'eliminado': True})


@users_api_bp.route('/users/<int:user_id>/platforms', methods=['PUT'])
@login_required
@any_admin_required
def set_user_platforms(user_id):
    """Retirado (FNC-065): `user_platforms` es obsoleta; ahora se otorga por
    solicitud (`POST /access-requests`)."""
    return endpoint_retirado(REEMPLAZO_ASIGNACION)
