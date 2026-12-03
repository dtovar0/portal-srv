"""Clave técnica de la plataforma (FNC-236): `clave` es la fuente única de lo
técnico (grupos del directorio y conector de `conectores.yaml`); el nombre
visible se puede cambiar sin desligar nada. Contrato `plataformas-integracion` 1.6."""
import pytest

from app import db
from app.modules.connectors.scripts_catalogo import (entrada_en_codigo,
                                                     limpiar_catalogo)
from app.modules.core.models import Platform
from app.modules.platforms.validacion import CLAVE_MAX
from tests import fabricas
from tests.connectors import scripts_apoyo as apoyo
from tests.connectors.conftest import entorno_conector  # noqa: F401
from tests.directorio_falso import instalar_directorio
from tests.directory.conftest import GRUPOS_BASE_DN
from tests.platforms.test_integracion_y_grupos import (  # noqa: F401
    A, PLANTILLA, _alta, admin_de_area, area, superadmin)


def _crear(cliente, area, **campos):
    return cliente.post(f'{A}/platforms', json=_alta(
        area.id, integration_type='conector', **campos))


def test_la_clave_por_omision_sale_del_nombre(superadmin, area):
    r = _crear(superadmin, area, name='Contabilidad General')
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['platform']['clave'] == 'contabilidad-general'


def test_la_clave_enviada_se_guarda(superadmin, area):
    r = _crear(superadmin, area, name='Contabilidad', clave='conta-2')
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['platform']['clave'] == 'conta-2'


@pytest.mark.parametrize('clave', ['Con Espacios', 'MAYUS', '-inicio', 'fin-',
                                   'dos--guiones', 'ñandú', 'a_b', '',
                                   'x' * (CLAVE_MAX + 1), 5])
def test_una_clave_con_formato_invalido_da_422(superadmin, area, clave):
    r = _crear(superadmin, area, clave=clave)
    assert r.status_code == 422, r.get_json()
    assert 'clave' in r.get_json()['fields']


def test_una_clave_repetida_da_409(superadmin, area):
    assert _crear(superadmin, area, name='Uno', clave='igual').status_code == 201
    r = _crear(superadmin, area, name='Dos', clave='igual')
    assert r.status_code == 409
    assert r.get_json()['code'] == 'clave_en_uso'


def test_la_clave_por_omision_repetida_da_409(superadmin, area):
    assert _crear(superadmin, area, name='ERP').status_code == 201
    r = _crear(superadmin, area, name='erp')
    assert r.status_code == 409
    assert r.get_json()['code'] == 'clave_en_uso'


def test_el_superadmin_cambia_la_clave_y_se_avisa_de_los_grupos(superadmin,
                                                                area):
    p = _crear(superadmin, area, name='ERP').get_json()['platform']
    r = superadmin.put(f'{A}/platforms/{p["id"]}', json={'clave': 'erp-nuevo'})
    assert r.status_code == 200, r.get_json()
    datos = r.get_json()
    assert datos['platform']['clave'] == 'erp-nuevo'
    assert [w['code'] for w in datos['warnings']] == ['clave_sin_renombrar_grupos']


def test_reenviar_la_misma_clave_no_avisa(superadmin, area):
    p = _crear(superadmin, area, name='ERP').get_json()['platform']
    r = superadmin.put(f'{A}/platforms/{p["id"]}', json={'clave': 'erp'})
    assert r.status_code == 200
    assert r.get_json()['warnings'] == []


def test_cambiar_la_clave_a_una_ajena_da_409(superadmin, area):
    _crear(superadmin, area, name='Uno', clave='uno')
    p = _crear(superadmin, area, name='Dos', clave='dos').get_json()['platform']
    r = superadmin.put(f'{A}/platforms/{p["id"]}', json={'clave': 'uno'})
    assert r.status_code == 409
    assert r.get_json()['code'] == 'clave_en_uso'


def test_el_admin_de_area_no_cambia_la_clave(admin_de_area, area):
    # Un solo cliente por prueba: `g` de Flask-Login persiste entre peticiones.
    p = fabricas.crear_plataforma(area, nombre='ERP', clave='erp')
    r = admin_de_area.put(f'{A}/platforms/{p.id}', json={'clave': 'otra'})
    assert r.status_code == 403
    assert r.get_json()['code'] == 'clave_solo_superadmin'
    assert db.session.get(Platform, p.id).clave == 'erp'


