"""API v1 de plataformas: alta, edición, baja y usuarios asignados (FNC-046).

Contrato `docs/contratos/plataformas-integracion.md`. Las rutas salieron de
`api/crud.py` para no hacerlo crecer; `DELETE` se movió sin cambios y
`PUT .../users` quedó retirado (410, FNC-065).

Orden de las comprobaciones en `POST` y `PUT`:
1. Cuerpo JSON y lista blanca (`400`).
2. DN de grupos: solo el superadmin (`403 dn_solo_superadmin`, SEC-LDAP-05); la
   clave en `PUT`, también (`403 clave_solo_superadmin`, FNC-236).
3. Alcance: plataforma y área deben existir y estar en el alcance (`404`).
4. Formato de los campos (`422 validacion`). Clave: propuesta del nombre si no
   llega, protegida si es de un conector en código (`422`) y única (`409
   clave_en_uso`, FNC-236).
5. Grupos: base, derivación y que sean distintos (`422`, `409 grupos_iguales`).
6. Con accesos vigentes no cambian el tipo, los grupos ni la clave (`409`); tampoco el
   área, salvo los accesos automáticos de los admins (FNC-055).
7. Comprobación en el directorio (avisos, nunca error) y guardado con su
   auditoría en la misma transacción (SEC-AUD-06).
8. Accesos automáticos de los admins del área (FNC-055, P6) en la misma
   transacción: al dar de alta y al cambiar el área o los grupos.
"""
import os
import logging
from flask import Blueprint, jsonify
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app import db
from app.authz import (any_admin_required, can_manage_area,
                       can_manage_platform, is_admin,
                       platform_manage_required)
from app.modules.access.area_admin_sync import sincronizar_plataforma
from app.modules.api.helpers import (NO_ENCONTRADO, REEMPLAZO_ASIGNACION,
                                     endpoint_retirado, error_response,
                                     leer_cuerpo, validation_error)
from app.modules.audit.events import Evento
from app.modules.audit.services import add_audit_log
from app.modules.connectors.credenciales import limpiar_cache
from app.modules.core.models import Area, Platform
from app.modules.directory.dn import mismo_dn, separar_dn
from app.modules.notifications.desactivacion import (
    ESTADO_INACTIVO, esta_activa, notificar_plataformas_desactivadas)
from app.modules.platforms import baja, grupos, traslado_grupos
from app.modules.platforms.ubicacion_grupos import ubicacion_actual
from app.modules.platforms.estado import (accesos_que_impiden_mover,
                                          accesos_vigentes)
from app.modules.platforms.tipos import (CAMPOS_DN, GRUPOS_SIN_VERIFICAR,
                                         NIVEL_ADMIN, NIVEL_USUARIO,
                                         TIPO_CONECTOR)
from app.modules.platforms.validacion import (CAMPOS_PERMITIDOS,
                                              MENSAJE_DN_BASE,
                                              validar_campos)

logger = logging.getLogger(__name__)

platforms_api_bp = Blueprint('api_platforms', __name__, url_prefix='/api/v1')

MODULO_AUDITORIA = 'Plataformas'

DN_SOLO_SUPERADMIN = ('Solo el superadmin define los grupos del directorio.',
                      403, 'dn_solo_superadmin')
PLATAFORMA_CON_ACCESOS = ('No se puede cambiar el tipo, los grupos, la clave ni '
                          'el área con accesos vigentes.', 409, 'plataforma_con_accesos')
CLAVE_SOLO_SUPERADMIN = ('Solo el superadmin cambia la clave de la plataforma.',
                         403, 'clave_solo_superadmin')
GRUPOS_EN_INACTIVOS = ('Los grupos están en la OU de inactivos o su traslado '
                       'está pendiente: reactiva la plataforma y su área antes '
                       'de cambiar el tipo o los grupos.', 409,
                       'grupos_en_inactivos')
GRUPOS_IGUALES = ('Los grupos de usuario y admin deben ser distintos.', 409,
                  'grupos_iguales')
# Los grupos del directorio son únicos sin importar el área (pedido del dueño):
# el mensaje dice cuáles chocan, sin nombrar la plataforma ni el área ajenas.
MENSAJE_CLAVE_EN_USO = ('Ya existe una plataforma con la clave «{clave}»{grupos}; '
                        'los grupos no pueden repetirse aunque sea otra área. '
                        'Usa otra clave.')
