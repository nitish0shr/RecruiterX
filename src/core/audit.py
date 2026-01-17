"""
Audit Logging System
Comprehensive logging for all agent actions, model outputs, and user approvals.

Every action is logged with:
- Inputs (prompts, tool calls)
- Outputs (model responses, action results)
- Actor identity
- Timestamps
"""

from datetime import datetime
from enum import Enum
from typing import Any, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
import structlog

logger = structlog.get_logger()


class AuditAction(str, Enum):
    """Types of auditable actions."""
    # Workflow lifecycle
    WORKFLOW_CREATED = "workflow_created"
    WORKFLOW_SUBMITTED = "workflow_submitted"
    WORKFLOW_APPROVED = "workflow_approved"
    WORKFLOW_REJECTED = "workflow_rejected"
    WORKFLOW_EXECUTED = "workflow_executed"
    WORKFLOW_FAILED = "workflow_failed"
    WORKFLOW_CANCELLED = "workflow_cancelled"
    
    # Artifact generation
    ARTIFACT_GENERATED = "artifact_generated"
    ARTIFACT_EDITED = "artifact_edited"
    
    # Claude API calls
    CLAUDE_REQUEST = "claude_request"
    CLAUDE_RESPONSE = "claude_response"
    CLAUDE_TOOL_CALL = "claude_tool_call"
    CLAUDE_TOOL_RESULT = "claude_tool_result"
    
    # Candidate actions
    CANDIDATE_CREATED = "candidate_created"
    CANDIDATE_UPDATED = "candidate_updated"
    CANDIDATE_STAGE_CHANGED = "candidate_stage_changed"
    
    # Requisition actions
    REQUISITION_CREATED = "requisition_created"
    REQUISITION_UPDATED = "requisition_updated"
    
    # External integrations
    EMAIL_QUEUED = "email_queued"
    EMAIL_SENT = "email_sent"
    CALENDAR_LOOKUP = "calendar_lookup"
    INTERVIEW_SCHEDULED = "interview_scheduled"
    
    # Safety events
    PERMISSION_DENIED = "permission_denied"
    BLOCKED_ACTION_ATTEMPTED = "blocked_action_attempted"
    
    # User actions
    USER_LOGIN = "user_login"
    USER_APPROVAL = "user_approval"


class AuditLogEntry(BaseModel):
    """A single audit log entry."""
    id: UUID = Field(default_factory=uuid4)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    
    action: AuditAction
    actor_id: Optional[UUID] = None  # User or system
    actor_type: str = "system"  # "user", "system", "agent"
    
    target_type: Optional[str] = None  # "candidate", "requisition", "workflow"
    target_id: Optional[UUID] = None
    
    # Detailed data
    input_data: Optional[dict[str, Any]] = None
    output_data: Optional[dict[str, Any]] = None
    
    # Context
    session_id: Optional[str] = None
    request_id: Optional[str] = None
    
    # For Claude API calls
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    model: Optional[str] = None
    
    class Config:
        use_enum_values = True


