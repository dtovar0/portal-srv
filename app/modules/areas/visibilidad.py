"""Visibilidad de las áreas «solo administradores» (FNC-235).

Una única regla para todo punto donde una cuenta ve áreas o plataformas:
- Área normal: la ve quien ya la alcanza por sus reglas de siempre.
- Área con `solo_admin`: solo el superadmin y los admins de esa área.
- Lo demás es «no encontrado», igual que un recurso ajeno.

Lo usan `authz.scoped_areas`, `authz.scoped_platforms`, el catálogo de
solicitudes y el perfil de la cuenta (`/auth/me`).
"""
from sqlalchemy import or_, select, true

from app.authz import is_admin, managed_area_ids
from app.modules.core.models import Area


def puede_ver_area(usuario, area):
    """`True` si `usuario` puede ver `area` (objeto `Area`)."""
    if area is None:
        return False
    if not area.solo_admin or is_admin(usuario):
        return True
    return area.id in managed_area_ids(usuario)


def condicion_area_visible(usuario, columna_area_id):
    """Condición SQL sobre `columna_area_id` (de `Platform` o `Area.id`): la
    fila es de un área que `usuario` puede ver."""
    if is_admin(usuario):
        return true()
    ocultas = select(Area.id).where(Area.solo_admin.is_(True))
    return or_(columna_area_id.not_in(ocultas),
               columna_area_id.in_(managed_area_ids(usuario)))


def areas_para_perfil(usuario, areas):
    """Las `areas` de la cuenta que ella puede ver."""
    return [a for a in (areas or []) if puede_ver_area(usuario, a)]


def no_admin(usuario, area):
    """`True` si `usuario` no es superadmin ni admin activo de `area` (a quien
    se le quitan los accesos al activar el interruptor; un admin inactivo
    cuenta como no admin)."""
    return not (usuario.is_active
                and (is_admin(usuario) or area.id in managed_area_ids(usuario)))