MENSAJE_GRUPOS_DE_LA_CLAVE = ' (grupos {usuario} / {admin} en el directorio)'
MENSAJE_GRUPO_EN_USO = ('El grupo {grupo} ya lo usa otra plataforma (de esta u '
                        'otra área); los grupos no pueden repetirse.')
AVISO_CLAVE_SIN_RENOMBRAR = 'clave_sin_renombrar_grupos'
MENSAJE_CLAVE_SIN_RENOMBRAR = ('La clave cambió, pero los grupos del directorio '
                               'no se renombran solos: renómbralos allí o '
                               'edita sus DN.')
MENSAJE_CLAVE_SIN_PROPUESTA = ('El nombre no permite proponer una clave: '
                               'indícala.')
MENSAJE_CLAVE_DE_CONECTOR = ('Esa clave corresponde a un conector configurado '
                             'en el código; elige otra.')
MENSAJE_SIN_DIRECTORIO = ('El directorio no está configurado; configura las '
                          'variables LDAP_* (o usa el tipo conector sin grupos).')
MENSAJE_GRUPO_RESERVADO = ('Es un grupo de rol del portal; elige otro nombre '
                           'de plataforma o indica otro grupo.')
MENSAJE_SIN_CONVENCION = ('No hay convención de grupos configurada '
                          '(LDAP_PLATFORM_GROUP_TEMPLATE): el superadmin debe '
                          'indicar el grupo.')

# Valores por defecto del alta (los mismos de antes de FNC-046).
POR_DEFECTO_ALTA = {'icon': 'box', 'bg_color': '#6366f1',
                    'text_color': '#ffffff', 'status': 'Activo'}
CAMPOS_SIMPLES = ('name', 'description', 'direct_link', 'logo_url', 'icon',
                  'bg_color', 'text_color', 'status')
# Campos que se guardan en la auditoría (antes y después).
CAMPOS_AUDITADOS = ('name', 'clave', 'area_id', 'integration_type',
                    *CAMPOS_DN.values(), 'direct_link', 'logo_url', 'status')
# Todo lo editable: si nada cambia, el PUT no audita.
CAMPOS_EDITABLES = tuple(dict.fromkeys((*CAMPOS_AUDITADOS, *CAMPOS_SIMPLES,
                                        'groups_status')))


class Rechazo(Exception):
    """Respuesta de error ya armada para cortar la validación."""

    def __init__(self, respuesta):
        super().__init__()
        self.respuesta = respuesta


def _leer_cuerpo(plataforma=None):
    datos, error = leer_cuerpo(CAMPOS_PERMITIDOS)
    if error is not None:
        raise Rechazo(error)
    if not is_admin() and any(c in datos for c in CAMPOS_DN.values()):
        raise Rechazo(error_response(*DN_SOLO_SUPERADMIN))
    # Reenviar la clave actual no es un cambio (el formulario envía todo).
    if (plataforma is not None and not is_admin() and 'clave' in datos
            and datos['clave'] != plataforma.clave):
        raise Rechazo(error_response(*CLAVE_SOLO_SUPERADMIN))
    return datos


def _area_en_alcance(area_id):
    """Área existente que el actor administra; si no, 404 (SEC-AUTHZ-03/04)."""
    if isinstance(area_id, bool) or not isinstance(area_id, int):
        return None  # el formato lo reporta `validar_campos`
    area = db.session.get(Area, area_id)
    if area is None or not can_manage_area(area_id):
        raise Rechazo(error_response(*NO_ENCONTRADO))
    return area