class AuditLogger:
    """
    Central audit logging service.
    
    In production, this would write to a persistent store.
    For now, we use structured logging and an in-memory buffer.
    """
    
    def __init__(self):
        self._entries: list[AuditLogEntry] = []
        self._max_buffer_size = 10000
    
    def log(
        self,
        action: AuditAction,
        actor_id: Optional[UUID] = None,
        actor_type: str = "system",
        target_type: Optional[str] = None,
        target_id: Optional[UUID] = None,
        data: Optional[dict[str, Any]] = None,
        input_data: Optional[dict[str, Any]] = None,
        output_data: Optional[dict[str, Any]] = None,
        **kwargs,
    ) -> AuditLogEntry:
        """
        Log an auditable action.
        
        Args:
            action: The type of action being logged
            actor_id: UUID of the user or system performing the action
            actor_type: "user", "system", or "agent"
            target_type: Type of entity being acted upon
            target_id: ID of the target entity
            data: Shorthand for input_data
            input_data: Detailed input/prompt data
            output_data: Detailed output/response data
            **kwargs: Additional fields (prompt_tokens, etc.)
        """
        entry = AuditLogEntry(
            action=action,
            actor_id=actor_id,
            actor_type=actor_type,
            target_type=target_type,
            target_id=target_id,
            input_data=input_data or data,
            output_data=output_data,
            **kwargs,
        )
        
        # Store in buffer
        self._entries.append(entry)
        if len(self._entries) > self._max_buffer_size:
            self._entries = self._entries[-self._max_buffer_size:]
        
        # Also log via structlog for immediate visibility
        logger.info(
            "audit_log",
            action=action.value if isinstance(action, AuditAction) else action,
            actor_id=str(actor_id) if actor_id else None,
            target_type=target_type,
            target_id=str(target_id) if target_id else None,
        )
        
        return entry
    
    def log_claude_request(
        self,
        prompt: str,
        model: str,
        tools: Optional[list] = None,
        actor_id: Optional[UUID] = None,
        request_id: Optional[str] = None,
    ) -> AuditLogEntry:
        """Log a Claude API request."""
        return self.log(
            action=AuditAction.CLAUDE_REQUEST,
            actor_id=actor_id,
            input_data={
                "prompt_preview": prompt[:500] + "..." if len(prompt) > 500 else prompt,
                "tools": [t.get("name") for t in (tools or [])],
            },
            model=model,
            request_id=request_id,
        )
    
    def log_claude_response(
        self,
        response_text: str,
        prompt_tokens: int,
        completion_tokens: int,
        model: str,
        tool_calls: Optional[list] = None,
        actor_id: Optional[UUID] = None,
        request_id: Optional[str] = None,
    ) -> AuditLogEntry:
        """Log a Claude API response."""
        return self.log(
            action=AuditAction.CLAUDE_RESPONSE,
            actor_id=actor_id,
            output_data={
                "response_preview": response_text[:500] + "..." if len(response_text) > 500 else response_text,
                "tool_calls": tool_calls,
            },
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=model,
            request_id=request_id,
        )
    
    def log_tool_call(
        self,
        tool_name: str,
        tool_input: dict,
        actor_id: Optional[UUID] = None,
    ) -> AuditLogEntry:
        """Log a tool call made by Claude."""
        return self.log(
            action=AuditAction.CLAUDE_TOOL_CALL,
            actor_id=actor_id,
            input_data={
                "tool_name": tool_name,
                "tool_input": tool_input,
            },
        )
    
    def log_tool_result(
        self,
        tool_name: str,
        result: Any,
        success: bool = True,
        actor_id: Optional[UUID] = None,
    ) -> AuditLogEntry:
        """Log the result of a tool call."""
        return self.log(
            action=AuditAction.CLAUDE_TOOL_RESULT,
            actor_id=actor_id,
            output_data={
                "tool_name": tool_name,
                "success": success,
                "result_preview": str(result)[:500],
            },
        )
    
    def log_blocked_action(
        self,
        action_name: str,
        actor_id: Optional[UUID] = None,
        reason: str = "",
    ) -> AuditLogEntry:
        """Log an attempt to perform a blocked action."""
        return self.log(
            action=AuditAction.BLOCKED_ACTION_ATTEMPTED,
            actor_id=actor_id,
            input_data={
                "attempted_action": action_name,
                "reason": reason,
            },
        )
    
    def get_entries(
        self,
        action: Optional[AuditAction] = None,
        target_type: Optional[str] = None,
        target_id: Optional[UUID] = None,
        actor_id: Optional[UUID] = None,
        since: Optional[datetime] = None,
        limit: int = 100,
    ) -> list[AuditLogEntry]:
        """Query audit log entries."""
        results = self._entries
        
        if action:
            results = [e for e in results if e.action == action]
        if target_type:
            results = [e for e in results if e.target_type == target_type]
        if target_id:
            results = [e for e in results if e.target_id == target_id]
        if actor_id:
            results = [e for e in results if e.actor_id == actor_id]
        if since:
            results = [e for e in results if e.timestamp >= since]
        
        return results[-limit:]
    
    def get_workflow_history(self, workflow_id: UUID) -> list[AuditLogEntry]:
        """Get all audit entries for a specific workflow."""
        return [
            e for e in self._entries
            if e.target_type == "workflow" and e.target_id == workflow_id
        ]


# Global audit logger instance
_audit_logger: Optional[AuditLogger] = None


def get_audit_logger() -> AuditLogger:
    """Get the global audit logger instance."""
    global _audit_logger
    if _audit_logger is None:
        _audit_logger = AuditLogger()
    return _audit_logger
