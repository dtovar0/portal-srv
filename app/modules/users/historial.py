"""Historial que impide eliminar una cuenta (bug de baja con error 500, 2026-12-03).

Los accesos y las solicitudes de un usuario son su historial de auditoría y
llevan llave foránea obligatoria a `users`: si existen, la cuenta no se borra;
se desactiva. Las columnas de actor (`granted_by`, `revoked_by`, `decided_by`)
quedan en NULL por la base y no bloquean.
"""
from app import db
from app.modules.access.models import PlatformAccessGrant
from app.modules.access_requests.models import PlatformAccessRequest

USUARIO_CON_HISTORIAL = (
    'El usuario tiene historial registrado (accesos, solicitudes u otros datos): '
    'desactívalo en lugar de eliminarlo.', 409, 'usuario_con_historial')


def tiene_historial(user_id):
    """True si el usuario tiene accesos o solicitudes a su nombre."""
    for modelo in (PlatformAccessGrant, PlatformAccessRequest):
        consulta = db.session.query(modelo.id).filter(modelo.user_id == user_id)
        if db.session.query(consulta.exists()).scalar():
            return True
    return False
