"""email channels: the hub's Gmail mailbox, its channels (Google Groups), threads and messages

Each channel is a group address whose email goes to one agent first. Threads remember their
agent, linked event and colleagues' replies; messages record what happened to each email, so
nothing is handled twice. Nothing existing changes.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-10 16:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0022'
down_revision: str | None = '0021'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TEXT = sqlmodel.sql.sqltypes.AutoString()
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        'email_mailbox',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('address', TEXT, nullable=False, server_default=''),
        sa.Column('history_id', TEXT, nullable=False, server_default=''),
        sa.Column('labels', JSON, nullable=False, server_default='{}'),
        sa.Column('last_checked_at', TZ, nullable=True),
        sa.Column('last_error', TEXT, nullable=False, server_default=''),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_table(
        'email_channel',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('address', TEXT, nullable=False),
        sa.Column('name', TEXT, nullable=False),
        sa.Column('agent_id', TEXT, nullable=False),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('max_per_hour', sa.Integer(), nullable=False, server_default='20'),
        sa.Column('instructions', sa.Text(), nullable=False, server_default=''),
        sa.Column('start_at', TZ, nullable=False),
        sa.Column('fired', JSON, nullable=False, server_default='[]'),
        sa.Column('last_note', TEXT, nullable=False, server_default=''),
        sa.Column('created_at', TZ, nullable=False),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_email_channel_address', 'email_channel', ['address'], unique=True)
    op.create_index('ix_email_channel_agent_id', 'email_channel', ['agent_id'])
    op.create_table(
        'email_thread',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('channel_id', TEXT, nullable=False),
        sa.Column('agent_id', TEXT, nullable=False),
        sa.Column('subject', TEXT, nullable=False, server_default=''),
        sa.Column('event_id', TEXT, nullable=False, server_default=''),
        sa.Column('task_ids', JSON, nullable=False, server_default='[]'),
        sa.Column('notes', JSON, nullable=False, server_default='[]'),
        sa.Column('reply_to', TEXT, nullable=False, server_default=''),
        sa.Column('last_rfc_id', TEXT, nullable=False, server_default=''),
        sa.Column('references', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', TZ, nullable=False),
        sa.Column('updated_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_email_thread_channel_id', 'email_thread', ['channel_id'])
    op.create_table(
        'email_message',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('thread_id', TEXT, nullable=False),
        sa.Column('rfc_id', TEXT, nullable=False, server_default=''),
        sa.Column('channel_id', TEXT, nullable=True),
        sa.Column('sender', TEXT, nullable=False, server_default=''),
        sa.Column('subject', TEXT, nullable=False, server_default=''),
        sa.Column('received_at', TZ, nullable=True),
        sa.Column('outcome', TEXT, nullable=False, server_default='task'),
        sa.Column('note', TEXT, nullable=False, server_default=''),
        sa.Column('task_id', TEXT, nullable=True),
        sa.Column('attachments', JSON, nullable=False, server_default='[]'),
        sa.Column('created_at', TZ, nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_email_message_thread_id', 'email_message', ['thread_id'])
    op.create_index('ix_email_message_rfc_id', 'email_message', ['rfc_id'])
    op.create_index('ix_email_message_outcome', 'email_message', ['outcome'])
    op.create_index('ix_email_message_created_at', 'email_message', ['created_at'])


def downgrade() -> None:
    for name in ('created_at', 'outcome', 'rfc_id', 'thread_id'):
        op.drop_index(f'ix_email_message_{name}', table_name='email_message')
    op.drop_table('email_message')
    op.drop_index('ix_email_thread_channel_id', table_name='email_thread')
    op.drop_table('email_thread')
    op.drop_index('ix_email_channel_agent_id', table_name='email_channel')
    op.drop_index('ix_email_channel_address', table_name='email_channel')
    op.drop_table('email_channel')
    op.drop_table('email_mailbox')
