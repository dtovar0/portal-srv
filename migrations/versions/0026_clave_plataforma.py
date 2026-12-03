"""Clave técnica de la plataforma (FNC-236, contrato `plataformas-integracion` 1.6).

- Agrega `platforms.clave` (50), única y NOT NULL: fuente única de lo técnico
  (grupos del directorio y conector de `conectores.yaml`); el nombre queda solo
  como texto visible.
- Relleno de las existentes, en orden de id:
  1. el `cn` del grupo de usuarios guardado, sin el prefijo `app-` ni el sufijo
     de nivel (`-users`, `-user`, `-usuarios`, `-usuario`), si queda con el
     formato de clave (minúsculas, dígitos y `-` sueltos, hasta 50);
  2. si no hay DN o no se puede extraer, el identificador del nombre (ASCII,
     minúsculas, `-` entre palabras), o `plataforma` si no deja nada;
  3. si la clave ya la tiene otra, se agrega `-2`, `-3`... (recortando la base).
- Usa `batch_alter_table` (SQLite recrea la tabla; PostgreSQL y MySQL alteran).
- Las constantes van copiadas aquí (no se importan del código, que puede cambiar).
- Al integrar con la 0025 (`areas.solo_admin`), `down_revision` pasa a `'0025'`.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03
"""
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
PREFIJO_GRUPO = 'app-'
SUFIJOS_NIVEL = ('-usuarios', '-usuario', '-users', '-user')

_CN = re.compile(r'\s*cn\s*=\s*((?:[^,\\]|\\.)+)', re.IGNORECASE)
_CLAVE = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
_NO_IDENTIFICADOR = re.compile(r'[^a-z0-9]+')


def _identificador(texto):
    plano = unicodedata.normalize('NFKD', texto or '')
    plano = plano.encode('ascii', 'ignore').decode('ascii').lower()
    return _NO_IDENTIFICADOR.sub('-', plano).strip('-')


def _del_grupo(dn):
    """Clave que sale del `cn` del grupo de usuarios, o `None`."""
    encontrado = _CN.match(dn or '')
    if not encontrado:
        return None
    cn = encontrado.group(1).strip().lower()
    if cn.startswith(PREFIJO_GRUPO):
        cn = cn[len(PREFIJO_GRUPO):]
    for sufijo in SUFIJOS_NIVEL:
        if cn.endswith(sufijo):
            cn = cn[:-len(sufijo)]
            break
    if len(cn) <= LARGO_CLAVE and _CLAVE.fullmatch(cn):
        return cn
    return None


def clave_inicial(nombre, dn):
    return (_del_grupo(dn)
            or _identificador(nombre)[:LARGO_CLAVE].strip('-')
            or CLAVE_DE_RESPALDO)


def _sin_choque(base, usadas):
    clave, n = base, 1
    while clave in usadas:
        n += 1
        sufijo = f'-{n}'
        clave = base[:LARGO_CLAVE - len(sufijo)].rstrip('-') + sufijo
    return clave


def upgrade() -> None:
    op.add_column(TABLA, sa.Column(COLUMNA, sa.String(LARGO_CLAVE),
                                   nullable=True))
    conexion = op.get_bind()
    filas = conexion.execute(sa.text(
        f'SELECT id, name, ldap_group_user_dn FROM {TABLA} ORDER BY id')).all()
    usadas = set()
    for id_, nombre, dn in filas:
        clave = _sin_choque(clave_inicial(nombre, dn), usadas)
        usadas.add(clave)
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
