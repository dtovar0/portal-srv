"""Matriz de protección por rol de los endpoints /api/v1 (FNC-020).

Cada `Caso` clasifica una ruta (método + regla tal como aparece en
`app.url_map`) y dice qué código HTTP espera cada rol. La prueba guardia
(`test_guardia_rutas.py`) falla si aparece una ruta /api/v1 sin caso aquí.

Los datos de cada petición son los mínimos válidos para que el 2xx sea real
(la acción se ejecuta); los servicios externos (SMTP, LDAP) se simulan.
"""

import io
import json
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Optional

from app import db
from app.authz import ROLE_ADMIN, ROLE_AREA_ADMIN, ROLE_USER
from app.modules.notifications.models import SMTPConfig
from tests import fabricas

ANONIMO = 'anonimo'
ROLES_MATRIZ = (ANONIMO, ROLE_USER, ROLE_AREA_ADMIN, ROLE_ADMIN)

# Valores ficticios de prueba (no son secretos ni hosts reales).
CONTRASENA_FICTICIA = 'clave-ficticia-de-prueba'
HOST_SMTP_FICTICIO = 'smtp.pruebas.invalid'
HOST_LDAP_FICTICIO = 'ldap.pruebas.invalid'

# --------------------------------------------------------------------------- #
# Códigos esperados por rol
# --------------------------------------------------------------------------- #

def publica(codigo=200):
    """Sin sesión: todos los roles reciben lo mismo."""
    return {rol: codigo for rol in ROLES_MATRIZ}


def con_sesion(codigo=200):
    """`@login_required`: cualquier rol con sesión."""
    return {ANONIMO: 401, ROLE_USER: codigo, ROLE_AREA_ADMIN: codigo,
            ROLE_ADMIN: codigo}


def administradores(codigo=200):
    """Superadmin y admin de área (sobre su propia área)."""
    return {ANONIMO: 401, ROLE_USER: 403, ROLE_AREA_ADMIN: codigo,
            ROLE_ADMIN: codigo}


def solo_superadmin(codigo=200):
    """`@admin_required`: configuración global y acciones de tenant."""
    return {ANONIMO: 401, ROLE_USER: 403, ROLE_AREA_ADMIN: 403,
            ROLE_ADMIN: codigo}


# --------------------------------------------------------------------------- #
# Escenario de datos
# --------------------------------------------------------------------------- #

@dataclass
class Escenario:
    """IDs de los datos mínimos que usan las peticiones de la matriz."""
    area_id: int
    area_vacia_id: int
    plataforma_id: int
    objetivo_id: int
    cuenta_local_email: str
    admin_objetivo_id: int


def crear_escenario():
    """Un área con plataforma y un usuario objetivo, más un área sin nada.

    El admin de área y el usuario de la matriz pertenecen a `area`, así que
    todo lo que tocan está dentro de su alcance: la matriz mide el rol, no el
    alcance (eso es FNC-021).
    """
    area = fabricas.crear_area()
    area_vacia = fabricas.crear_area()
    plataforma = fabricas.crear_plataforma(area)
    objetivo = fabricas.crear_usuario(ROLE_USER, areas=[area])
    # Cuenta de emergencia: la única con login local (FNC-077).
    cuenta_local = fabricas.crear_usuario(ROLE_ADMIN,
                                          contrasena=CONTRASENA_FICTICIA)
    # Admin de área sin áreas: destino de `PUT /users/<id>/managed-areas`.
    admin_objetivo = fabricas.crear_usuario(ROLE_AREA_ADMIN)
    return Escenario(area_id=area.id, area_vacia_id=area_vacia.id,
                     plataforma_id=plataforma.id, objetivo_id=objetivo.id,
                     cuenta_local_email=cuenta_local.email,
                     admin_objetivo_id=admin_objetivo.id)


def crear_actor(rol, esc):
    """Usuario del rol pedido, con el área del escenario en su alcance."""
    from app.modules.core.models import Area

    area = db.session.get(Area, esc.area_id)
    if rol == ROLE_ADMIN:
        return fabricas.crear_usuario(ROLE_ADMIN)
    if rol == ROLE_AREA_ADMIN:
        # También administra el área vacía: destino de `DELETE /areas/<id>`
        # (FNC-045, P11: el admin da de baja sus áreas).
        area_vacia = db.session.get(Area, esc.area_vacia_id)
        return fabricas.crear_usuario(ROLE_AREA_ADMIN,
                                      areas_administradas=[area, area_vacia])
    return fabricas.crear_usuario(ROLE_USER, areas=[area])


# --------------------------------------------------------------------------- #
# Preparaciones: servicios externos simulados
# --------------------------------------------------------------------------- #

