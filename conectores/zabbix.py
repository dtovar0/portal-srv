"""Conector de Zabbix 7.2 por JSON-RPC (FNC-224; antes, `params` del tipo `api`
de FNC-222).

Crea y borra usuarios de Zabbix. El inicio de sesión es por LDAP, así que el
usuario se crea sin contraseña, con el uid de LDAP de la cuenta como
`username`.

`params` (lo valida `validar_params`; sin otras claves):

    por_nivel:
      usuario: {rol: "1", grupo: "7"}   # roleid y usrgrpid de Zabbix
      admin:   {rol: "3", grupo: "9"}

La autenticación es `Authorization: Bearer` con la credencial del YAML (token
de API). «already exists» cuenta como `sin_cambios` solo si el usuario
existente ya tiene el rol y el grupo del nivel (no se adopta una cuenta ajena
con otro rol, que luego se borraría al revocar); si no, error permanente. No
cubre el cambio de nivel (FNC-198). Un error JSON-RPC llega con HTTP 200 y la clave `error`: es un error
de la operación. El mensaje y los datos del error son del tercero y nunca se
guardan; solo su código.
"""
import re

from app.modules.provisioning.providers import (ResultadoProveedor,
                                                permanente)
from app.modules.provisioning.saneo import (MOTIVO_HTTP_RECHAZADO,
                                            MOTIVO_RESPUESTA_NO_VALIDA,
                                            MOTIVO_VALOR_NO_VALIDO)
from app.modules.provisioning.tipos import (RESULTADO_EXITOSO,
                                            RESULTADO_SIN_CAMBIOS)

RUTA = '/api_jsonrpc.php'
NIVELES = ('usuario', 'admin')
CAMPOS_NIVEL = ('rol', 'grupo')
# Los ids de Zabbix son enteros en texto.
ID_ZABBIX = re.compile(r'[0-9]{1,10}')
YA_EXISTE = 'already exists'
YA_ESTABA = ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
DETALLE_OTRO_ROL = 'usuario existente con otro rol o grupo'
MENSAJE_POR_NIVEL = ('Debe declarar `usuario` y `admin`, cada uno con `rol` y '
                     '`grupo`: ids de Zabbix (solo dígitos, entre comillas).')
MENSAJE_DESCONOCIDO = 'Campo no admitido.'


def validar_params(params):
    """`{campo: mensaje}`; vacío si los `params` son válidos."""
    errores = {clave: MENSAJE_DESCONOCIDO for clave in params
               if clave != 'por_nivel'}
    por_nivel = params.get('por_nivel')
    if not isinstance(por_nivel, dict) or set(por_nivel) != set(NIVELES) or any(
            not isinstance(por_nivel[n], dict)
            or set(por_nivel[n]) != set(CAMPOS_NIVEL)
            or not all(isinstance(v, str) and ID_ZABBIX.fullmatch(v)
                       for v in por_nivel[n].values())
            for n in NIVELES):
        errores['por_nivel'] = MENSAJE_POR_NIVEL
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
        if YA_EXISTE in texto.lower():
            return None, YA_ESTABA
        detalle = 'error de la API' + (
            f' (código {codigo})' if isinstance(codigo, int)
            and not isinstance(codigo, bool) else '')
        return None, permanente(MOTIVO_HTTP_RECHAZADO, detalle)
    if 'result' not in datos:
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return datos['result'], None


def _buscar(ctx):
    """`(userid o None, error)`: `user.get` por nombre de usuario."""
    resultado, error = _llamar(ctx, 'user.get', {
        'filter': {'username': ctx.usuario}, 'output': ['userid']})
    if error is not None:
        return None, error
    if not isinstance(resultado, list):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    if not resultado:
        return None, None
    userid = resultado[0].get('userid') if isinstance(resultado[0], dict) else None
    if not isinstance(userid, str) or not ID_ZABBIX.fullmatch(userid):
        return None, permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    return userid, None


def otorgar(ctx):
    nivel = ctx.params['por_nivel'].get(ctx.nivel)
    if nivel is None:
        return permanente(MOTIVO_VALOR_NO_VALIDO)
    _, error = _llamar(ctx, 'user.create', {
        'username': ctx.usuario, 'roleid': nivel['rol'],
        'usrgrps': [{'usrgrpid': nivel['grupo']}]})
    if error is YA_ESTABA:
        return _verificar_existente(ctx, nivel)
    return error or ResultadoProveedor(RESULTADO_EXITOSO)


def _verificar_existente(ctx, nivel):
    """`sin_cambios` si el usuario existente tiene el rol y el grupo del nivel."""
    resultado, error = _llamar(ctx, 'user.get', {
        'filter': {'username': ctx.usuario},
        'output': ['userid', 'roleid'], 'selectUsrgrps': ['usrgrpid']})
    if error is not None:
        return error
    if not isinstance(resultado, list) or len(resultado) != 1 or not isinstance(
            resultado[0], dict):
        return permanente(MOTIVO_RESPUESTA_NO_VALIDA)
    usuario = resultado[0]
    grupos = usuario.get('usrgrps')
    ids = {g.get('usrgrpid') for g in grupos if isinstance(g, dict)} if (
        isinstance(grupos, list)) else set()
    if usuario.get('roleid') == nivel['rol'] and nivel['grupo'] in ids:
        return YA_ESTABA
    return permanente(MOTIVO_HTTP_RECHAZADO, DETALLE_OTRO_ROL)


def consultar(ctx):
    userid, error = _buscar(ctx)
    if error is not None:
        return error
    return ResultadoProveedor(RESULTADO_EXITOSO, presente=userid is not None)


def revocar(ctx):
    userid, error = _buscar(ctx)
    if error is not None:
        return error
    if userid is None:
        return ResultadoProveedor(RESULTADO_SIN_CAMBIOS)
    _, error = _llamar(ctx, 'user.delete', [userid])
    return error or ResultadoProveedor(RESULTADO_EXITOSO)
