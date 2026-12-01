"""Consultas de accesos vigentes para otros módulos (plataformas y áreas)."""
from app import db
from app.modules.access.models import PlatformAccessGrant
from app.modules.access.tipos import (ESTADO_ACTIVO, ESTADOS_VIGENTES,
                                      ORIGEN_ADMIN_DE_AREA)
from app.modules.core.models import Platform


def vigentes_de(usuario_id, plataforma_id):
    """Accesos vigentes de un usuario en una plataforma."""
    return PlatformAccessGrant.query.filter(
        PlatformAccessGrant.user_id == usuario_id,
        PlatformAccessGrant.platform_id == plataforma_id,
        PlatformAccessGrant.status.in_(ESTADOS_VIGENTES)).all()


def plataformas_con_acceso_activo(usuario_id):
    """Subconsulta de los `platform_id` en los que la cuenta tiene un acceso
    `activo` (FNC-063: "mis plataformas"; otros estados no cuentan)."""
    return db.session.query(PlatformAccessGrant.platform_id).filter(
        PlatformAccessGrant.user_id == usuario_id,
        PlatformAccessGrant.status == ESTADO_ACTIVO)


def contar_vigentes_de_plataforma(plataforma_id):
    if plataforma_id is None:
        return 0
    return PlatformAccessGrant.query.filter(
        PlatformAccessGrant.platform_id == plataforma_id,
        PlatformAccessGrant.status.in_(ESTADOS_VIGENTES)).count()


def contar_vigentes_no_automaticos(plataforma_id):
    """Vigentes que no son `admin_de_area` (FNC-055: esos se resincronizan
    al cambiar el área de la plataforma)."""
    if plataforma_id is None:
        return 0
    return PlatformAccessGrant.query.filter(
        PlatformAccessGrant.platform_id == plataforma_id,
        PlatformAccessGrant.origin != ORIGEN_ADMIN_DE_AREA,
        PlatformAccessGrant.status.in_(ESTADOS_VIGENTES)).count()


def area_tiene_vigentes(area_id):
    """`True` si alguna plataforma del área tiene accesos vigentes."""
    return db.session.query(
        PlatformAccessGrant.query
        .join(Platform, Platform.id == PlatformAccessGrant.platform_id)
        .filter(Platform.area_id == area_id,
                PlatformAccessGrant.status.in_(ESTADOS_VIGENTES)).exists()
    ).scalar()


def de_usuario(usuario_id, estados, area_ids=None):
    """Accesos de una cuenta en `estados`, del más reciente al más antiguo
    (FNC-058). `area_ids`: solo las plataformas de esas áreas (admin de
    área); `None` = sin filtro (superadmin o la propia cuenta)."""
    consulta = (PlatformAccessGrant.query
                .join(Platform, Platform.id == PlatformAccessGrant.platform_id)
                .filter(
                    PlatformAccessGrant.user_id == usuario_id,
                    PlatformAccessGrant.status.in_(estados)))
    if area_ids is not None:
        consulta = consulta.filter(Platform.area_id.in_(area_ids))
    return consulta.order_by(PlatformAccessGrant.granted_at.desc(),
                             PlatformAccessGrant.id.desc())


def plataformas_activas(usuario_ids, area_ids=None):
    """Plataformas con acceso `activo` de cada cuenta, por nombre (FNC-223).

    Una sola consulta para toda la lista de Gestión > Usuarios. `area_ids`:
    solo las plataformas de esas áreas (admin de área); `None` = todas.
    Devuelve `{usuario_id: [{id, name, icon, bg_color, level}]}`.
    """
    if not usuario_ids:
        return {}
    consulta = (db.session.query(PlatformAccessGrant.user_id,
                                 PlatformAccessGrant.level, Platform)
                .join(Platform, Platform.id == PlatformAccessGrant.platform_id)
                .filter(PlatformAccessGrant.user_id.in_(usuario_ids),
                        PlatformAccessGrant.status == ESTADO_ACTIVO))
    if area_ids is not None:
        consulta = consulta.filter(Platform.area_id.in_(area_ids))
    resultado = {}
    for usuario_id, nivel, plataforma in consulta.order_by(Platform.name,
                                                           Platform.id):
        resultado.setdefault(usuario_id, []).append({
            'id': plataforma.id, 'name': plataforma.name,
            'icon': plataforma.icon, 'bg_color': plataforma.bg_color,
            'level': nivel})
    return resultado