def _clave_resuelta(limpios, alta, area, plataforma=None):
    """Clave final de la plataforma (FNC-236): la enviada o, al crear, la
    propuesta del nombre; formato ya validado. Solo el superadmin pone la clave
    de un conector de `conectores.yaml` (FNC-224): si no, un admin de área
    tomaría el conector de otra plataforma. Única entre plataformas (`409`)."""
    clave = limpios.get('clave')
    if clave is None and alta:
        clave = grupos.clave_por_omision(limpios['name'])
        if not clave:
            raise Rechazo(validation_error(
                {'clave': MENSAJE_CLAVE_SIN_PROPUESTA}))
    if clave is None or (plataforma is not None
                         and clave == plataforma.clave):
        return clave
    if not is_admin():
        # Import diferido: `connectors` importa `platforms.grupos`.
        from app.modules.connectors.scripts_catalogo import claves_en_codigo
        if clave in claves_en_codigo():
            raise Rechazo(validation_error(
                {'clave': MENSAJE_CLAVE_DE_CONECTOR}))
    ajena = Platform.query.filter(
        Platform.clave == clave,
        Platform.id != (plataforma.id if plataforma else None)).first()
    if ajena is not None:
        raise Rechazo(_clave_en_uso(clave, area))
    return clave


def _validar(datos, alta):
    limpios, errores = validar_campos(datos, alta=alta)
    if errores:
        raise Rechazo(validation_error(errores))
    return limpios


def _solo_rdn(dn):
    partes = separar_dn(dn)
    return partes[0] if partes else dn


def _nivel_con_grupo_de_otra(dns, plataforma_id, rdn_unico=False):
    """Nivel cuyo DN ya es grupo de otra plataforma (RDN normalizados), o `None`.

    Se compara en Python con `mismo_dn` (mayúsculas, escapes, multivalor); el
    filtro SQL solo descarta las plataformas sin grupos.
    """
    otras = Platform.query.filter(
        Platform.id != plataforma_id,
        db.or_(Platform.ldap_group_user_dn.isnot(None),
               Platform.ldap_group_admin_dn.isnot(None)))
    usados = [dn for p in otras for dn in (p.ldap_group_user_dn,
                                            p.ldap_group_admin_dn) if dn]
    comparables = {n: dn for n, dn in dns.items() if dn}
    if rdn_unico:
        # Con la OU de inactivos todos los grupos comparten una sola OU: el RDN
        # debe ser único entre plataformas (FNC-163).
        comparables = {n: _solo_rdn(dn) for n, dn in comparables.items()}
        usados = [_solo_rdn(usado) for usado in usados]
    for nivel, dn in comparables.items():
        if any(mismo_dn(dn, usado) for usado in usados):
            return nivel
    return None


def _nombre_de_grupo(dn):
    """Valor del RDN (`cn=app-zabbix-users,...` → `app-zabbix-users`); el RDN
    de un grupo no es secreto (ya se ve en la API y en el directorio)."""
    rdn = _solo_rdn(dn)
    return rdn.split('=', 1)[1] if '=' in rdn else rdn


def _grupo_en_uso(nivel, dn):
    mensaje = MENSAJE_GRUPO_EN_USO.format(grupo=_nombre_de_grupo(dn))
    return error_response(mensaje, 409, 'grupo_en_uso',
                          {CAMPOS_DN[nivel]: mensaje})


def _clave_en_uso(clave, area):
    """`409 clave_en_uso` con los grupos que chocarían (si hay directorio) y
    `fields.clave`; nunca nombra la plataforma ni el área ajenas."""
    configuracion = grupos.configuracion_directorio()
    nombres = {}
    if configuracion is not None:
        for nivel in (NIVEL_USUARIO, NIVEL_ADMIN):
            dn = grupos.derivar_dn(configuracion, nivel, clave,
                                   area.name if area is not None else '')
            if dn:
                nombres[nivel] = _nombre_de_grupo(dn)
    detalle = (MENSAJE_GRUPOS_DE_LA_CLAVE.format(
        usuario=nombres[NIVEL_USUARIO], admin=nombres[NIVEL_ADMIN])
        if len(nombres) == 2 else '')
    mensaje = MENSAJE_CLAVE_EN_USO.format(clave=clave, grupos=detalle)
    return error_response(mensaje, 409, 'clave_en_uso', {'clave': mensaje})


