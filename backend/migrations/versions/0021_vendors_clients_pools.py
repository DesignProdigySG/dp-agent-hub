"""event tracker: a vendor database, each event's invoicing-app client and budget pool, end dates

Plan lines can name their vendor (`vendor_id`). Events gain the invoicing app's client
(`client_id`), the pool they draw on (`pool_id`, with its name kept as `pool_name`) and an
optional `end_date` for multi-day events. Nothing existing changes.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-10 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0021'
down_revision: str | None = '0020'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TEXT = sqlmodel.sql.sqltypes.AutoString()


def upgrade() -> None:
    for name in ('client_id', 'pool_id', 'pool_name'):
        op.add_column('tracker_event', sa.Column(name, TEXT, nullable=False,
                                                 server_default=''))
    op.add_column('tracker_event', sa.Column('end_date', sa.Date(), nullable=True))
    op.add_column('plan_item', sa.Column('vendor_id', TEXT, nullable=True))
    op.create_index('ix_plan_item_vendor_id', 'plan_item', ['vendor_id'])
    op.create_table(
        'vendor',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('name', TEXT, nullable=False),
        sa.Column('services', JSON, nullable=False, server_default='[]'),
        sa.Column('contact_name', TEXT, nullable=False, server_default=''),
        sa.Column('email', TEXT, nullable=False, server_default=''),
        sa.Column('phone', TEXT, nullable=False, server_default=''),
        sa.Column('website', TEXT, nullable=False, server_default=''),
        sa.Column('payment_terms', TEXT, nullable=False, server_default=''),
        sa.Column('turnaround', TEXT, nullable=False, server_default=''),
        sa.Column('rating', sa.Integer(), nullable=True),
        sa.Column('status', TEXT, nullable=False, server_default='ok'),
        sa.Column('notes', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_vendor_name', 'vendor', ['name'])


def downgrade() -> None:
    op.drop_index('ix_vendor_name', table_name='vendor')
    op.drop_table('vendor')
    op.drop_index('ix_plan_item_vendor_id', table_name='plan_item')
    op.drop_column('plan_item', 'vendor_id')
    for name in ('end_date', 'pool_name', 'pool_id', 'client_id'):
        op.drop_column('tracker_event', name)
