"""Código de confirmación de la baja (FNC-241).

Se exige solo si la cuenta tiene accesos o solicitudes; sin nada se borra directo.
"""
from datetime import timedelta

import pytest
from flask import g

from app import db
from app.authz import ROLE_ADMIN, ROLE_USER
from app.modules.auth.models import User
from app.modules.provisioning.reloj import ahora
from app.modules.users import confirmacion_baja as cb
from app.modules.users.models import ConfirmacionBaja
from tests import fabricas
from tests.ayudas_baja import eliminar, llaves_foraneas, pedir_codigo  # noqa: F401

RUTA = '/api/v1/users/{}'


@pytest.fixture
def escena(app, llaves_foraneas):  # noqa: F811
    area = fabricas.crear_area('Finanzas')
    plataforma = fabricas.crear_plataforma(area, 'ERP')
    usuario = fabricas.crear_usuario(ROLE_USER, areas=[area])
    fabricas.crear_acceso(usuario, plataforma, estado='revocado')
    otro = fabricas.crear_usuario(ROLE_USER, areas=[area])
    fabricas.crear_acceso(otro, plataforma, estado='revocado')
    return {'uid': usuario.id, 'otro': otro.id,
            'admin': fabricas.crear_usuario(ROLE_ADMIN),
            'admin2': fabricas.crear_usuario(ROLE_ADMIN)}


def _borrar(cliente, uid, **cuerpo):
    return cliente.delete(RUTA.format(uid), json=cuerpo)


def _existe(uid):
    """La cuenta sigue presente y sin dar de baja."""
    db.session.remove()
    cuenta = db.session.get(User, uid)
    return cuenta is not None and cuenta.deleted_at is None


def test_el_codigo_tiene_6_caracteres_sin_ambiguos(escena, cliente_como):
    r = cliente_como(escena['admin']).post(
        RUTA.format(escena['uid']) + '/confirmacion-borrado')
    cuerpo = r.get_json()
    assert r.status_code == 200
    assert len(cuerpo['codigo']) == 6
    assert not set(cuerpo['codigo']) & set('0O1IL')
    assert cuerpo['expira_en'].endswith('Z')
    assert cuerpo['resumen'] == {'accesos_activos': 0}


def test_con_historial_sin_codigo_pide_confirmacion(escena, cliente_como):
    r = _borrar(cliente_como(escena['admin']), escena['uid'])
    assert r.status_code == 409
    cuerpo = r.get_json()
    assert cuerpo['code'] == 'confirmacion_requerida'
    assert cuerpo['resumen'] == {'accesos_activos': 0}
    assert _existe(escena['uid'])


def test_sin_accesos_ni_historial_se_borra_sin_codigo(app, llaves_foraneas,
                                                      cliente_como):
    usuario = fabricas.crear_usuario(ROLE_USER)
    uid = usuario.id
    r = _borrar(cliente_como(fabricas.crear_usuario(ROLE_ADMIN)), uid)
    assert r.status_code == 200 and r.get_json()['eliminado'] is True
    assert db.session.get(User, uid) is None


def test_codigo_vacio_cuenta_como_falta(escena, cliente_como):
    r = _borrar(cliente_como(escena['admin']), escena['uid'], codigo='')
    assert r.status_code == 409 and r.get_json()['code'] == 'confirmacion_requerida'


def test_codigo_incorrecto_da_422(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    pedir_codigo(cliente, escena['uid'])
    r = _borrar(cliente, escena['uid'], codigo='ZZZZZZ')
    assert r.status_code == 422
    assert r.get_json()['code'] == 'validacion'
    assert 'codigo' in r.get_json()['fields']
    assert _existe(escena['uid'])


def test_codigo_sin_haberlo_pedido_da_422(escena, cliente_como):
    r = _borrar(cliente_como(escena['admin']), escena['uid'], codigo='ABCDEF')
    assert r.status_code == 422


def test_codigo_vencido_da_422(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    codigo = pedir_codigo(cliente, escena['uid'])
    ConfirmacionBaja.query.update(
        {'expires_at': ahora() - timedelta(seconds=1)})
    db.session.commit()
    r = _borrar(cliente, escena['uid'], codigo=codigo)
    assert r.status_code == 422 and 'codigo' in r.get_json()['fields']
    assert _existe(escena['uid'])


def test_codigo_valido_borra_y_no_se_reusa(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    codigo = pedir_codigo(cliente, escena['uid'])
    assert _borrar(cliente, escena['uid'], codigo=codigo).status_code == 200
    assert not _existe(escena['uid'])
    assert ConfirmacionBaja.query.count() == 0


def test_codigo_en_minusculas_y_con_espacios_se_acepta(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    codigo = pedir_codigo(cliente, escena['uid'])
    r = _borrar(cliente, escena['uid'], codigo=f' {codigo.lower()} ')
    assert r.status_code == 200


def test_codigo_reusado_en_otra_baja_da_422(escena, cliente_como):
    """El código de una cuenta no sirve para otra ni para otro actor."""
    cliente = cliente_como(escena['admin'])
    codigo = pedir_codigo(cliente, escena['uid'])
    assert _borrar(cliente, escena['otro'], codigo=codigo).status_code == 422
    g.pop('_login_user', None)  # el contexto de la prueba cachea al usuario
    otro_actor = cliente_como(escena['admin2'])
    assert _borrar(otro_actor, escena['uid'], codigo=codigo).status_code == 422
    assert _existe(escena['uid']) and _existe(escena['otro'])


def test_demasiados_intentos_invalidan_el_codigo(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    codigo = pedir_codigo(cliente, escena['uid'])
    for _ in range(cb.MAX_INTENTOS_CODIGO):
        assert _borrar(cliente, escena['uid'], codigo='ZZZZZZ').status_code == 422
    assert ConfirmacionBaja.query.count() == 0
    # Ni siquiera el código correcto funciona ya.
    assert _borrar(cliente, escena['uid'], codigo=codigo).status_code == 422
    assert _existe(escena['uid'])


def test_pedir_otro_codigo_reemplaza_el_anterior(escena, cliente_como):
    cliente = cliente_como(escena['admin'])
    viejo = pedir_codigo(cliente, escena['uid'])
    nuevo = pedir_codigo(cliente, escena['uid'])
    assert ConfirmacionBaja.query.count() == 1
    if viejo != nuevo:
        assert _borrar(cliente, escena['uid'], codigo=viejo).status_code == 422
    assert _borrar(cliente, escena['uid'], codigo=nuevo).status_code == 200


def test_el_codigo_no_se_guarda_en_claro(escena, cliente_como):
    codigo = pedir_codigo(cliente_como(escena['admin']), escena['uid'])
    fila = ConfirmacionBaja.query.one()
    assert codigo not in fila.code_hash and len(fila.code_hash) == 64


def test_cuerpo_con_campos_extra_da_400(escena, cliente_como):
    r = _borrar(cliente_como(escena['admin']), escena['uid'], otro='x')
    assert r.status_code == 400