def _resolver_grupos(tipo, dns_pedidos, clave, area, plataforma_id=None):
    """DN finales por nivel: los pedidos o los derivados, validados.

    Toda plataforma tiene grupos de acceso (FNC-196), con o sin conector. Sin
    directorio configurado no se pueden derivar ni validar: solo el tipo
    `conector` (heredado) se guarda sin grupos y sin DN pedidos.
    """
    configuracion = grupos.configuracion_directorio()
    if configuracion is None:
        if tipo == TIPO_CONECTOR and not any(dns_pedidos.values()):
            return None, {NIVEL_USUARIO: None, NIVEL_ADMIN: None}
        raise Rechazo(validation_error(
            {'integration_type': MENSAJE_SIN_DIRECTORIO}))
    dns, errores = {}, {}
    for nivel in (NIVEL_USUARIO, NIVEL_ADMIN):
        dn = dns_pedidos.get(nivel) or grupos.derivar_dn(
            configuracion, nivel, clave, area.name)
        if not dn:
            errores[CAMPOS_DN[nivel]] = MENSAJE_SIN_CONVENCION
        elif not grupos.dn_en_base(configuracion, dn):
            errores[CAMPOS_DN[nivel]] = MENSAJE_DN_BASE
        elif grupos.es_grupo_reservado(configuracion, dn):
            errores[CAMPOS_DN[nivel]] = MENSAJE_GRUPO_RESERVADO
        dns[nivel] = dn
    if errores:
        raise Rechazo(validation_error(errores))
    if mismo_dn(dns[NIVEL_USUARIO], dns[NIVEL_ADMIN]):
        raise Rechazo(error_response(*GRUPOS_IGUALES))
    nivel_repetido = _nivel_con_grupo_de_otra(dns, plataforma_id, bool(
        configuracion.grupos_inactivos_base_dn))
    if nivel_repetido is not None:
        raise Rechazo(_grupo_en_uso(nivel_repetido, dns[nivel_repetido]))
    return configuracion, dns


def _es_clave_repetida(error):
    """`True` si el `IntegrityError` es el único de `platforms.clave`."""
    return 'clave' in str(getattr(error, 'orig', error)).lower()


def _comprobar(configuracion, dns):
    if configuracion is None:
        return GRUPOS_SIN_VERIFICAR, []
    return grupos.comprobar_grupos(configuracion, dns)


def _valores(plataforma, campos):
    return {campo: getattr(plataforma, campo) for campo in campos}


def _estado_auditado(plataforma):
    return _valores(plataforma, CAMPOS_AUDITADOS)


def _actor():
    rol = 'superadmin' if is_admin() else 'admin'
    return f'{rol} {current_user.email}'


def _respuesta(plataforma, avisos, codigo=200):
    return jsonify({'status': 'success', 'platform': plataforma.to_dict(),
                    'warnings': avisos}), codigo


def _dns_pedidos(limpios):
    return {nivel: limpios.get(campo) for nivel, campo in CAMPOS_DN.items()
            if campo in limpios}


# --------------------------------------------------------------------------- #
# Alta y edición
# --------------------------------------------------------------------------- #

@platforms_api_bp.route('/platforms', methods=['POST'])
@login_required
@any_admin_required
def create_platform():
    try:
        datos = _leer_cuerpo()
        area = _area_en_alcance(datos.get('area_id'))
        limpios = _validar(datos, alta=True)
        clave = _clave_resuelta(limpios, alta=True, area=area)
        configuracion, dns = _resolver_grupos(
            limpios['integration_type'], _dns_pedidos(limpios), clave, area)
    except Rechazo as rechazo:
        return rechazo.respuesta

    debe_crear = (
        limpios.get('create_groups')
        or limpios.get('crear_grupos')
        or os.getenv('LDAP_AUTO_CREATE_PLATFORM_GROUPS', '').lower() in ('true', '1', 'yes')
    )
    if debe_crear and configuracion is not None:
        try:
            from app.modules.directory.writer import EscritorDirectorio
            escritor = EscritorDirectorio()
            for nivel, dn in dns.items():
                if dn:
                    escritor.create_group(dn, descripcion=f'Grupo de acceso {nivel} para {limpios["name"]}')
        except Exception as exc:
            logger.warning('No se pudieron crear los grupos en LDAP: %s', exc)

    estado_grupos, avisos = _comprobar(configuracion, dns)
    plataforma = Platform(
        area_id=area.id,
        clave=clave,
        integration_type=limpios['integration_type'],
        ldap_group_user_dn=dns[NIVEL_USUARIO],
        ldap_group_admin_dn=dns[NIVEL_ADMIN],
        groups_status=estado_grupos,
        **{campo: limpios.get(campo) or POR_DEFECTO_ALTA.get(campo)
           for campo in CAMPOS_SIMPLES},
    )
    db.session.add(plataforma)
    try:
        db.session.flush()
    except IntegrityError as error:  # carrera: otra alta tomó la clave
        db.session.rollback()
        if not _es_clave_repetida(error):
            raise
        return _clave_en_uso(clave, area)
    add_audit_log(Evento.PLATAFORMA_CREADA, status='success',
                  module=MODULO_AUDITORIA, target=plataforma.name,
                  platform_id=plataforma.id, area_id=area.id,
                  after=_estado_auditado(plataforma),
                  detail=f'{_actor()} dio de alta la plataforma '
                         f'{plataforma.name}',
                  commit=False)
    sincronizar_plataforma(plataforma)
    traslados = traslado_grupos.conciliar([plataforma])
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if not _es_clave_repetida(error):
            raise
        return _clave_en_uso(clave, area)
    traslado_grupos.despertar(traslados)
    return _respuesta(plataforma, avisos, 201)