def test_el_admin_de_area_puede_reenviar_la_clave_actual(admin_de_area, area):
    p = fabricas.crear_plataforma(area, nombre='ERP', clave='erp')
    r = admin_de_area.put(f'{A}/platforms/{p.id}',
                          json={'clave': 'erp', 'name': 'ERP Nuevo'})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['warnings'] == []


def test_cambiar_solo_el_nombre_no_toca_lo_tecnico(superadmin, area):
    p = _crear(superadmin, area, name='ERP').get_json()['platform']
    r = superadmin.put(f'{A}/platforms/{p["id"]}', json={'name': 'ERP Nuevo'})
    assert r.status_code == 200
    assert r.get_json()['platform']['clave'] == 'erp'
    assert r.get_json()['warnings'] == []


def test_el_dn_se_deriva_de_la_clave_y_no_del_nombre(superadmin, area,
                                                     monkeypatch):
    monkeypatch.setenv('LDAP_PLATFORM_GROUP_TEMPLATE', PLANTILLA)
    instalar_directorio(monkeypatch)
    r = superadmin.post(f'{A}/platforms', json=_alta(
        area.id, name='Contabilidad General', clave='conta'))
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['platform']['ldap_group_user_dn'] == \
        f'cn=conta-usuario,ou=finanzas,{GRUPOS_BASE_DN}'


def test_la_derivacion_de_dn_guardada_sin_dn_usa_la_clave(app, area,
                                                          monkeypatch):
    from app.modules.platforms import grupos
    monkeypatch.setenv('LDAP_PLATFORM_GROUP_TEMPLATE', PLANTILLA)
    instalar_directorio(monkeypatch)
    p = fabricas.crear_plataforma(area, nombre='Nombre Visible', clave='tec')
    assert grupos.dn_del_nivel(p, 'usuario') == \
        f'cn=tec-usuario,ou=finanzas,{GRUPOS_BASE_DN}'


def _declarar(monkeypatch, tmp_path, clave):
    ruta, carpeta = apoyo.preparar(
        tmp_path, apoyo.yaml_zabbix(clave=clave, destino=apoyo.HOST,
                                    credencial='pokemon/x-api'))
    monkeypatch.setenv('CONNECTOR_SCRIPTS_FILE', str(ruta))
    monkeypatch.setattr('app.modules.connectors.scripts_cargador.'
                        'CARPETA_SCRIPTS', carpeta)
    limpiar_catalogo()


def test_renombrar_no_desliga_el_conector_del_yaml(superadmin, area,
                                                   entorno_conector,  # noqa: F811
                                                   monkeypatch, tmp_path):
    _declarar(monkeypatch, tmp_path, 'zabbix')
    p = _crear(superadmin, area, name='Zabbix').get_json()['platform']
    plataforma = db.session.get(Platform, p['id'])
    assert entrada_en_codigo(plataforma) is not None

    r = superadmin.put(f'{A}/platforms/{p["id"]}',
                       json={'name': 'Monitoreo de Red'})

    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    assert entrada_en_codigo(db.session.get(Platform, p['id'])) is not None


def test_la_clave_de_un_conector_en_codigo_no_la_pone_un_admin_de_area(
        admin_de_area, area, entorno_conector,  # noqa: F811
        monkeypatch, tmp_path):
    _declarar(monkeypatch, tmp_path, 'zabbix')
    r = _crear(admin_de_area, area, name='Otra', clave='zabbix')
    assert r.status_code == 422
    assert 'clave' in r.get_json()['fields']
    r = _crear(admin_de_area, area, name='Zabbix')  # clave por omisión: igual
    assert r.status_code == 422
    assert 'clave' in r.get_json()['fields']


def test_el_superadmin_si_pone_la_clave_de_un_conector_en_codigo(
        superadmin, area, entorno_conector,  # noqa: F811
        monkeypatch, tmp_path):
    _declarar(monkeypatch, tmp_path, 'zabbix')
    assert _crear(superadmin, area, name='Zabbix').status_code == 201


# --------------------------------------------------------------------------- #
# Auditoría de seguridad (H2, H3, H5)
# --------------------------------------------------------------------------- #

