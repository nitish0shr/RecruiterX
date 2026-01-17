"""
Workflow State Model
Persists workflow instances for tracking and audit.
"""

from datetime import datetime
import uuid

from sqlalchemy import Column, String, Text, DateTime, JSON, Integer
from sqlalchemy.dialects.postgresql import UUID

from .database import Base


class WorkflowRecord(Base):
    """
    Persistent record of a workflow instance.
    
    Workflows track the lifecycle of approval-gated actions
    like sending emails or scheduling interviews.
    """
    __tablename__ = "workflows"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Type and state
    type = Column(String(50), nullable=False)  # WorkflowType enum value
    state = Column(String(50), nullable=False)  # WorkflowState enum value
    
    # Context (what this workflow is about)
    requisition_id = Column(UUID(as_uuid=True))
    candidate_id = Column(UUID(as_uuid=True))
    context_data = Column(JSON, default=dict)  # Additional context
    
    # The generated artifact (email draft, JD, kit, etc.)
    artifact_type = Column(String(50))
    artifact_content = Column(JSON)
    
    # Model info (for audit)
    model_used = Column(String(100))
    prompt_tokens = Column(Integer)
    completion_tokens = Column(Integer)
    
    # Ownership and approval
    created_by = Column(UUID(as_uuid=True))
    approved_by = Column(UUID(as_uuid=True))
    
    # Error tracking
    error_message = Column(Text)
    retry_count = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    submitted_at = Column(DateTime)
    approved_at = Column(DateTime)
    executed_at = Column(DateTime)
    
    def __repr__(self):
        return f"<Workflow {self.id}: {self.type} ({self.state})>"


class AuditLogRecord(Base):
    """
    Persistent audit log entries.
    
    Every action is logged: API calls, approvals, tool executions, etc.
    """
    __tablename__ = "audit_logs"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Action details
    action = Column(String(100), nullable=False)
    actor_id = Column(UUID(as_uuid=True))
    actor_type = Column(String(50))  # user, system, agent
    
    # Target
    target_type = Column(String(50))  # candidate, requisition, workflow
    target_id = Column(UUID(as_uuid=True))
    
    # Data
    input_data = Column(JSON)
    output_data = Column(JSON)
    
    # Request context
    session_id = Column(String(100))
    request_id = Column(String(100))
    
    # Claude API info (if applicable)
    prompt_tokens = Column(Integer)
    completion_tokens = Column(Integer)
    model = Column(String(100))
    
    def __repr__(self):
        return f"<AuditLog {self.id}: {self.action}>"
