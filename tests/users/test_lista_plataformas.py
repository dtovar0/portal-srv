"""FNC-223: `GET /users` trae las plataformas con acceso activo de cada cuenta
(para la columna Plataformas de Gestión > Usuarios), dentro del alcance."""
from app import db
from app.authz import ROLE_ADMIN, ROLE_AREA_ADMIN, ROLE_USER
from tests import fabricas

RUTA = '/api/v1/users'


def _plataformas(respuesta, correo):
    cuenta = next(u for u in respuesta.get_json() if u['email'] == correo)
    return cuenta['platforms']


def _escena():
    finanzas = fabricas.crear_area('Finanzas')
    ventas = fabricas.crear_area('Ventas')
    erp = fabricas.crear_plataforma(finanzas, 'ERP', icon='erp', bg_color='#112233')
    crm = fabricas.crear_plataforma(ventas, 'CRM')
    wiki = fabricas.crear_plataforma(finanzas, 'Wiki')
    ana = fabricas.crear_usuario(ROLE_USER, email='ana@pruebas.local', areas=[finanzas, ventas])
    fabricas.crear_acceso(ana, erp, nivel='admin')
    fabricas.crear_acceso(ana, crm)
    fabricas.crear_acceso(ana, wiki, estado='revocado')
    db.session.commit()
    return finanzas, ana


def test_superadmin_ve_las_plataformas_activas_con_icono_color_y_nivel(app, cliente_como):
    _escena()
    respuesta = cliente_como(fabricas.crear_usuario(ROLE_ADMIN)).get(RUTA)

    assert respuesta.status_code == 200
    plataformas = _plataformas(respuesta, 'ana@pruebas.local')
    assert [p['name'] for p in plataformas] == ['CRM', 'ERP']
    erp = next(p for p in plataformas if p['name'] == 'ERP')
    assert erp == {'id': erp['id'], 'name': 'ERP', 'icon': 'erp', 'bg_color': '#112233', 'level': 'admin'}


def test_admin_de_area_solo_ve_las_plataformas_de_sus_areas(app, cliente_como):
    finanzas, _ = _escena()
    admin = fabricas.crear_usuario(ROLE_AREA_ADMIN, areas_administradas=[finanzas])

    plataformas = _plataformas(cliente_como(admin).get(RUTA), 'ana@pruebas.local')

    assert [p['name'] for p in plataformas] == ['ERP']


def test_sin_accesos_activos_lista_vacia(app, cliente_como):
    fabricas.crear_usuario(ROLE_USER, email='eva@pruebas.local')

    respuesta = cliente_como(fabricas.crear_usuario(ROLE_ADMIN)).get(RUTA)

    assert _plataformas(respuesta, 'eva@pruebas.local') == []
