"""devoluciones y proveedores simulados

Revision ID: e5f7b9c1d3a6
Revises: d4e6a8b0c2f4
Create Date: 2026-12-12 10:00:00.000000

Las tablas de DBOS (su propio esquema "dbos") no van aqui: las crea DBOS al lanzarse.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5f7b9c1d3a6'
down_revision: Union[str, Sequence[str], None] = 'd4e6a8b0c2f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'devoluciones',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('thread_id', sa.String(), nullable=False),
        sa.Column('numero_pedido', sa.String(), nullable=False),
        sa.Column('tipo_incidencia', sa.String(), nullable=True),
        sa.Column('importe', sa.Float(), nullable=True),
        sa.Column('aprobado_por', sa.String(), nullable=False),
        sa.Column('supervisor', sa.String(), nullable=True),
        sa.Column('estado', sa.String(), nullable=False),
        sa.Column('motivo', sa.Text(), nullable=True),
        sa.Column('recogida_id', sa.String(), nullable=True),
        sa.Column('pago_id', sa.String(), nullable=True),
        sa.Column('creado_en', sa.DateTime(), nullable=False),
        sa.Column('actualizado_en', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_devoluciones_thread_id', 'devoluciones', ['thread_id'], unique=True)
    op.create_index('ix_devoluciones_numero_pedido', 'devoluciones', ['numero_pedido'])
    op.create_index('ix_devoluciones_estado', 'devoluciones', ['estado'])

    op.create_table(
        'recogidas_simuladas',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('clave_idempotencia', sa.String(), nullable=False),
        sa.Column('numero_pedido', sa.String(), nullable=False),
        sa.Column('transportista', sa.String(), nullable=False),
        sa.Column('estado', sa.String(), nullable=False),
        sa.Column('creado_en', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('clave_idempotencia'),
    )
    op.create_table(
        'pagos_simulados',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('clave_idempotencia', sa.String(), nullable=False),
        sa.Column('numero_pedido', sa.String(), nullable=False),
        sa.Column('importe', sa.Float(), nullable=False),
        sa.Column('creado_en', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('clave_idempotencia'),
    )
    op.create_table(
        'correos_simulados',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('clave_idempotencia', sa.String(), nullable=False),
        sa.Column('destinatario', sa.String(), nullable=False),
        sa.Column('asunto', sa.String(), nullable=False),
        sa.Column('cuerpo', sa.Text(), nullable=False),
        sa.Column('creado_en', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('clave_idempotencia'),
    )


def downgrade() -> None:
    op.drop_table('correos_simulados')
    op.drop_table('pagos_simulados')
    op.drop_table('recogidas_simuladas')
    op.drop_index('ix_devoluciones_estado', table_name='devoluciones')
    op.drop_index('ix_devoluciones_numero_pedido', table_name='devoluciones')
    op.drop_index('ix_devoluciones_thread_id', table_name='devoluciones')
    op.drop_table('devoluciones')
