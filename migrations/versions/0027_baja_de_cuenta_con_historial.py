"""Baja de cuentas con historial y código de confirmación (FNC-241).

- `users.eliminacion_solicitada_at` (DateTime, nulo) y `users.eliminacion_error`
  (String 255, nulo): la cuenta con accesos por revocar queda «eliminación
  pendiente» (inactiva) y, si una revocación falla, aquí queda el motivo.
- `users.deleted_at` (DateTime, nulo) y `users.deleted_email` (String 120,
  nulo): baja lógica de la cuenta con historial; `email` se reescribe y el
  original queda en `deleted_email`. Las cuentas existentes quedan en NULL.
- `user_delete_confirmations`: código de confirmación de la baja (HMAC, no el
  texto), vencimiento e intentos; único por (actor, cuenta) y con
  `ON DELETE CASCADE` hacia ambas cuentas.
- Usa `batch_alter_table` (SQLite recrea la tabla; PostgreSQL y MySQL alteran).
- Las constantes van copiadas aquí (no se importan del código, que puede cambiar).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLA_USUARIOS = 'users'
TABLA = 'user_delete_confirmations'
UNICO = 'uq_user_delete_confirmations_par'
LARGO_ERROR = 255
LARGO_HASH = 64
LARGO_CORREO = 120  # igual que `users.email`


def upgrade() -> None:
    with op.batch_alter_table(TABLA_USUARIOS) as lote:
        lote.add_column(sa.Column('eliminacion_solicitada_at', sa.DateTime(),
                                  nullable=True))
        lote.add_column(sa.Column('eliminacion_error', sa.String(LARGO_ERROR),
                                  nullable=True))
        lote.add_column(sa.Column('deleted_at', sa.DateTime(), nullable=True))
        lote.add_column(sa.Column('deleted_email', sa.String(LARGO_CORREO),
                                  nullable=True))
    op.create_table(
        TABLA,
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('actor_id', sa.Integer(), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=False),
        sa.Column('code_hash', sa.String(LARGO_HASH), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='CASCADE',
                                name='fk_user_delete_confirmations_actor_id'),
        sa.ForeignKeyConstraint(['target_id'], ['users.id'], ondelete='CASCADE',
                                name='fk_user_delete_confirmations_target_id'),
        sa.UniqueConstraint('actor_id', 'target_id', name=UNICO),
    )


def downgrade() -> None:
    op.drop_table(TABLA)
    with op.batch_alter_table(TABLA_USUARIOS) as lote:
        lote.drop_column('deleted_email')
        lote.drop_column('deleted_at')
        lote.drop_column('eliminacion_error')
        lote.drop_column('eliminacion_solicitada_at')