def _con_smtp_configurado(esc, monkeypatch):
    from app.modules.notifications import services
    db.session.add(SMTPConfig(server=HOST_SMTP_FICTICIO, port=587,
                              encryption='starttls'))
    db.session.commit()
    monkeypatch.setattr(services, 'send_test_email',
                        lambda **kwargs: {'status': 'success'})


def _con_directorio_simulado(esc, monkeypatch):
    """Directorio activo (`LDAP_*` ficticias) sobre `ldap3` `MOCK_SYNC`."""
    # Import diferido: `directorio_falso` importa constantes de este módulo.
    from tests.directorio_falso import instalar_directorio
    instalar_directorio(monkeypatch)


def _con_acceso_activo(esc, monkeypatch):
    """Acceso `activo` del usuario objetivo en la plataforma (FNC-058); la
    cola RQ queda simulada para el trabajo `revocar`."""
    from app.modules.access.models import PlatformAccessGrant
    from app.modules.access.tipos import ESTADO_ACTIVO, ORIGEN_SOLICITUD
    from app.modules.platforms.tipos import NIVEL_USUARIO
    from app.modules.provisioning import queue
    from tests.provisioning.conftest import ColaFalsa

    acceso = PlatformAccessGrant(
        user_id=esc.objetivo_id, platform_id=esc.plataforma_id,
        level=NIVEL_USUARIO, origin=ORIGEN_SOLICITUD, request_id=1,
        status=ESTADO_ACTIVO)
    acceso.sincronizar_slots()
    db.session.add(acceso)
    db.session.commit()
    esc.acceso_id = acceso.id
    falsa = ColaFalsa()
    monkeypatch.setattr(queue, 'cola', lambda conexion=None, **_: falsa)


# --------------------------------------------------------------------------- #
# Peticiones
# --------------------------------------------------------------------------- #

def _json(datos):
    return lambda esc: {'json': datos}


def _sin_cuerpo(esc):
    return {}


def _zip_respaldo(esc):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archivo:
        archivo.writestr('nexus_config.json', json.dumps({'payload': {}}))
    buffer.seek(0)
    return {'data': {'file': (buffer, 'respaldo.zip')},
            'content_type': 'multipart/form-data'}


def _login_local(esc):
    return {'json': {'email': esc.cuenta_local_email,
                     'password': CONTRASENA_FICTICIA}}


def _cabecera_remota(esc):
    # Las cabeceras Remote-* ya no autentican (FNC-141): el retirado responde 410.
    return {'headers': {'Remote-Email': 'sso@pruebas.local'}}


def _nuevo_usuario(esc):
    return {'json': {'email': 'nuevo@pruebas.local', 'role': ROLE_USER,
                     'area_ids': [esc.area_id]}}


# Contraseña inicial ficticia que cumple la política (FNC-138).
CONTRASENA_ONBOARDING = 'Clave-De-Prueba-2026!x'


def _nueva_cuenta_directorio(esc):
    return {'json': {'uid': 'ana.ruiz', 'email': 'ana.ruiz@pruebas.local',
                     'given_name': 'Ana', 'surname': 'Ruiz',
                     'area_ids': [esc.area_id],
                     'password': CONTRASENA_ONBOARDING}}


def _plataforma_solicitable(esc, monkeypatch):
    """Plataforma del escenario con grupos de ambos niveles (FNC-056)."""
    from app.modules.core.models import Platform
    plataforma = db.session.get(Platform, esc.plataforma_id)
    plataforma.integration_type = 'ldap'
    plataforma.ldap_group_user_dn = 'cn=usuario,ou=grupos,dc=pruebas,dc=local'
    plataforma.ldap_group_admin_dn = 'cn=admin,ou=grupos,dc=pruebas,dc=local'
    db.session.commit()


def _con_solicitud_pendiente(esc, monkeypatch):
    """Solicitud `pendiente` del usuario objetivo en la plataforma solicitable
    (FNC-057); la cola RQ queda simulada para el trabajo `otorgar`."""
    from app.modules.access_requests.models import PlatformAccessRequest
    from app.modules.provisioning import queue
    from tests.provisioning.conftest import ColaFalsa

    _plataforma_solicitable(esc, monkeypatch)
    solicitud = PlatformAccessRequest(user_id=esc.objetivo_id,
                                      platform_id=esc.plataforma_id,
                                      level='usuario', status='pendiente')
    solicitud.sincronizar_slot()
    db.session.add(solicitud)
    db.session.commit()
    esc.solicitud_id = solicitud.id
    falsa = ColaFalsa()
    monkeypatch.setattr(queue, 'cola', lambda conexion=None, **_: falsa)


