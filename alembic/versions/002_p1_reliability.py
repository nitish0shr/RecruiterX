"""
Alembic Migration for P1 Features
Adds tables for idempotency keys, failed webhooks, and subscriptions.
"""

from alembic import op
import sqlalchemy as sa

# Revision identifiers
revision = '002_p1_reliability'
down_revision = '001_initial_schema'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Idempotency keys table
    op.create_table(
        'idempotency_keys',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('source', sa.String(50), nullable=False, index=True),
        sa.Column('action', sa.String(100), nullable=False, index=True),
        sa.Column('key', sa.String(255), nullable=False, index=True),
        sa.Column('processed_at', sa.DateTime(), nullable=True),
        sa.Column('success', sa.Boolean(), default=True),
        sa.Column('result', sa.Text(), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
    )
    
    # Create composite index for fast lookups
    op.create_index(
        'ix_idempotency_lookup',
        'idempotency_keys',
        ['source', 'action', 'key']
    )
    
    # Failed webhooks (DLQ) table
    op.create_table(
        'failed_webhooks',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('source', sa.String(50), nullable=False, index=True),
        sa.Column('event_type', sa.String(100), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('error_type', sa.String(100), nullable=True),
        sa.Column('retry_count', sa.Integer(), default=0),
        sa.Column('max_retries', sa.Integer(), default=3),
        sa.Column('next_retry_at', sa.DateTime(), nullable=True),
        sa.Column('status', sa.String(20), default='pending'),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_by', sa.String(100), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    
    # Index for retry processing
    op.create_index(
        'ix_dlq_pending',
        'failed_webhooks',
        ['status', 'next_retry_at']
    )
    
    # Graph subscriptions table
    op.create_table(
        'graph_subscriptions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('subscription_id', sa.String(255), nullable=False, unique=True, index=True),
        sa.Column('resource', sa.String(255), nullable=False),
        sa.Column('change_types', sa.String(100), nullable=False),
        sa.Column('notification_url', sa.String(500), nullable=False),
        sa.Column('client_state', sa.String(255), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('renewed_at', sa.DateTime(), nullable=True),
    )
    
    # Index for renewal queries
    op.create_index(
        'ix_subscriptions_expiry',
        'graph_subscriptions',
        ['expires_at']
    )


def downgrade() -> None:
    op.drop_table('graph_subscriptions')
    op.drop_table('failed_webhooks')
    op.drop_table('idempotency_keys')
