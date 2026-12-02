"""Conector de Zabbix 7.2 por JSON-RPC (FNC-224; FNC-227: permisos por LDAP).

Crea y borra usuarios de Zabbix. Los permisos NO se configuran aquí: los da el
grupo del directorio que ya maneja el portal (`app-<clave>-users` /
`app-<clave>-admins`) y el mapeo de grupos LDAP (*User group mapping*) que el
dueño definió en Zabbix. Tras crear al usuario se le pide a Zabbix que lo
aprovisione (`user.provision`), y Zabbix le asigna el rol y los grupos según
su grupo del directorio. El portal mueve el grupo antes de llamar al conector
(FNC-196), así que el mapeo ya ve el grupo correcto.

El inicio de sesión es por LDAP: el usuario se crea sin contraseña, con el uid
de LDAP de la cuenta como `username`, ligado al *user directory* de Zabbix.

`params` (los valida `validar_params`; sin otras claves):

    directorio: "1"    # obligatorio: userdirectoryid del LDAP en Zabbix
                       # (Users → Authentication → LDAP)
    grupo_base: "7"    # opcional: usrgrpid inicial, solo si tu Zabbix exige
                       # un grupo al crear; el aprovisionamiento lo reemplaza

La autenticación es `Authorization: Bearer` con la credencial del YAML (token
de API de un Super admin: `user.create`, `user.provision` y `user.delete` lo
exigen).

«already exists» (solo en `user.create`): si el usuario existente está ligado
al mismo directorio de `params.directorio` se vuelve a aprovisionar y cuenta
como `sin_cambios`; una cuenta local o de otro directorio no se adopta (luego
se borraría al revocar): error permanente. El cambio de nivel lo resuelve el mapeo de Zabbix al
re-aprovisionar (FNC-198 sigue fuera de alcance). Un error JSON-RPC llega con
HTTP 200 y la clave `error`: es un error de la operación; su mensaje y datos
son del tercero y nunca se guardan, solo su código.
"""
import re

from app.modules.provisioning.providers import (ResultadoProveedor,
                                                permanente)
from app.modules.provisioning.saneo import (MOTIVO_HTTP_RECHAZADO,
                                            MOTIVO_RESPUESTA_NO_VALIDA)
from app.modules.provisioning.tipos import (RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)

RUTA = '/api_jsonrpc.php'
PARAMETROS = ('directorio', 'grupo_base')
# Los ids de Zabbix son enteros en texto.
ID_ZABBIX = re.compile(r'[0-9]{1,10}')
# `userdirectoryid` "0": el usuario no está ligado a un directorio (local).
SIN_DIRECTORIO = '0'
YA_EXISTE = 'already exists'
YA_ESTABA = ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
DETALLE_CUENTA_AJENA = 'usuario existente de otro directorio o local'
MENSAJE_ID = 'Debe ser un id de Zabbix (solo dígitos, entre comillas).'
MENSAJE_DESCONOCIDO = 'Campo no admitido.'
MENSAJE_OBLIGATORIO = 'Obligatorio: userdirectoryid del LDAP en Zabbix.'
CREAR = 'user.create'


def validar_params(params):
    """`{campo: mensaje}`; vacío si los `params` son válidos."""
    errores = {clave: MENSAJE_DESCONOCIDO for clave in params
               if clave not in PARAMETROS}
    if params.get('directorio') is None:
        errores['directorio'] = MENSAJE_OBLIGATORIO
    for clave in PARAMETROS:
        valor = params.get(clave)
        if valor is not None and not (isinstance(valor, str)
                                      and ID_ZABBIX.fullmatch(valor)):
            errores[clave] = MENSAJE_ID
    return errores


def _llamar(ctx, metodo, parametros):
    """`(result, None)` de una llamada JSON-RPC o `(None, resultado)` con el
    resultado que termina la operación: error de la API (permanente) o
    «already exists» (`sin_cambios`)."""
    respuesta = ctx.http.solicitar('POST', RUTA, cuerpo={
        'jsonrpc': '2.0', 'method': metodo, 'params': parametros, 'id': 1})
    datos = respuesta.datos
    if not isinstance(datos, dict):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    error = datos.get('error')
    if error is not None:
        codigo = error.get('code') if isinstance(error, dict) else None
        texto = str(error.get('data', '')) if isinstance(error, dict) else ''
        if metodo == CREAR and YA_EXISTE in texto.lower():
            return None, YA_ESTABA
        detalle = 'error de la API' + (
            f' (código {codigo})' if isinstance(codigo, int)
            and not isinstance(codigo, bool) else '')
        return None, permanente(MOTIVO_HTTP_RECHAZADO, detalle)
    if 'result' not in datos:
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return datos['result'], None


def _id_valido(valor):
    return isinstance(valor, str) and bool(ID_ZABBIX.fullmatch(valor))


def _buscar(ctx, salida=('userid',)):
    """`(usuario o None, error)`: `user.get` por nombre de usuario."""
    resultado, error = _llamar(ctx, 'user.get', {
        'filter': {'username': ctx.usuario}, 'output': list(salida)})
    if error is not None:
        return None, error
    if not isinstance(resultado, list):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    if not resultado:
        return None, None
    usuario = resultado[0] if isinstance(resultado[0], dict) else {}
    if not _id_valido(usuario.get('userid')):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return usuario, None


def _aprovisionar(ctx, userid):
    """`user.provision`: Zabbix asigna rol y grupos según su mapeo LDAP."""
    resultado, error = _llamar(ctx, 'user.provision', [userid])
    if error is not None:
        return error
    ids = resultado.get('userids') if isinstance(resultado, dict) else None
    if not isinstance(ids, list) or userid not in ids:
        return permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return None


def otorgar(ctx):
    datos = {'username': ctx.usuario,
             'userdirectoryid': ctx.params['directorio']}
    if ctx.params.get('grupo_base'):
        datos['usrgrps'] = [{'usrgrpid': ctx.params['grupo_base']}]
    resultado, error = _llamar(ctx, CREAR, datos)
    if error is YA_ESTABA:
        return _reaprovisionar_existente(ctx)
    if error is not None:
        return error
    ids = resultado.get('userids') if isinstance(resultado, dict) else None
    if not isinstance(ids, list) or len(ids) != 1 or not _id_valido(ids[0]):
        return permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return _aprovisionar(ctx, ids[0]) or ResultadoProveedor(RESULTADO_EXITOSO)


def _reaprovisionar_existente(ctx):
    """Ya existe: si está ligado al mismo directorio se re-aprovisiona
    (`sin_cambios`); una cuenta local o de otro directorio no se adopta
    (error permanente)."""
    usuario, error = _buscar(ctx, salida=('userid', 'userdirectoryid'))
    if error is not None:
        return error
    if usuario is None:
        return permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    directorio = usuario.get('userdirectoryid')
    if (not _id_valido(directorio) or directorio == SIN_DIRECTORIO
            or directorio != ctx.params['directorio']):
        return permanente(MOTIVO_HTTP_RECHAZADO, DETALLE_CUENTA_AJENA)
    return _aprovisionar(ctx, usuario['userid']) or YA_ESTABA


def consultar(ctx):
    usuario, error = _buscar(ctx)
    if error is not None:
        return error
    return ResultadoProveedor(RESULTADO_EXITOSO, presente=usuario is not None)


def revocar(ctx):
    usuario, error = _buscar(ctx)
    if error is not None:
        return error
    if usuario is None:
        return ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
    _, error = _llamar(ctx, 'user.delete', [usuario['userid']])
    return error or ResultadoProveedor(RESULTADO_EXITOSO)
