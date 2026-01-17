"""Initial schema for Recruiting Copilot

Revision ID: 001
Revises: 
Create Date: 2024-01-17
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '001_initial_schema'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Users table
    op.create_table(
        'users',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('email', sa.String(255), unique=True, nullable=False),
        sa.Column('password_hash', sa.String(255), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('role', sa.String(50), nullable=False, default='recruiter'),
        sa.Column('org_id', sa.String(36), nullable=True),
        sa.Column('is_active', sa.Boolean(), default=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index('ix_users_email', 'users', ['email'])
    op.create_index('ix_users_role', 'users', ['role'])
    
    # Requisitions table
    op.create_table(
        'requisitions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('level', sa.String(50)),
        sa.Column('department', sa.String(100)),
        sa.Column('location', sa.String(255)),
        sa.Column('status', sa.String(50), default='draft'),
        sa.Column('intake_data', sa.JSON()),
        sa.Column('requirements', sa.JSON()),
        sa.Column('jd_draft', sa.JSON()),
        sa.Column('jd_approved', sa.JSON()),
        sa.Column('interview_plan', sa.JSON()),
        sa.Column('scorecards', sa.JSON()),
        sa.Column('hiring_manager_id', sa.String(36)),
        sa.Column('recruiter_id', sa.String(36)),
        sa.Column('created_by', sa.String(36)),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index('ix_requisitions_status', 'requisitions', ['status'])
    op.create_index('ix_requisitions_department', 'requisitions', ['department'])
    
    # Candidates table
    op.create_table(
        'candidates',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('requisition_id', sa.String(36), sa.ForeignKey('requisitions.id')),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('email', sa.String(255)),
        sa.Column('phone', sa.String(50)),
        sa.Column('current_title', sa.String(255)),
        sa.Column('current_company', sa.String(255)),
        sa.Column('linkedin_url', sa.String(500)),
        sa.Column('source', sa.String(50)),
        sa.Column('stage', sa.String(50), default='sourced'),
        sa.Column('resume_text', sa.Text()),
        sa.Column('packet', sa.JSON()),
        sa.Column('interviews', sa.JSON()),
        sa.Column('communication_thread_id', sa.String(255)),
        sa.Column('tags', sa.JSON()),
        sa.Column('stage_history', sa.JSON()),
        sa.Column('sourced_by', sa.String(36)),
        sa.Column('owned_by', sa.String(36)),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index('ix_candidates_email', 'candidates', ['email'])
    op.create_index('ix_candidates_stage', 'candidates', ['stage'])
    op.create_index('ix_candidates_requisition_id', 'candidates', ['requisition_id'])
    
    # Workflow records table
    op.create_table(
        'workflow_records',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('workflow_type', sa.String(50), nullable=False),
        sa.Column('state', sa.String(50), nullable=False),
        sa.Column('candidate_id', sa.String(36)),
        sa.Column('requisition_id', sa.String(36)),
        sa.Column('artifact', sa.JSON()),
        sa.Column('additional_data', sa.JSON()),
        sa.Column('created_by', sa.String(36)),
        sa.Column('approved_by', sa.String(36)),
        sa.Column('approved_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index('ix_workflow_records_state', 'workflow_records', ['state'])
    op.create_index('ix_workflow_records_type', 'workflow_records', ['workflow_type'])
    
    # Audit log table
    op.create_table(
        'audit_logs',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('timestamp', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('action', sa.String(100), nullable=False),
        sa.Column('actor_id', sa.String(36)),
        sa.Column('actor_type', sa.String(50)),
        sa.Column('target_type', sa.String(50)),
        sa.Column('target_id', sa.String(36)),
        sa.Column('workflow_id', sa.String(36)),
        sa.Column('details', sa.JSON()),
        sa.Column('ip_address', sa.String(45)),
        sa.Column('user_agent', sa.String(500)),
    )
    op.create_index('ix_audit_logs_action', 'audit_logs', ['action'])
    op.create_index('ix_audit_logs_actor_id', 'audit_logs', ['actor_id'])
    op.create_index('ix_audit_logs_target_id', 'audit_logs', ['target_id'])
    op.create_index('ix_audit_logs_timestamp', 'audit_logs', ['timestamp'])
    
    # Email drafts table
    op.create_table(
        'email_drafts',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('recipient_email', sa.String(255), nullable=False),
        sa.Column('recipient_name', sa.String(255)),
        sa.Column('subject', sa.String(500), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('email_type', sa.String(50)),
        sa.Column('status', sa.String(50), default='pending'),
        sa.Column('candidate_id', sa.String(36)),
        sa.Column('workflow_id', sa.String(36)),
        sa.Column('created_by', sa.String(36)),
        sa.Column('approved_by', sa.String(36)),
        sa.Column('approved_at', sa.DateTime()),
        sa.Column('sent_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_email_drafts_status', 'email_drafts', ['status'])
    op.create_index('ix_email_drafts_candidate_id', 'email_drafts', ['candidate_id'])


def downgrade() -> None:
    op.drop_table('email_drafts')
    op.drop_table('audit_logs')
    op.drop_table('workflow_records')
    op.drop_table('candidates')
    op.drop_table('requisitions')
    op.drop_table('users')