def test_cambiar_la_clave_con_accesos_vigentes_da_409(superadmin, area):
    """H2: las revocaciones irían a otro conector (o a ninguno)."""
    p = fabricas.crear_plataforma(area, nombre='ERP', clave='erp')
    fabricas.crear_acceso(fabricas.crear_usuario(areas=[area]), p,
                          estado='activo')
    r = superadmin.put(f'{A}/platforms/{p.id}', json={'clave': 'otra'})
    assert r.status_code == 409
    assert r.get_json()['code'] == 'plataforma_con_accesos'
    assert db.session.get(Platform, p.id).clave == 'erp'


def test_reenviar_la_misma_clave_con_accesos_no_da_409(superadmin, area):
    p = fabricas.crear_plataforma(area, nombre='ERP', clave='erp')
    fabricas.crear_acceso(fabricas.crear_usuario(areas=[area]), p,
                          estado='activo')
    r = superadmin.put(f'{A}/platforms/{p.id}',
                       json={'clave': 'erp', 'name': 'ERP Nuevo'})
    assert r.status_code == 200, r.get_json()


def _bulk(cliente, area, nombres, dry_run=False):
    return cliente.post(f'{A}/import/bulk', json={
        'entity': 'platforms', 'dry_run': dry_run, 'records': [
            {'nombre': n, 'descripcion': 'd', 'area': a.name}
            for n, a in nombres]})


def test_importar_con_una_clave_existente_toma_una_libre(superadmin, area):
    """H3: antes daba 500 (y el dry_run decía válido)."""
    fabricas.crear_plataforma(area, nombre='Otra cosa', clave='jira')
    seco = _bulk(superadmin, area, [('Jira', area)], dry_run=True)
    real = _bulk(superadmin, area, [('Jira', area)])
    assert seco.status_code == 200 and seco.get_json()['valid'] == 1
    assert real.status_code == 200, real.get_json()
    assert Platform.query.filter_by(name='Jira').one().clave == 'jira-2'


def test_importar_el_mismo_nombre_en_dos_areas_da_claves_distintas(
        superadmin, area):
    otra = fabricas.crear_area('Otra')
    r = _bulk(superadmin, area, [('Jira', area), ('Jira', otra)])
    assert r.status_code == 200, r.get_json()
    claves = sorted(p.clave for p in Platform.query.filter_by(name='Jira'))
    assert claves == ['jira', 'jira-2']


def test_una_carrera_por_la_clave_da_409_y_no_500_al_crear(
        superadmin, area, monkeypatch):
    """H5: otra alta tomó la clave entre la comprobación y el guardado."""
    from app.modules.platforms import api
    fabricas.crear_plataforma(area, nombre='Existente', clave='ocupada')
    monkeypatch.setattr(api, '_clave_resuelta', lambda *a, **k: 'ocupada')
    r = _crear(superadmin, area, name='Nueva')
    assert r.status_code == 409
    assert r.get_json()['code'] == 'clave_en_uso'
    assert Platform.query.count() == 1


def test_una_carrera_por_la_clave_da_409_y_no_500_al_editar(
        superadmin, area, monkeypatch):
    from app.modules.platforms import api
    fabricas.crear_plataforma(area, nombre='Existente', clave='ocupada')
    p = fabricas.crear_plataforma(area, nombre='Mia', clave='mia')
    monkeypatch.setattr(api, '_clave_resuelta', lambda *a, **k: 'ocupada')
    r = superadmin.put(f'{A}/platforms/{p.id}', json={'clave': 'ocupada'})
    assert r.status_code == 409
    assert r.get_json()['code'] == 'clave_en_uso'
    assert db.session.get(Platform, p.id).clave == 'mia'


# --------------------------------------------------------------------------- #
# Mensaje de grupo repetido (pedido del dueño) y sufijos sin claves del YAML
# --------------------------------------------------------------------------- #

def _con_directorio(monkeypatch):
    monkeypatch.setenv('LDAP_PLATFORM_GROUP_TEMPLATE',
                       'cn=app-{plataforma}-{nivel}')
    instalar_directorio(monkeypatch)