def _cambios_de_grupos(plataforma, limpios, area, clave):
    """(tipo, configuración, DN nuevos) si el tipo o los grupos cambian; si no, None."""
    tipo = limpios.get('integration_type', plataforma.integration_type)
    pedidos = _dns_pedidos(limpios)
    actuales = {NIVEL_USUARIO: plataforma.ldap_group_user_dn,
                NIVEL_ADMIN: plataforma.ldap_group_admin_dn}
    mismo_tipo = tipo == plataforma.integration_type
    # Cambiar el tipo borra o re-deriva grupos: solo el superadmin (SEC-LDAP-05).
    if not mismo_tipo and not is_admin():
        raise Rechazo(error_response(*DN_SOLO_SUPERADMIN))
    # Reenviar el tipo y los grupos actuales no es un cambio.
    if mismo_tipo and all(_mismo_grupo(dn, actuales[n])
                          for n, dn in pedidos.items()):
        return None
    # Un DN no enviado conserva el actual, salvo al cambiar de tipo (se deriva).
    if mismo_tipo:
        pedidos = {**actuales, **pedidos}
    configuracion, dns = _resolver_grupos(
        tipo, pedidos, clave, area,
        plataforma.id)
    return tipo, configuracion, dns


def _grupos_movidos(plataforma):
    """`True` si algún grupo está en la OU de inactivos o su traslado sigue
    pendiente: cambiarlos ahora dejaría el registro del traslado sin sentido."""
    traslado = plataforma.group_move
    return traslado is not None and (
        traslado.status != 'hecho'
        or any(ubicacion_actual(plataforma, n) != 'activos'
               for n in ('usuario', 'admin')))


def _mismo_grupo(uno, otro):
    return uno == otro or mismo_dn(uno, otro)


def _avisar_desactivacion(plataforma):
    """Correo a quienes tienen acceso; después del commit y sin romper la
    petición si falla (FNC-210)."""
    try:
        notificar_plataformas_desactivadas([plataforma], plataforma.area)
    except Exception:
        logger.exception('Aviso plataforma_desactivada no enviado '
                         '(plataforma %s).', plataforma.id)