def _con_trabajo_fallido(esc, monkeypatch):
    """Otorgar `fallido` del usuario objetivo con su acceso `fallido`
    (FNC-062); la cola RQ queda simulada para el aviso del reintento."""
    from app.modules.access.models import PlatformAccessGrant
    from app.modules.access.tipos import ESTADO_FALLIDO, ORIGEN_SOLICITUD
    from app.modules.platforms.tipos import NIVEL_USUARIO
    from app.modules.provisioning import queue
    from app.modules.provisioning.models import ProvisioningJob
    from app.modules.provisioning.tipos import (ESTADO_FALLIDO as
                                                TRABAJO_FALLIDO,
                                                OPERACION_OTORGAR,
                                                PROVEEDOR_LDAP)
    from app.modules.core.models import Platform
    from tests.provisioning.conftest import ColaFalsa

    plataforma = db.session.get(Platform, esc.plataforma_id)
    acceso = PlatformAccessGrant(
        user_id=esc.objetivo_id, platform_id=esc.plataforma_id,
        level=NIVEL_USUARIO, origin=ORIGEN_SOLICITUD, request_id=1,
        status=ESTADO_FALLIDO)
    acceso.sincronizar_slots()
    db.session.add(acceso)
    db.session.flush()
    trabajo = ProvisioningJob(
        operation=OPERACION_OTORGAR, provider=PROVEEDOR_LDAP,
        level=NIVEL_USUARIO, status=TRABAJO_FALLIDO, user_id=esc.objetivo_id,
        platform_id=plataforma.id, area_id=plataforma.area_id,
        access_id=acceso.id, idempotency_key=f'acceso-{acceso.id}-otorgar',
        attempts_count=1, max_attempts=1)
    db.session.add(trabajo)
    db.session.commit()
    esc.trabajo_id = trabajo.id
    falsa = ColaFalsa()
    monkeypatch.setattr(queue, 'cola', lambda conexion=None, **_: falsa)


def _con_conector_noop(esc, monkeypatch):
    """Plataforma del escenario con conector `noop` y su credencial ficticia
    en el entorno de dev (FNC-061)."""
    from app.modules.core.models import Platform
    from tests.connectors.conftest import (HOST_PERMITIDO, SECRETO_FICTICIO,
                                           VARIABLE_CREDENCIAL, crear_conector)

    monkeypatch.setenv('APP_ENV', 'development')
    monkeypatch.setenv('CONNECTOR_ALLOWED_HOSTS', HOST_PERMITIDO)
    monkeypatch.setenv(VARIABLE_CREDENCIAL, SECRETO_FICTICIO)
    plataforma = db.session.get(Platform, esc.plataforma_id)
    plataforma.integration_type = 'conector'
    db.session.commit()
    crear_conector(plataforma)


def _con_conector_independiente(esc, monkeypatch, asociado=False):
    """Conector `noop` con nombre propio (FNC-213), sin plataforma o asociado
    a la del escenario; deja su id en `esc.conector_id`."""
    from app.modules.core.models import Platform
    from tests.connectors.conftest import (HOST_PERMITIDO, SECRETO_FICTICIO,
                                           VARIABLE_CREDENCIAL, crear_conector)

    monkeypatch.setenv('APP_ENV', 'development')
    monkeypatch.setenv('CONNECTOR_ALLOWED_HOSTS', HOST_PERMITIDO)
    monkeypatch.setenv(VARIABLE_CREDENCIAL, SECRETO_FICTICIO)
    plataforma = db.session.get(Platform, esc.plataforma_id)
    esc.conector_id = crear_conector(plataforma if asociado else None).id


def _con_conector_libre(esc, monkeypatch):
    _con_conector_independiente(esc, monkeypatch)


def _con_conector_asociado(esc, monkeypatch):
    _con_conector_independiente(esc, monkeypatch, asociado=True)


def _conector_independiente(esc):
    from tests.connectors.conftest import HOST_PERMITIDO, REFERENCIA
    return {'json': {'name': 'Conector de matriz', 'type': 'noop',
                     'host': HOST_PERMITIDO, 'port': 443, 'params': {},
                     'credential_ref': REFERENCIA}}


def _asociar_a_la_plataforma(esc):
    return {'json': {'platform_id': esc.plataforma_id}}


def _conector_noop(esc):
    from tests.connectors.conftest import HOST_PERMITIDO, REFERENCIA
    return {'json': {'type': 'noop', 'host': HOST_PERMITIDO, 'port': 443,
                     'params': {}, 'credential_ref': REFERENCIA}}


def _nueva_solicitud(esc):
    return {'json': {'platform_id': esc.plataforma_id, 'level': 'usuario'}}


