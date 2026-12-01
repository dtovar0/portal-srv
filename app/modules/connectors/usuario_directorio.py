"""uid de LDAP de una cuenta para la marca `{usuario}` de los conectores
(FNC-222).

- Se resuelve **al ejecutar** (no al crear el trabajo): el directorio es la
  fuente de verdad y así no se guarda un dato que puede cambiar ni se toca el
  esquema de las solicitudes. Y solo si el conector usa la marca: un conector
  sin `{usuario}` no consulta el directorio.
- Búsqueda exacta por correo (`ClienteDirectorio.buscar_por_correo`) y se usa
  el atributo de `LDAP_USER_ATTR` (`persona.identificador`).
- Sin uid → error claro y nunca el correo como sustituto: directorio sin
  configurar, persona inexistente (`usuario_inexistente`) o ambigua
  (`persona_ambigua`) son permanentes; una falla de red del directorio, si
  `clasificar_error` la considera transitoria, se reintenta.
- El valor devuelto se valida como los demás de las plantillas en el conector.
"""
from app.modules.connectors.base import UsuarioNoResuelto
from app.modules.directory.configuracion import (
    ErrorConfiguracionDirectorio, cargar_configuracion, directorio_activo)
from app.modules.directory.errors import (MOTIVO_DIRECTORIO,
                                          MOTIVO_USUARIO_INEXISTENTE,
                                          Resultado, clasificar_error)
from app.modules.directory.ldap_client import (ClienteDirectorio,
                                               ErrorDirectorio, PersonaAmbigua)
from app.modules.provisioning.providers import permanente, transitorio
from app.modules.provisioning.saneo import (MOTIVO_DIRECTORIO_NO_CONFIGURADO,
                                            MOTIVO_PERSONA_AMBIGUA)


def resolver_uid(correo):
    """uid de LDAP de `correo` o `UsuarioNoResuelto`."""
    if not directorio_activo():
        raise UsuarioNoResuelto(permanente(MOTIVO_DIRECTORIO_NO_CONFIGURADO))
    try:
        persona = ClienteDirectorio(cargar_configuracion()).buscar_por_correo(
            correo)
    except ErrorConfiguracionDirectorio:
        raise UsuarioNoResuelto(
            permanente(MOTIVO_DIRECTORIO_NO_CONFIGURADO)) from None
    except PersonaAmbigua:
        raise UsuarioNoResuelto(permanente(MOTIVO_PERSONA_AMBIGUA)) from None
    except ErrorDirectorio as exc:
        tipo = clasificar_error(exc.causa) if exc.causa is not None else None
        fabrica = (transitorio if tipo is Resultado.ERROR_TRANSITORIO
                   else permanente)
        raise UsuarioNoResuelto(fabrica(MOTIVO_DIRECTORIO)) from None
    uid = (persona.identificador or '').strip() if persona else ''
    if not uid:
        raise UsuarioNoResuelto(permanente(MOTIVO_USUARIO_INEXISTENTE))
    return uid
