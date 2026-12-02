"""event tracker: events, plan items, open items and the change log

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-02 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0018'
down_revision: str | None = '0017'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
S = sqlmodel.sql.sqltypes.AutoString
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        'tracker_event',
        sa.Column('id', S(), nullable=False),
        sa.Column('name', S(), nullable=False),
        sa.Column('client', S(), nullable=False),
        sa.Column('event_date', sa.Date(), nullable=True),
        sa.Column('status', S(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=False),
        sa.Column('created_at', TZ, nullable=False),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'plan_item',
        sa.Column('id', S(), nullable=False),
        sa.Column('event_id', S(), nullable=False),
        sa.Column('area', S(), nullable=False),
        sa.Column('field', S(), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('status', S(), nullable=False),
        sa.Column('last_source', S(), nullable=False),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_id', 'area', 'field', name='uq_plan_item'),
    )
    op.create_index('ix_plan_item_event_id', 'plan_item', ['event_id'])
    op.create_table(
        'open_item',
        sa.Column('id', S(), nullable=False),
        sa.Column('event_id', S(), nullable=False),
        sa.Column('what', sa.Text(), nullable=False),
        sa.Column('who_owes', S(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('chase_count', sa.Integer(), nullable=False),
        sa.Column('status', S(), nullable=False),
        sa.Column('created_at', TZ, nullable=False),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_open_item_event_id', 'open_item', ['event_id'])
    op.create_table(
        'tracker_change',
        sa.Column('id', S(), nullable=False),
        sa.Column('at', TZ, nullable=False),
        sa.Column('event_id', S(), nullable=False),
        sa.Column('source', S(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('fields', JSONB, nullable=False),
        sa.Column('decision', sa.Text(), nullable=False),
        sa.Column('agent_id', S(), nullable=True),
        sa.Column('task_id', S(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tracker_change_at', 'tracker_change', ['at'])
    op.create_index('ix_tracker_change_event_id', 'tracker_change', ['event_id'])


def downgrade() -> None:
    op.drop_index('ix_tracker_change_event_id', table_name='tracker_change')
    op.drop_index('ix_tracker_change_at', table_name='tracker_change')
    op.drop_table('tracker_change')
    op.drop_index('ix_open_item_event_id', table_name='open_item')
    op.drop_table('open_item')
    op.drop_index('ix_plan_item_event_id', table_name='plan_item')
    op.drop_table('plan_item')
    op.drop_table('tracker_event')