@platforms_api_bp.route('/platforms/<int:platform_id>', methods=['PUT'])
@login_required
@any_admin_required
def update_platform(platform_id):
    plataforma = db.session.get(Platform, platform_id)
    if plataforma is None or not can_manage_platform(plataforma):
        return error_response(*NO_ENCONTRADO)
    try:
        datos = _leer_cuerpo(plataforma)
        cambia_area = 'area_id' in datos and \
            datos['area_id'] != plataforma.area_id
        area = (_area_en_alcance(datos['area_id']) if cambia_area
                else plataforma.area)
        limpios = _validar(datos, alta=False)
        clave = _clave_resuelta(limpios, alta=False, area=area,
                               plataforma=plataforma)
        cambio_grupos = _cambios_de_grupos(
            plataforma, limpios, area, clave or plataforma.clave)
        if cambio_grupos and _grupos_movidos(plataforma):
            raise Rechazo(error_response(*GRUPOS_EN_INACTIVOS))
        cambia_clave = clave is not None and clave != plataforma.clave
        if (((cambio_grupos or cambia_clave)
                and accesos_vigentes(plataforma) > 0)
                or (cambia_area and accesos_que_impiden_mover(plataforma) > 0)):
            raise Rechazo(error_response(*PLATAFORMA_CON_ACCESOS))
    except Rechazo as rechazo:
        return rechazo.respuesta

    avisos = []
    antes = _estado_auditado(plataforma)
    previo = _valores(plataforma, CAMPOS_EDITABLES)
    estaba_activa = esta_activa(plataforma)  # FNC-210: ¿se desactiva ahora?
    if cambio_grupos:
        tipo, configuracion, dns = cambio_grupos
        plataforma.groups_status, avisos = _comprobar(configuracion, dns)
        plataforma.integration_type = tipo
        plataforma.ldap_group_user_dn = dns[NIVEL_USUARIO]
        plataforma.ldap_group_admin_dn = dns[NIVEL_ADMIN]
    if cambia_clave:
        # Solo cambia la clave: los grupos del directorio y sus DN no se
        # renombran solos (FNC-236).
        plataforma.clave = clave
        avisos.append({'code': AVISO_CLAVE_SIN_RENOMBRAR,
                       'message': MENSAJE_CLAVE_SIN_RENOMBRAR})
    if cambia_area:
        plataforma.area_id = area.id
    for campo in CAMPOS_SIMPLES:
        if campo in limpios:
            setattr(plataforma, campo, limpios[campo])

    despues = _estado_auditado(plataforma)
    # Sin cambios guardados no hay evento (revisor de FNC-046).
    if _valores(plataforma, CAMPOS_EDITABLES) != previo:
        add_audit_log(Evento.PLATAFORMA_EDITADA, status='success',
                      module=MODULO_AUDITORIA, target=plataforma.name,
                      platform_id=plataforma.id, area_id=plataforma.area_id,
                      before={k: v for k, v in antes.items()
                              if despues[k] != v},
                      after={k: v for k, v in despues.items()
                             if antes[k] != v},
                      commit=False)
    if cambia_area or cambio_grupos:
        sincronizar_plataforma(plataforma, area_cambio=cambia_area)
    # Estado o área distintos: los grupos van a la OU de inactivos o regresan;
    # un traslado fallido se rearma al guardar de nuevo (FNC-163).
    traslados = traslado_grupos.conciliar([plataforma])
    try:
        db.session.commit()
    except IntegrityError as error:  # carrera: otra edición tomó la clave
        db.session.rollback()
        if not _es_clave_repetida(error):
            raise
        return _clave_en_uso(clave or plataforma.clave, area)
    traslado_grupos.despertar(traslados)
    if estaba_activa and plataforma.status == ESTADO_INACTIVO:
        _avisar_desactivacion(plataforma)
    return _respuesta(plataforma, avisos)


# --------------------------------------------------------------------------- #
# Baja y usuarios asignados (movidas de `api/crud.py` sin cambios)
# --------------------------------------------------------------------------- #

@platforms_api_bp.route('/platforms/<int:platform_id>', methods=['DELETE'])
@login_required
@platform_manage_required('platform_id')
def delete_platform(platform_id):
    platform = Platform.query.get_or_404(platform_id)
    name = platform.name
    conflicto = baja.conflicto_de_baja(platform)
    if conflicto is not None:
        return error_response(*conflicto)
    conteos = baja.limpiar_historial(platform)
    add_audit_log(f"ELIMINAR PLATAFORMA: {name}", module='Plataformas',
                  target=name, status='warning', area_id=platform.area_id,
                  before=conteos, commit=False)
    db.session.delete(platform)
    db.session.commit()
    limpiar_cache()
    return jsonify({'status': 'success'})


@platforms_api_bp.route('/platforms/<int:platform_id>/users', methods=['PUT'])
@login_required
@any_admin_required
def set_platform_users(platform_id):
    """Retirado (FNC-065): `user_platforms` es obsoleta; ahora se otorga por
    solicitud (`POST /access-requests`)."""
    return endpoint_retirado(REEMPLAZO_ASIGNACION)