def test_dos_zabbix_en_areas_distintas_dan_409_con_el_grupo(superadmin, area,
                                                            monkeypatch):
    _con_directorio(monkeypatch)
    otra = fabricas.crear_area('Otra área')
    fabricas.crear_plataforma(otra, nombre='Zabbix', clave='zabbix')
    r = superadmin.post(f'{A}/platforms', json=_alta(area.id, name='Zabbix'))
    assert r.status_code == 409, r.get_json()
    datos = r.get_json()
    assert datos['code'] == 'clave_en_uso'
    assert datos['message'] == datos['fields']['clave']
    assert '«zabbix»' in datos['message']
    assert 'app-zabbix-users / app-zabbix-admins' in datos['message']
    assert 'aunque sea otra área' in datos['message']
    assert 'Otra área' not in datos['message']  # sin datos de otras áreas


def test_el_mensaje_de_clave_en_uso_omite_los_grupos_sin_directorio(
        superadmin, area):
    fabricas.crear_plataforma(area, nombre='Uno', clave='igual')
    r = _crear(superadmin, area, name='Dos', clave='igual')
    assert r.status_code == 409
    mensaje = r.get_json()['message']
    assert '«igual»' in mensaje and 'directorio' not in mensaje
    assert r.get_json()['fields'] == {'clave': mensaje}


def test_la_clave_en_uso_al_editar_y_en_la_carrera_trae_el_mensaje(
        superadmin, area, monkeypatch):
    from app.modules.platforms import api
    _con_directorio(monkeypatch)
    fabricas.crear_plataforma(area, nombre='Zabbix', clave='zabbix')
    p = fabricas.crear_plataforma(area, nombre='Mia', clave='mia')
    r = superadmin.put(f'{A}/platforms/{p.id}', json={'clave': 'zabbix'})
    assert r.status_code == 409 and 'app-zabbix-users' in r.get_json()['message']
    monkeypatch.setattr(api, '_clave_resuelta', lambda *a, **k: 'zabbix')
    r = superadmin.put(f'{A}/platforms/{p.id}', json={'clave': 'zabbix'})
    assert r.status_code == 409
    assert 'app-zabbix-admins' in r.get_json()['fields']['clave']


def test_un_dn_repetido_marca_el_campo_del_dn_que_choca(superadmin, area,
                                                        monkeypatch):
    _con_directorio(monkeypatch)
    otra = fabricas.crear_area('Otra área')
    fabricas.crear_plataforma(
        otra, nombre='Otra', clave='otra',
        ldap_group_admin_dn=f'cn=app-comun-admins,{GRUPOS_BASE_DN}',
        ldap_group_user_dn=f'cn=app-otra-users,{GRUPOS_BASE_DN}')
    r = superadmin.post(f'{A}/platforms', json=_alta(
        area.id, name='Nueva',
        ldap_group_user_dn=f'cn=app-nueva-users,{GRUPOS_BASE_DN}',
        ldap_group_admin_dn=f'cn=app-comun-admins,{GRUPOS_BASE_DN}'))
    assert r.status_code == 409, r.get_json()
    datos = r.get_json()
    assert datos['code'] == 'grupo_en_uso'
    assert list(datos['fields']) == ['ldap_group_admin_dn']
    assert datos['message'] == (
        'El grupo app-comun-admins ya lo usa otra plataforma (de esta u otra '
        'área); los grupos no pueden repetirse.')
    assert 'Otra' not in datos['message']


def test_clave_unica_salta_las_claves_del_yaml(app, entorno_conector,  # noqa: F811
                                               monkeypatch, tmp_path):
    from app.modules.platforms.grupos import clave_unica
    _declarar(monkeypatch, tmp_path, 'zabbix-2')
    usadas = {'zabbix'}
    assert clave_unica('Zabbix', usadas) == 'zabbix-3'
    assert 'zabbix-3' in usadas
    # Sin choque, la base se conserva aunque sea del YAML (la pone un superadmin).
    assert clave_unica('Zabbix 2', set()) == 'zabbix-2'


def test_la_importacion_masiva_no_toma_un_sufijo_del_yaml(
        superadmin, area, entorno_conector,  # noqa: F811
        monkeypatch, tmp_path):
    _declarar(monkeypatch, tmp_path, 'jira-2')
    fabricas.crear_plataforma(area, nombre='Otra cosa', clave='jira')
    assert _bulk(superadmin, area, [('Jira', area)]).status_code == 200
    assert Platform.query.filter_by(name='Jira').one().clave == 'jira-3'
