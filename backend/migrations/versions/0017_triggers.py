"""triggers: tasks started by other apps over an incoming webhook

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-27 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0017'
down_revision: str | None = '0016'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        'trigger',
        sa.Column('id', S(), nullable=False),
        sa.Column('agent_id', S(), nullable=False),
        sa.Column('title', S(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('secret_hash', S(), nullable=False),
        sa.Column('max_per_hour', sa.Integer(), nullable=False),
        sa.Column('fired', JSONB, nullable=False),
        sa.Column('seen_keys', JSONB, nullable=False),
        sa.Column('last_fired_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_task_id', S(), nullable=True),
        sa.Column('last_note', S(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_trigger_agent_id', 'trigger', ['agent_id'])


def downgrade() -> None:
    op.drop_index('ix_trigger_agent_id', table_name='trigger')
    op.drop_table('trigger')
