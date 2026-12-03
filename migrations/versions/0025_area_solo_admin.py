"""Áreas «solo administradores» (FNC-235).

- Agrega `areas.solo_admin` (Boolean, NOT NULL, por omisión falso): con el
  interruptor activo, el área solo la ven el superadmin y los admins de esa
  área. Las áreas existentes quedan en falso.
- Usa `batch_alter_table` (SQLite recrea la tabla; MySQL y PostgreSQL alteran).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('areas') as lote:
        lote.add_column(sa.Column('solo_admin', sa.Boolean(), nullable=False,
                                  server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('areas') as lote:
        lote.drop_column('solo_admin')
