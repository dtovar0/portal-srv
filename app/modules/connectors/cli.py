"""Comandos de los conectores en código (FNC-224).

- `flask conectores validar`: valida `conectores/conectores.yaml` y sus
  scripts y lista los problemas (código de salida 1 si hay alguno).
- `flask conectores probar <clave> --correo <correo>`: ejecuta `consultar` del
  conector contra el destino real, sin modificar nada. Reemplaza el botón
  «Probar» de la web. Usa el mismo proveedor que el ejecutor (lista blanca,
  credencial del gestor, saneo). La cuenta debe existir en el portal y la
  plataforma con esa clave, en la base de datos. Nunca imprime la credencial
  ni el cuerpo de la respuesta.
"""
import uuid

import click
from flask.cli import AppGroup
from sqlalchemy import func

from app.modules.auth.models import User
from app.modules.connectors import credenciales
from app.modules.connectors.provider import ProveedorConector
from app.modules.connectors.scripts_config import clave_visible
from app.modules.connectors.scripts_catalogo import (MENSAJE_CLAVE_AMBIGUA,
                                                     MENSAJE_SIN_PLATAFORMA,
                                                     clave_de,
                                                     limpiar_catalogo,
                                                     obtener_catalogo,
                                                     plataformas_con_clave)
from app.modules.core.models import Platform
from app.modules.platforms.tipos import NIVEL_USUARIO
from app.modules.provisioning.providers import Operacion
from app.modules.provisioning.saneo import mensaje_de_error
from app.modules.provisioning.tipos import OPERACION_OTORGAR

conectores_cli = AppGroup('conectores',
                          help='Conectores en código (FNC-224).')

PREFIJO_OPERACION = 'prueba-cli-'


def _fallar(mensaje):
    raise click.ClickException(mensaje)


@conectores_cli.command('validar')
def validar():
    """Valida el YAML y los scripts de `conectores/` y lista los problemas."""
    limpiar_catalogo()
    catalogo = obtener_catalogo()
    for clave, entrada in sorted(catalogo.entradas.items()):
        if entrada.problemas:
            estado = 'CON PROBLEMAS'
        elif entrada.activo:
            estado = 'ok (activo)'
        else:
            estado = 'ok (inactivo: solo se validó la estructura)'
        click.echo(f'{clave_visible(clave)}: {estado}')
    problemas = catalogo.problemas()
    problemas += [(clave, MENSAJE_CLAVE_AMBIGUA) for clave in sorted(
        catalogo.entradas) if len(plataformas_con_clave(clave)) > 1]
    sin_plataforma = [clave for clave in sorted(catalogo.entradas)
                      if not plataformas_con_clave(clave)]
    problemas += [(clave, MENSAJE_SIN_PLATAFORMA) for clave in sin_plataforma
                  if catalogo.entradas[clave].activo]
    for clave in sin_plataforma:
        if not catalogo.entradas[clave].activo:
            click.echo(f'  - [{clave_visible(clave)}] Aviso: {MENSAJE_SIN_PLATAFORMA[0].lower()}'
                       f'{MENSAJE_SIN_PLATAFORMA[1:]}')
    for clave, mensaje in problemas:
        click.echo(f'  - {f"[{clave_visible(clave)}] " if clave else ""}{mensaje}', err=True)
    if problemas:
        raise click.ClickException(f'{len(problemas)} problema(s) en '
                                   'conectores.yaml.')
    click.echo(f'{len(catalogo.entradas)} conector(es) válido(s).')


def _plataforma(clave):
    for plataforma in Platform.query.all():
        if clave_de(plataforma) == clave:
            return plataforma
    return None


@conectores_cli.command('probar')
@click.argument('clave')
@click.option('--correo', required=True,
              help='Cuenta del portal sobre la que se consulta.')
def probar(clave, correo):
    """Consulta (sin cambiar nada) el acceso de CORREO en la plataforma CLAVE."""
    limpiar_catalogo()
    entrada = obtener_catalogo().entradas.get(clave)
    if entrada is None:
        _fallar('No hay un conector con esa clave en conectores.yaml.')
    if not entrada.activo:
        _fallar('El conector está inactivo (activo: false).')
    if not entrada.lista:
        _fallar('El conector tiene problemas: ejecuta `flask conectores '
                'validar`.')
    plataforma = _plataforma(clave)
    if plataforma is None:
        _fallar('No existe una plataforma con esa clave en el portal.')
    usuario = User.query.filter(
        func.lower(User.email) == (correo or '').strip().lower()).first()
    if usuario is None:
        _fallar('La cuenta no existe en el portal.')
    credenciales.limpiar_cache()
    identificador = PREFIJO_OPERACION + uuid.uuid4().hex
    resultado = ProveedorConector().consultar(Operacion(
        id_operacion=identificador, clave_idempotencia=identificador,
        operacion=OPERACION_OTORGAR, nivel=NIVEL_USUARIO,
        plataforma_id=plataforma.id, usuario_id=usuario.id))
    if not resultado.exito:
        _fallar('La consulta falló: ' + (mensaje_de_error(
            resultado.resultado, resultado.motivo, resultado.detalle) or ''))
    click.echo('Acceso presente en la plataforma.' if resultado.presente
               else 'Acceso ausente en la plataforma.')
