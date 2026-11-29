"""Historial de la bandeja (FNC-218, contrato `solicitudes.md` 1.7):
`status=todas` sin filtro de estado y búsqueda `q`."""
from datetime import timedelta

import pytest

from app import db
from app.modules.access_requests.tipos import ESTADO_APROBADA, ESTADO_RECHAZADA
from app.modules.provisioning.reloj import ahora
from tests.access_requests.conftest import RUTA
from tests.access_requests.test_approvals import _ids, pendiente

BANDEJA = f'{RUTA}/inbox'


def _decidir(solicitud, estado):
    solicitud.status = estado
    if estado == ESTADO_RECHAZADA:
        solicitud.rejection_reason = 'Motivo de prueba suficiente.'
    solicitud.sincronizar_slot()
    db.session.commit()
    return solicitud


def test_todas_incluye_los_tres_estados_la_mas_reciente_primero(escena, cliente_como):
    vieja = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                               creada=ahora() - timedelta(hours=3)), ESTADO_APROBADA)
    media = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                               creada=ahora() - timedelta(hours=2)), ESTADO_RECHAZADA)
    nueva = pendiente(escena['usuario'], escena['plataforma'],
                      creada=ahora() - timedelta(hours=1))

    respuesta = cliente_como(escena['admin']).get(f'{BANDEJA}?status=todas')

    assert _ids(respuesta) == [nueva.id, media.id, vieja.id]
    assert respuesta.get_json()['total'] == 3


def test_todas_respeta_el_alcance_del_admin(escena, cliente_como):
    pendiente(escena['ajeno'], escena['de_otra'])
    propia = pendiente(escena['usuario'], escena['plataforma'])

    respuesta = cliente_como(escena['admin']).get(f'{BANDEJA}?status=todas')

    assert _ids(respuesta) == [propia.id]


@pytest.mark.parametrize('texto', ['ANA@', 'contab', 'Ana'])
def test_q_busca_en_correo_nombre_y_plataforma(escena, cliente_como, texto):
    escena['usuario'].nombre = 'Ana Pérez'
    db.session.commit()
    buscada = pendiente(escena['usuario'], escena['plataforma'])
    otra = pendiente(escena['ajeno'], escena['de_otra'])

    respuesta = cliente_como(escena['super']).get(
        f'{BANDEJA}?status=todas&q={texto}')

    assert buscada.id in _ids(respuesta)
    assert otra.id not in _ids(respuesta)


def test_q_trata_comodines_como_texto(escena, cliente_como):
    pendiente(escena['usuario'], escena['plataforma'])

    respuesta = cliente_como(escena['super']).get(f'{BANDEJA}?status=todas&q=%25')

    assert _ids(respuesta) == []


def test_q_se_combina_con_estado_y_area(escena, cliente_como):
    rechazada = _decidir(pendiente(escena['usuario'], escena['plataforma']),
                         ESTADO_RECHAZADA)
    pendiente(escena['usuario'], escena['plataforma'])
    cliente = cliente_como(escena['super'])

    assert _ids(cliente.get(
        f"{BANDEJA}?status=rechazada&area_id={escena['area'].id}&q=ana")) == [rechazada.id]


@pytest.mark.parametrize('consulta', ['status=todo', 'q=' + 'x' * 101, 'q=a%00b'])
def test_parametros_invalidos_dan_400(escena, cliente_como, consulta):
    respuesta = cliente_como(escena['super']).get(f'{BANDEJA}?{consulta}')

    assert respuesta.status_code == 400
    assert respuesta.get_json()['code'] == 'parametro_invalido'


# --- Límite del historial (FNC-218, decisión del dueño 2026-11-28) ----------
# «Todas», «Aprobadas» y «Rechazadas»: últimos 7 días y máximo 50 (lo que se
# alcance primero). «Pendientes» sigue completo.

from app.modules.access_requests.tipos import (  # noqa: E402
    HISTORIAL_DIAS, HISTORIAL_MAXIMO)


@pytest.mark.parametrize('estado', ['todas', ESTADO_APROBADA, ESTADO_RECHAZADA])
def test_historial_solo_los_ultimos_dias(escena, cliente_como, estado):
    destino = ESTADO_RECHAZADA if estado == ESTADO_RECHAZADA else ESTADO_APROBADA
    vieja = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                               creada=ahora() - timedelta(days=HISTORIAL_DIAS, hours=1)), destino)
    reciente = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                                  creada=ahora() - timedelta(days=HISTORIAL_DIAS - 1)), destino)

    respuesta = cliente_como(escena['super']).get(f'{BANDEJA}?status={estado}')

    assert _ids(respuesta) == [reciente.id]
    assert vieja.id not in _ids(respuesta)
    assert respuesta.get_json()['total'] == 1


def test_pendientes_no_tienen_limite_de_dias(escena, cliente_como):
    vieja = pendiente(escena['usuario'], escena['plataforma'],
                      creada=ahora() - timedelta(days=HISTORIAL_DIAS * 4))

    respuesta = cliente_como(escena['super']).get(f'{BANDEJA}?status=pendiente')

    assert _ids(respuesta) == [vieja.id]


@pytest.mark.parametrize('estado', ['todas', ESTADO_APROBADA])
def test_historial_maximo_de_registros(escena, cliente_como, estado):
    extra = 5
    for minuto in range(HISTORIAL_MAXIMO + extra):
        _decidir(pendiente(escena['usuario'], escena['plataforma'],
                           creada=ahora() - timedelta(minutes=minuto + 1)), ESTADO_APROBADA)
    cliente = cliente_como(escena['super'])

    completa = cliente.get(f'{BANDEJA}?status={estado}&per_page=100').get_json()
    assert completa['total'] == HISTORIAL_MAXIMO
    assert len(completa['items']) == HISTORIAL_MAXIMO

    # La última página se corta en el máximo y después no hay más.
    por_pagina = 30
    segunda = cliente.get(f'{BANDEJA}?status={estado}&per_page={por_pagina}&page=2').get_json()
    assert len(segunda['items']) == HISTORIAL_MAXIMO - por_pagina
    tercera = cliente.get(f'{BANDEJA}?status={estado}&per_page={por_pagina}&page=3').get_json()
    assert tercera['items'] == []
    assert tercera['total'] == HISTORIAL_MAXIMO


def test_todas_incluye_pendientes_viejas_y_solo_decididas_recientes(escena, cliente_como):
    """FNC-221 (dueño, 2026-11-29): «Todas» siempre trae todas las pendientes; las
    aprobadas y rechazadas, solo las de los últimos HISTORIAL_DIAS días."""
    viejo = ahora() - timedelta(days=HISTORIAL_DIAS * 4)
    # Una sola pendiente por usuario y plataforma: se crea al final.
    aprobada_vieja = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                                        creada=viejo), ESTADO_APROBADA)
    rechazada_reciente = _decidir(pendiente(escena['usuario'], escena['plataforma'],
                                            creada=ahora() - timedelta(days=1)), ESTADO_RECHAZADA)
    pendiente_vieja = pendiente(escena['usuario'], escena['plataforma'], creada=viejo)

    respuesta = cliente_como(escena['super']).get(f'{BANDEJA}?status=todas')

    assert _ids(respuesta) == [rechazada_reciente.id, pendiente_vieja.id]
    assert aprobada_vieja.id not in _ids(respuesta)
    assert respuesta.get_json()['total'] == 2