@dataclass(frozen=True)
class Caso:
    metodo: str
    regla: str
    ruta: Callable[[Escenario], str]
    esperado: dict
    peticion: Callable[[Escenario], dict] = _sin_cuerpo
    preparar: Optional[Callable] = None
    nota: str = field(default='')

    @property
    def clave(self):
        return (self.metodo, self.regla)


def _fija(ruta):
    return lambda esc: ruta


def _area(sufijo=''):
    return lambda esc: f'/api/v1/areas/{esc.area_id}{sufijo}'


def _plataforma(sufijo=''):
    return lambda esc: f'/api/v1/platforms/{esc.plataforma_id}{sufijo}'


def _objetivo(sufijo=''):
    return lambda esc: f'/api/v1/users/{esc.objetivo_id}{sufijo}'


A = '/api/v1'

CASOS = (
    # ---- Autenticación (públicas, salvo logout) ----
    Caso('GET', f'{A}/auth/context', _fija(f'{A}/auth/context'), publica()),
    # Sin OIDC configurado en la matriz: vuelven a /login con un error (302).
    Caso('GET', f'{A}/auth/oidc/login', _fija(f'{A}/auth/oidc/login'),
         publica(302)),
    Caso('GET', f'{A}/auth/oidc/callback', _fija(f'{A}/auth/oidc/callback'),
         publica(302)),
    Caso('POST', f'{A}/auth/local', _fija(f'{A}/auth/local'), publica(),
         _login_local),
    Caso('POST', f'{A}/auth/sso', _fija(f'{A}/auth/sso'), publica(410),
         _cabecera_remota, nota='Retirado (ADR-009)'),
    Caso('POST', f'{A}/auth/login', _fija(f'{A}/auth/login'), publica(410),
         _login_local, nota='Retirado (ADR-009): la emergencia usa /auth/local'),
    Caso('POST', f'{A}/auth/logout', _fija(f'{A}/auth/logout'), con_sesion()),
    # Autoservicio de contraseña (públicas: la persona aún no tiene sesión).
    # Sin cuerpo, las de escritura validan y responden 400 sin tocar nada.
    Caso('GET', f'{A}/auth/autoservicio/configuracion',
         _fija(f'{A}/auth/autoservicio/configuracion'), publica()),
    Caso('GET', f'{A}/auth/autoservicio/politica',
         _fija(f'{A}/auth/autoservicio/politica'), publica()),
    *(Caso('POST', f'{A}/auth/autoservicio/{accion}',
           _fija(f'{A}/auth/autoservicio/{accion}'), publica(400))
      for accion in ('mfa/solicitar', 'mfa/verificar', 'cambiar',
                     'solicitar-recuperacion', 'restablecer',
                     'restablecer-mfa')),

    # ---- Lectura (routes.py) ----
    Caso('GET', f'{A}/me', _fija(f'{A}/me'), con_sesion()),
    # Responsiva de usuario (FNC-155): cualquier sesión.
    Caso('GET', f'{A}/responsiva', _fija(f'{A}/responsiva'), con_sesion()),
    Caso('POST', f'{A}/me/firmar-responsiva', _fija(f'{A}/me/firmar-responsiva'),
         con_sesion()),
    Caso('GET', f'{A}/areas', _fija(f'{A}/areas'), con_sesion()),
    Caso('GET', f'{A}/areas/<int:area_id>', _area(), administradores()),
    Caso('GET', f'{A}/platforms', _fija(f'{A}/platforms'), con_sesion()),
    Caso('POST', f'{A}/platforms/<int:platform_id>/visit', _plataforma('/visit'),
         {ANONIMO: 401, ROLE_USER: 404, ROLE_AREA_ADMIN: 200, ROLE_ADMIN: 200},
         nota='FNC-063: el usuario de la matriz no tiene acceso activo; el 200 '
              'con acceso está en tests/authz'),
    Caso('POST', f'{A}/platforms/<int:platform_id>/favorite',
         _plataforma('/favorite'),
         {ANONIMO: 401, ROLE_USER: 404, ROLE_AREA_ADMIN: 200, ROLE_ADMIN: 200},
         nota='FNC-063: el usuario de la matriz no tiene acceso activo; el 200 '
              'con acceso está en tests/authz'),
    Caso('GET', f'{A}/favorites', _fija(f'{A}/favorites'), con_sesion()),
    Caso('GET', f'{A}/users', _fija(f'{A}/users'), administradores()),
    Caso('PUT', f'{A}/users/<int:user_id>/areas', _objetivo('/areas'),
         administradores(), lambda esc: {'json': {'area_ids': [esc.area_id]}}),
    Caso('GET', f'{A}/stats', _fija(f'{A}/stats'), con_sesion()),
    # ---- Inicio (home/api.py, FNC-066) ----
    Caso('GET', f'{A}/home/summary', _fija(f'{A}/home/summary'), con_sesion(),
         nota='Contadores con el alcance del rol (tests/home/test_resumen.py)'),

    # ---- Auditoría (audit/api.py, FNC-060) ----
    Caso('GET', f'{A}/audit', _fija(f'{A}/audit'), con_sesion()),
    Caso('GET', f'{A}/audit/users/<int:user_id>',
         lambda esc: f'{A}/audit/users/{esc.objetivo_id}',
         {ANONIMO: 401, ROLE_USER: 404, ROLE_AREA_ADMIN: 200, ROLE_ADMIN: 200},
         nota='El usuario solo consulta su propio historial: otro id da 404'),
    Caso('GET', f'{A}/audit/platforms/<int:platform_id>',
         lambda esc: f'{A}/audit/platforms/{esc.plataforma_id}',
         administradores()),

    # ---- Accesos (access/api.py, FNC-058) ----
    Caso('GET', f'{A}/me/access', _fija(f'{A}/me/access'), con_sesion()),
    Caso('GET', f'{A}/users/<int:user_id>/access', _objetivo('/access'),
         administradores(),
         nota='Fuera del alcance del admin: 404 (tests/access/test_api.py)'),
    Caso('POST', f'{A}/access/<int:access_id>/revoke',
         lambda esc: f'{A}/access/{esc.acceso_id}/revoke', administradores(),
         _json({'reason': 'Revocación de prueba'}), _con_acceso_activo,
         nota='Área ajena o acceso automático de otro admin: 404'),
    Caso('GET', f'{A}/platforms/<int:platform_id>/access',
         _plataforma('/access'), administradores(),
         nota='DIS-082: plataforma de otra área: 404'),
    Caso('POST', f'{A}/platforms/<int:platform_id>/access',
         _plataforma('/access'), administradores(201),
         lambda esc: {'json': {'user_id': esc.objetivo_id, 'level': 'usuario'}},
         nota='DIS-082: asignación directa; cuenta o plataforma fuera de '
              'alcance: 404 (tests/access/test_platform_access_api.py)'),

    # ---- Áreas (areas/api.py) ----
    Caso('POST', f'{A}/areas', _fija(f'{A}/areas'), administradores(201),
         _json({'name': 'Área nueva de prueba', 'status': 'Inactivo'}),
         nota='FNC-045: el admin de área da de alta áreas'),
    Caso('PUT', f'{A}/areas/<int:area_id>', _area(), administradores(),
         _json({'description': 'Descripción editada'})),
    Caso('DELETE', f'{A}/areas/<int:area_id>',
         lambda esc: f'{A}/areas/{esc.area_vacia_id}', administradores(),
         nota='FNC-045 (P11): el admin da de baja sus áreas'),

    # ---- Escritura (crud.py) ----
    Caso('PUT', f'{A}/areas/<int:area_id>/users', _area('/users'),
         administradores(),
         lambda esc: {'json': {'user_ids': [esc.objetivo_id]}}),
    Caso('POST', f'{A}/platforms', _fija(f'{A}/platforms'), administradores(201),
         lambda esc: {'json': {'name': 'Plataforma nueva de prueba',
                               'description': 'Plataforma de prueba',
                               'area_id': esc.area_id,
                               'integration_type': 'conector'}},
         nota='FNC-046: movida a platforms/api.py; contrato plataformas-integracion'),
    # FNC-046: el admin de área recibe 404 fuera de su área (no 403); se
    # prueba en tests/platforms/test_integracion_y_grupos.py.
    Caso('PUT', f'{A}/platforms/<int:platform_id>', _plataforma(),
         administradores(), _json({'description': 'Descripción editada'}),
         nota='FNC-046: movida a platforms/api.py'),
    Caso('DELETE', f'{A}/platforms/<int:platform_id>', _plataforma(),
         administradores()),
    Caso('PUT', f'{A}/platforms/<int:platform_id>/users', _plataforma('/users'),
         administradores(410),
         lambda esc: {'json': {'user_ids': [esc.objetivo_id]}},
         nota='FNC-065: retirado, responde 410 (la protección por rol se conserva)'),
    Caso('POST', f'{A}/users', _fija(f'{A}/users'), administradores(201),
         _nuevo_usuario),
    Caso('PUT', f'{A}/users/<int:user_id>', _objetivo(), administradores(),
         _json({'name': 'Nombre editado'})),
    Caso('DELETE', f'{A}/users/<int:user_id>', _objetivo(), administradores(),
         nota='FNC-241: el objetivo no tiene accesos ni historial, así que no '
              'pide código; con ellos: 409 `confirmacion_requerida`'),
    Caso('POST', f'{A}/users/<int:user_id>/confirmacion-borrado',
         _objetivo('/confirmacion-borrado'), administradores(),
         nota='FNC-241: código de confirmación de la baja'),
    Caso('PUT', f'{A}/users/<int:user_id>/platforms', _objetivo('/platforms'),
         administradores(410),
         lambda esc: {'json': {'platform_ids': [esc.plataforma_id]}},
         nota='FNC-065: retirado, responde 410 (la protección por rol se conserva)'),
    Caso('PUT', f'{A}/users/<int:user_id>/managed-areas',
         lambda esc: f'{A}/users/{esc.admin_objetivo_id}/managed-areas',
         solo_superadmin(),
         lambda esc: {'json': {'area_ids': [esc.area_id]}},
         nota='FNC-044: solo el superadmin asigna áreas administradas'),
    Caso('POST', f'{A}/users/directory', _fija(f'{A}/users/directory'),
         administradores(201), _nueva_cuenta_directorio,
         _con_directorio_simulado,
         nota='FNC-064 (P2): superadmin y admins (sus áreas) crean cuentas '
              'en OpenLDAP'),
    Caso('GET', f'{A}/users/password-policy',
         _fija(f'{A}/users/password-policy'), administradores(),
         nota='FNC-138: política de la contraseña inicial (contrato v2)'),
    Caso('POST', f'{A}/users/<int:user_id>/credentials',
         _objetivo('/credentials'), solo_superadmin(410), _json({}),
         nota='FNC-161: retirado, responde 410 (la protección por rol se conserva)'),
    Caso('POST', f'{A}/users/<int:user_id>/rotar-contrasena',
         _objetivo('/rotar-contrasena'), solo_superadmin(400), _sin_cuerpo,
         nota='FNC-190: solo superadmin; el objetivo de la matriz es una '
              'cuenta local, así que el superadmin recibe 400 sin tocar nada'),
    Caso('PUT', f'{A}/me/preferences', _fija(f'{A}/me/preferences'),
         con_sesion(), _json({'tour_enabled': False})),
    Caso('GET', f'{A}/users/inactive', _fija(f'{A}/users/inactive'),
         solo_superadmin()),
    Caso('POST', f'{A}/users/purge', _fija(f'{A}/users/purge'),
         solo_superadmin(), _json({'days': 30})),

    # ---- Sistema y notificaciones (admin.py) ----
    Caso('GET', f'{A}/settings', _fija(f'{A}/settings'), con_sesion()),
    Caso('PUT', f'{A}/settings', _fija(f'{A}/settings'), solo_superadmin(),
         _json({'portal_name': 'Portal de prueba'})),
    Caso('GET', f'{A}/smtp', _fija(f'{A}/smtp'), solo_superadmin()),
    Caso('PUT', f'{A}/smtp', _fija(f'{A}/smtp'), solo_superadmin(),
         _json({'server': HOST_SMTP_FICTICIO, 'port': 587})),
    Caso('POST', f'{A}/smtp/test', _fija(f'{A}/smtp/test'), solo_superadmin(),
         _json({'email': 'destino@pruebas.local'}), _con_smtp_configurado),
    Caso('GET', f'{A}/templates', _fija(f'{A}/templates'), solo_superadmin()),
    Caso('PUT', f'{A}/templates/<slug>', _fija(f'{A}/templates/prueba'),
         solo_superadmin(),
         _json({'name': 'Plantilla de prueba', 'subject': 'Asunto'})),
    Caso('GET', f'{A}/notifications', _fija(f'{A}/notifications'), con_sesion()),
    Caso('POST', f'{A}/notifications/read', _fija(f'{A}/notifications/read'),
         con_sesion()),
    Caso('DELETE', f'{A}/notifications', _fija(f'{A}/notifications'),
         con_sesion()),
    Caso('GET', f'{A}/auth-config', _fija(f'{A}/auth-config'),
         solo_superadmin()),
    Caso('PUT', f'{A}/auth-config', _fija(f'{A}/auth-config'),
         solo_superadmin(), _json({}),
         nota='FNC-043: sin campos editables (ADR-004); `{}` no cambia nada'),
    Caso('POST', f'{A}/auth-config/test', _fija(f'{A}/auth-config/test'),
         solo_superadmin(), preparar=_con_directorio_simulado,
         nota='FNC-043: solo la configuración efectiva, sin cuerpo'),
    Caso('GET', f'{A}/backup', _fija(f'{A}/backup'), solo_superadmin()),
    Caso('POST', f'{A}/import/bulk', _fija(f'{A}/import/bulk'), solo_superadmin(),
         _json({'entity': 'areas', 'records': [], 'dry_run': True}),
         nota='Importación masiva: simulación vacía, no crea nada'),
    Caso('GET', f'{A}/import/template/<string:entidad>',
         _fija(f'{A}/import/template/areas'), solo_superadmin()),
    Caso('POST', f'{A}/backup', _fija(f'{A}/backup'), solo_superadmin(),
         _zip_respaldo),
    Caso('GET', f'{A}/directory/search', _fija(f'{A}/directory/search?q=ab'),
         solo_superadmin(), preparar=_con_directorio_simulado),

    # ---- Solicitudes (access_requests/api.py, FNC-056) ----
    Caso('GET', f'{A}/access-requests/catalog',
         _fija(f'{A}/access-requests/catalog'), con_sesion()),
    Caso('POST', f'{A}/access-requests', _fija(f'{A}/access-requests'),
         {ANONIMO: 401, ROLE_USER: 201, ROLE_AREA_ADMIN: 409, ROLE_ADMIN: 403},
         _nueva_solicitud, _plataforma_solicitable,
         nota='RF-03: el admin no solicita en el área que administra (409 '
              'ya_administra_area); el superadmin no solicita (P6)'),
    Caso('GET', f'{A}/access-requests/mine',
         _fija(f'{A}/access-requests/mine'), con_sesion()),

    # ---- Inventario de permisos (access/inventario_api.py, FNC-059) ----
    Caso('GET', f'{A}/access/inventory', _fija(f'{A}/access/inventory'),
         administradores(),
         nota='El usuario no tiene inventario (usa /me/access)'),
    # ---- Aprobaciones (access_requests/api.py, FNC-057) ----
    Caso('GET', f'{A}/access-requests/inbox',
         _fija(f'{A}/access-requests/inbox'), administradores()),
    Caso('GET', f'{A}/access-requests/inbox/stats',
         _fija(f'{A}/access-requests/inbox/stats'), administradores()),
    Caso('POST', f'{A}/access-requests/<int:request_id>/approve',
         lambda esc: f'{A}/access-requests/{esc.solicitud_id}/approve',
         administradores(), _json({}), _con_solicitud_pendiente,
         nota='Área ajena, solicitud de otro admin: 404; propia: 403 '
              '(tests/access_requests/test_approvals.py)'),
    Caso('POST', f'{A}/access-requests/<int:request_id>/reject',
         lambda esc: f'{A}/access-requests/{esc.solicitud_id}/reject',
         administradores(), _json({'reason': 'Motivo de rechazo de prueba'}),
         _con_solicitud_pendiente,
         nota='Motivo obligatorio de 10 a 500 caracteres (RF-06): 422'),
    # ---- Ejecuciones (provisioning/api.py, FNC-062) ----
    Caso('GET', f'{A}/provisioning/jobs', _fija(f'{A}/provisioning/jobs'),
         administradores(),
         nota='El admin solo ve las de sus áreas (tests/provisioning/test_api.py)'),
    Caso('GET', f'{A}/provisioning/jobs/<int:job_id>',
         lambda esc: f'{A}/provisioning/jobs/{esc.trabajo_id}',
         administradores(), preparar=_con_trabajo_fallido,
         nota='Área ajena: 404'),
    Caso('POST', f'{A}/provisioning/jobs/<int:job_id>/retry',
         lambda esc: f'{A}/provisioning/jobs/{esc.trabajo_id}/retry',
         solo_superadmin(), _json({}), _con_trabajo_fallido,
         nota='P10: solo el superadmin reintenta; no fallido: 409'),
    # ---- Conectores (connectors/api.py, FNC-061, SEC-CON-11) ----
    Caso('GET', f'{A}/platforms/<int:platform_id>/connector',
         _plataforma('/connector'), solo_superadmin(),
         preparar=_con_conector_noop, nota='Sin configuración: 404'),
    Caso('PUT', f'{A}/platforms/<int:platform_id>/connector',
         _plataforma('/connector'), solo_superadmin(), _conector_noop,
         _con_conector_noop,
         nota='El admin de área recibe 403 aunque administre el área'),
    Caso('DELETE', f'{A}/platforms/<int:platform_id>/connector',
         _plataforma('/connector'), solo_superadmin(), _json({}),
         _con_conector_noop, nota='Con accesos vigentes: 409'),
    Caso('POST', f'{A}/platforms/<int:platform_id>/connector/test',
         _plataforma('/connector/test'), solo_superadmin(), _json({}),
         _con_conector_noop, nota='Fallo: 200 con result "error" genérico'),
    # ---- Conectores independientes (connectors/api_independientes.py,
    # FNC-213, contrato 1.6) ----
    Caso('GET', f'{A}/connectors', _fija(f'{A}/connectors'),
         solo_superadmin()),
    Caso('POST', f'{A}/connectors', _fija(f'{A}/connectors'),
         solo_superadmin(201), _conector_independiente,
         _con_conector_noop,
         nota='Crea sin plataforma; nombre repetido: 422'),
    Caso('GET', f'{A}/connectors/<int:connector_id>',
         lambda esc: f'{A}/connectors/{esc.conector_id}', solo_superadmin(),
         preparar=_con_conector_libre, nota='Inexistente: 404'),
    Caso('PUT', f'{A}/connectors/<int:connector_id>',
         lambda esc: f'{A}/connectors/{esc.conector_id}', solo_superadmin(),
         _conector_independiente, _con_conector_libre,
         nota='El admin de área recibe 403 aunque administre el área'),
    Caso('DELETE', f'{A}/connectors/<int:connector_id>',
         lambda esc: f'{A}/connectors/{esc.conector_id}', solo_superadmin(),
         _json({}), _con_conector_libre,
         nota='Asociado con accesos vigentes: 409'),
    Caso('PUT', f'{A}/connectors/<int:connector_id>/platform',
         lambda esc: f'{A}/connectors/{esc.conector_id}/platform',
         solo_superadmin(), _asociar_a_la_plataforma, _con_conector_libre,
         nota='Plataforma con otro conector: 409'),
    Caso('DELETE', f'{A}/connectors/<int:connector_id>/platform',
         lambda esc: f'{A}/connectors/{esc.conector_id}/platform',
         solo_superadmin(), _json({}), _con_conector_asociado,
         nota='Sin plataforma: 409'),
    Caso('POST', f'{A}/connectors/<int:connector_id>/test',
         lambda esc: f'{A}/connectors/{esc.conector_id}/test',
         solo_superadmin(), _json({}), _con_conector_asociado,
         nota='Sin plataforma: 409'),
)

