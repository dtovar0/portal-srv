"""Clave técnica de la plataforma (FNC-236, contrato `plataformas-integracion` 1.6).

- Agrega `platforms.clave` (50), única y NOT NULL: fuente única de lo técnico
  (grupos del directorio y conector de `conectores.yaml`); el nombre queda solo
  como texto visible.
- Relleno: conserva EXACTAMENTE la ligadura actual del conector (FNC-224), que
  es `identificador(name)`. Auditoría de seguridad: tomar la clave del `cn` del
  grupo podía pasarle el conector del YAML a otra plataforma.
  1. clave = identificador del nombre (ASCII, minúsculas, `-` entre palabras),
     recortado a 50; si queda vacío, `plataforma`.
  2. Si dos o más plataformas dan la misma clave base, **todas** las que
     chocan reciben sufijo (`-1`, `-2`... por orden de id) y ninguna se queda
     con la base: la entrada del YAML sigue sin dueño, como antes. El sufijo
     salta las claves ya tomadas.
  3. Las plataformas con sufijo se registran en el log de Alembic (id y clave).
- Los DN guardados no cambian: los grupos del directorio siguen igual.
- Usa `batch_alter_table` (SQLite recrea la tabla; PostgreSQL y MySQL alteran).
- Las constantes van copiadas aquí (no se importan del código, que puede cambiar).
- Al integrar con la 0025 (`areas.solo_admin`), `down_revision` pasa a `'0025'`.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03
"""
import logging
import re
import unicodedata
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0024'  # 0025 al integrar
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLA = 'platforms'
COLUMNA = 'clave'
UNICO = 'uq_platforms_clave'
LARGO_CLAVE = 50
CLAVE_DE_RESPALDO = 'plataforma'

registro = logging.getLogger('alembic.runtime.migration')

_NO_IDENTIFICADOR = re.compile(r'[^a-z0-9]+')


def _identificador(texto):
    plano = unicodedata.normalize('NFKD', texto or '')
    plano = plano.encode('ascii', 'ignore').decode('ascii').lower()
    return _NO_IDENTIFICADOR.sub('-', plano).strip('-')


def clave_base(nombre):
    return (_identificador(nombre)[:LARGO_CLAVE].strip('-')
            or CLAVE_DE_RESPALDO)


def _con_sufijo(base, usadas):
    n = 0
    while True:
        n += 1
        sufijo = f'-{n}'
        clave = base[:LARGO_CLAVE - len(sufijo)].rstrip('-') + sufijo
        if clave not in usadas:
            return clave


def claves_iniciales(filas):
    """`{id: clave}` de `[(id, nombre)]` en orden de id (ver el docstring)."""
    bases = {id_: clave_base(nombre) for id_, nombre in filas}
    cuenta = {}
    for base in bases.values():
        cuenta[base] = cuenta.get(base, 0) + 1
    usadas = {base for base, n in cuenta.items() if n == 1}
    claves = {}
    for id_, _ in filas:
        base = bases[id_]
        if cuenta[base] == 1:
            claves[id_] = base
            continue
        claves[id_] = _con_sufijo(base, usadas)
        usadas.add(claves[id_])
        registro.warning('Plataforma %s: la clave `%s` la daban %s '
                         'plataformas; recibe `%s`.', id_, base, cuenta[base],
                         claves[id_])
    return claves


def upgrade() -> None:
    op.add_column(TABLA, sa.Column(COLUMNA, sa.String(LARGO_CLAVE),
                                   nullable=True))
    conexion = op.get_bind()
    filas = conexion.execute(sa.text(
        f'SELECT id, name FROM {TABLA} ORDER BY id')).all()
    for id_, clave in claves_iniciales(filas).items():
        conexion.execute(sa.text(
            f'UPDATE {TABLA} SET {COLUMNA} = :clave WHERE id = :id'),
            {'clave': clave, 'id': id_})
    with op.batch_alter_table(TABLA) as lote:
        lote.alter_column(COLUMNA, existing_type=sa.String(LARGO_CLAVE),
                          nullable=False)
        lote.create_unique_constraint(UNICO, [COLUMNA])


def downgrade() -> None:
    with op.batch_alter_table(TABLA) as lote:
        lote.drop_constraint(UNICO, type_='unique')
        lote.drop_column(COLUMNA)
