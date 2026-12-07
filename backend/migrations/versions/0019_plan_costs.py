"""event tracker: supplier and client cost on plan lines, and each event's currency

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-06 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = '0019'
down_revision: str | None = '0018'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.add_column('tracker_event', sa.Column('currency', sqlmodel.sql.sqltypes.AutoString(),
                                             nullable=False, server_default='SGD'))
    op.add_column('plan_item', sa.Column('supplier_cost', MONEY, nullable=True))
    op.add_column('plan_item', sa.Column('client_cost', MONEY, nullable=True))


def downgrade() -> None:
    op.drop_column('plan_item', 'client_cost')
    op.drop_column('plan_item', 'supplier_cost')
    op.drop_column('tracker_event', 'currency')