# Entradas inválidas: con un rol que pasa la protección, la validación
# responde 400 con el formato estándar de error.
CASOS_400 = (
    ('POST', f'{A}/auth/local', _json({})),
    # POST y PUT /areas con datos inválidos: 422 `validacion` (FNC-045,
    # tests/areas/).
    # FNC-046: un campo vacío es `422 validacion`; el 400 es la lista blanca.
    ('POST', f'{A}/platforms', _json({'user_ids': []})),
    ('PUT', f'{A}/platforms/{{plataforma_id}}', _json({'visits': 0})),
    ('POST', f'{A}/users', _json({'email': ''})),
    ('POST', f'{A}/users/directory', _json({'role': 'usuario'})),
    ('PUT', f'{A}/me/preferences', _json({'refresh_interval': 'no-numero'})),
    ('POST', f'{A}/users/purge', _json({'days': 'no-numero'})),
    ('GET', f'{A}/me/access?status=otro', _sin_cuerpo),
    ('PUT', f'{A}/settings', _json({'portal_identity_type': 'otro'})),
    ('PUT', f'{A}/smtp', _json({'port': 'no-numero'})),
    ('POST', f'{A}/smtp/test', _json({'email': 'sin-arroba'})),
    ('PUT', f'{A}/templates/nueva', _json({'name': ''})),
    ('PUT', f'{A}/auth-config', _json({'ldap_port': 'no-numero'})),
    ('POST', f'{A}/auth-config/test', _json({'ldap_host': HOST_LDAP_FICTICIO})),
    ('POST', f'{A}/backup', _sin_cuerpo),
    ('GET', f'{A}/directory/search?q=a', _sin_cuerpo),
    # FNC-056: la lista blanca va antes del 403 del superadmin.
    ('POST', f'{A}/access-requests', _json({'user_id': 1})),
    ('GET', f'{A}/access-requests/catalog?area_id=x', _sin_cuerpo),
    ('GET', f'{A}/access-requests/mine?per_page=0', _sin_cuerpo),
    ('GET', f'{A}/access-requests/mine?status=otro', _sin_cuerpo),
    ('GET', f'{A}/access/inventory?level=otro', _sin_cuerpo),
    ('GET', f'{A}/access/inventory?per_page=101', _sin_cuerpo),
    ('GET', f'{A}/access-requests/inbox?status=otro', _sin_cuerpo),
    ('GET', f'{A}/access-requests/inbox?per_page=0', _sin_cuerpo),
    ('GET', f'{A}/provisioning/jobs?status=otro', _sin_cuerpo),
    ('GET', f'{A}/provisioning/jobs?per_page=101', _sin_cuerpo),
    # FNC-061: la lista blanca va antes del 409 de plataforma sin conector.
    ('PUT', f'{A}/platforms/{{plataforma_id}}/connector',
     _json({'credential_status': 'ok'})),
)
