"""Credencial de una entrada de `conectores/conectores.yaml` (FNC-229).

`credencial` admite dos formas:
- **texto**: la referencia del ítem en el gestor de secretos (`.env` en
  desarrollo, Vaultwarden en otros entornos; `credenciales.py`). Es lo de
  FNC-224 y sigue igual.
- **objeto con valores**: `token`, `usuario` y `password` escritos en el propio
  archivo, que es el archivo **real** de cada instalación (fuera de git; el
  repositorio solo lleva la plantilla `conectores.example.yaml`). Combinaciones
  válidas: `{token}`, `{usuario, password}` y `{usuario, token}`.

Reglas:
- Esquema cerrado: una clave desconocida es un error; cada valor es un texto
  de `LARGO_MINIMO_VALOR` (4) a `LARGO_MAXIMO_VALOR` caracteres sin caracteres de control.
- Un valor con la forma `<...>` es de plantilla sin llenar: una entrada activa
  con él está mal configurada; una inactiva solo valida la estructura.
- El valor nunca se muestra: ni en `repr`, ni en los mensajes de problema (que
  solo nombran la clave del campo), ni en el log.
- Hacia el script y los conectores llega el mismo `Credencial` de siempre:
  `secreto` es el `token` (o el `password` si no hay token) y `usuario` el
  `usuario`; así `auth='bearer'` envía el token y `auth='basic'`, usuario y
  secreto.
"""
import re
from dataclasses import dataclass, field

from app.modules.connectors.credenciales import Credencial

CLAVE_TOKEN = 'token'
CLAVE_USUARIO = 'usuario'
CLAVE_PASSWORD = 'password'
CLAVES = (CLAVE_TOKEN, CLAVE_USUARIO, CLAVE_PASSWORD)
LARGO_MINIMO_VALOR = 4  # como LARGO_MINIMO_SECRETO de saneo: menos no se puede ocultar
LARGO_MAXIMO_VALOR = 512
# Combinaciones razonables (conjuntos de claves).
COMBINACIONES = (frozenset({CLAVE_TOKEN}),
                 frozenset({CLAVE_USUARIO, CLAVE_PASSWORD}),
                 frozenset({CLAVE_USUARIO, CLAVE_TOKEN}))
PATRON_PLANTILLA = re.compile(r'<[^<>\r\n]*>')
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')

MENSAJE_COMBINACION = ('`credencial` con valores debe ser `{token}`, '
                       '`{usuario, password}` o `{usuario, token}`.')
MENSAJE_PLANTILLA = ('`credencial` tiene un valor de plantilla sin llenar '
                     '(`<...>`): escribe el real en conectores/conectores.yaml.')


@dataclass(frozen=True)
class CredencialEnValor:
    """Valores escritos en el YAML; ninguno aparece en `repr` ni en `str`."""

    token: str | None = field(default=None, repr=False)
    usuario: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)

    def __repr__(self):
        return '<CredencialEnValor>'

    __str__ = __repr__

    def credencial(self):
        """El `Credencial` que reciben los conectores y el `ctx` del script."""
        return Credencial(secreto=self.token or self.password or '',
                          usuario=self.usuario)

    def con_plantilla_sin_llenar(self):
        return any(es_plantilla(v) for v in self._valores())

    def _valores(self):
        return [v for v in (self.token, self.usuario, self.password) if v]


def es_plantilla(valor):
    return isinstance(valor, str) and bool(
        PATRON_PLANTILLA.fullmatch(valor.strip()))


def _problema_valor(clave, valor):
    if not isinstance(valor, str):
        return f'`credencial.{clave}` debe ser un texto (entre comillas).'
    if len(valor.strip()) < LARGO_MINIMO_VALOR or len(valor) > LARGO_MAXIMO_VALOR:
        return (f'`credencial.{clave}` debe tener entre {LARGO_MINIMO_VALOR} y '
                f'{LARGO_MAXIMO_VALOR} caracteres.')
    if _CONTROL.search(valor):
        return f'`credencial.{clave}` no admite saltos de línea ni controles.'
    return None


def leer_credencial_en_valor(datos):
    """`(CredencialEnValor | None, problemas)` de una credencial en forma de
    objeto. Los mensajes nunca llevan valores ni claves desconocidas."""
    if not datos:
        return None, [MENSAJE_COMBINACION]
    if any(not isinstance(c, str) or c not in CLAVES for c in datos):
        return None, ['`credencial` tiene una clave no admitida (solo '
                      '`token`, `usuario` y `password`).']
    problemas = [m for c, v in datos.items()
                 if (m := _problema_valor(c, v))]
    if problemas:
        return None, problemas
    if frozenset(datos) not in COMBINACIONES:
        return None, [MENSAJE_COMBINACION]
    return CredencialEnValor(**datos), []
