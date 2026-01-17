"""
Workflow Engine
State machine for recruitment workflows with explicit approval gates.

Every workflow follows: Draft → Review → Approved → Execute → Confirmed/Failed
Human approval is required before any candidate-impacting action.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
import structlog

from .audit import AuditLogger, AuditAction
from .permissions import check_permission, PermissionDenied

logger = structlog.get_logger()


class WorkflowState(str, Enum):
    """Workflow states following the approval-gated pattern."""
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    EXECUTING = "executing"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowType(str, Enum):
    """Types of workflows in the recruiting pipeline."""
    JD_GENERATION = "jd_generation"
    OUTREACH_EMAIL = "outreach_email"
    REPLY_EMAIL = "reply_email"
    SCHEDULE_PROPOSAL = "schedule_proposal"
    INTERVIEW_KIT = "interview_kit"
    DEBRIEF_PACKET = "debrief_packet"
    OFFER_DRAFT = "offer_draft"
    CANDIDATE_PACKET = "candidate_packet"


# State transition rules
VALID_TRANSITIONS = {
    WorkflowState.DRAFT: [WorkflowState.PENDING_REVIEW, WorkflowState.CANCELLED],
    WorkflowState.PENDING_REVIEW: [WorkflowState.APPROVED, WorkflowState.DRAFT, WorkflowState.CANCELLED],
    WorkflowState.APPROVED: [WorkflowState.EXECUTING, WorkflowState.CANCELLED],
    WorkflowState.EXECUTING: [WorkflowState.CONFIRMED, WorkflowState.FAILED],
    WorkflowState.CONFIRMED: [],  # Terminal state
    WorkflowState.FAILED: [WorkflowState.DRAFT],  # Can retry
    WorkflowState.CANCELLED: [],  # Terminal state
}


class WorkflowContext(BaseModel):
    """Context data for a workflow instance."""
    requisition_id: Optional[UUID] = None
    candidate_id: Optional[UUID] = None
    additional_data: dict[str, Any] = Field(default_factory=dict)


class WorkflowArtifact(BaseModel):
    """The generated artifact (draft email, JD, kit, etc.)"""
    content_type: str  # "email", "jd", "interview_kit", etc.
    content: dict[str, Any]
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    model_used: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Workflow(BaseModel):
    """
    A workflow instance representing a single unit of work that requires approval.
    
    Example flow:
    1. Agent generates a draft email → state=DRAFT
    2. Submit for review → state=PENDING_REVIEW
    3. Recruiter approves → state=APPROVED
    4. System sends email → state=EXECUTING → CONFIRMED
    """
    id: UUID = Field(default_factory=uuid4)
    type: WorkflowType
    state: WorkflowState = WorkflowState.DRAFT
    
    context: WorkflowContext = Field(default_factory=WorkflowContext)
    artifact: Optional[WorkflowArtifact] = None
    
    # Ownership and approval
    created_by: Optional[UUID] = None
    approved_by: Optional[UUID] = None
    
    # Timestamps
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    approved_at: Optional[datetime] = None
    executed_at: Optional[datetime] = None
    
    # Error tracking
    error_message: Optional[str] = None
    retry_count: int = 0
    
    class Config:
        use_enum_values = True


class WorkflowEngine:
    """
    Orchestrates workflow state transitions with safety checks.
    """
    
    def __init__(self, audit_logger: Optional[AuditLogger] = None):
        self.audit = audit_logger or AuditLogger()
        self._executors: dict[WorkflowType, Callable] = {}
    
    def register_executor(self, workflow_type: WorkflowType, executor: Callable):
        """Register an executor function for a workflow type."""
        self._executors[workflow_type] = executor
    
    def create_workflow(
        self,
        workflow_type: WorkflowType,
        context: WorkflowContext,
        created_by: Optional[UUID] = None,
    ) -> Workflow:
        """Create a new workflow in DRAFT state."""
        workflow = Workflow(
            type=workflow_type,
            context=context,
            created_by=created_by,
        )
        
        self.audit.log(
            action=AuditAction.WORKFLOW_CREATED,
            actor_id=created_by,
            target_type="workflow",
            target_id=workflow.id,
            data={"type": workflow_type, "context": context.model_dump()},
        )
        
        logger.info(
            "workflow_created",
            workflow_id=str(workflow.id),
            type=workflow_type,
        )
        
        return workflow
    
    def set_artifact(self, workflow: Workflow, artifact: WorkflowArtifact) -> Workflow:
        """Set the generated artifact on a workflow."""
        workflow.artifact = artifact
        workflow.updated_at = datetime.utcnow()
        
        self.audit.log(
            action=AuditAction.ARTIFACT_GENERATED,
            actor_id=workflow.created_by,
            target_type="workflow",
            target_id=workflow.id,
            data={"content_type": artifact.content_type},
        )
        
        return workflow
    
    def submit_for_review(self, workflow: Workflow) -> Workflow:
        """Submit workflow for human review."""
        self._transition(workflow, WorkflowState.PENDING_REVIEW)
        
        self.audit.log(
            action=AuditAction.WORKFLOW_SUBMITTED,
            actor_id=workflow.created_by,
            target_type="workflow",
            target_id=workflow.id,
        )
        
        logger.info(
            "workflow_submitted_for_review",
            workflow_id=str(workflow.id),
        )
        
        return workflow
    
    def approve(self, workflow: Workflow, approver_id: UUID) -> Workflow:
        """Approve a workflow for execution."""
        self._transition(workflow, WorkflowState.APPROVED)
        workflow.approved_by = approver_id
        workflow.approved_at = datetime.utcnow()
        
        self.audit.log(
            action=AuditAction.WORKFLOW_APPROVED,
            actor_id=approver_id,
            target_type="workflow",
            target_id=workflow.id,
        )
        
        logger.info(
            "workflow_approved",
            workflow_id=str(workflow.id),
            approver_id=str(approver_id),
        )
        
        return workflow
    
    def reject(self, workflow: Workflow, rejector_id: UUID, reason: str) -> Workflow:
        """Reject a workflow, returning it to DRAFT for revision."""
        self._transition(workflow, WorkflowState.DRAFT)
        workflow.error_message = f"Rejected: {reason}"
        
        self.audit.log(
            action=AuditAction.WORKFLOW_REJECTED,
            actor_id=rejector_id,
            target_type="workflow",
            target_id=workflow.id,
            data={"reason": reason},
        )
        
        logger.info(
            "workflow_rejected",
            workflow_id=str(workflow.id),
            reason=reason,
        )
        
        return workflow
    
    async def execute(self, workflow: Workflow) -> Workflow:
        """
        Execute an approved workflow.
        
        This actually performs the action (send email, update ATS, etc.)
        """
        if workflow.state != WorkflowState.APPROVED:
            raise ValueError(f"Cannot execute workflow in state {workflow.state}")
        
        # Check permissions for this action type
        action_name = self._get_action_name(workflow.type)
        try:
            check_permission(action_name)
        except PermissionDenied as e:
            workflow.state = WorkflowState.FAILED
            workflow.error_message = str(e)
            return workflow
        
        self._transition(workflow, WorkflowState.EXECUTING)
        workflow.executed_at = datetime.utcnow()
        
        executor = self._executors.get(workflow.type)
        if not executor:
            workflow.state = WorkflowState.FAILED
            workflow.error_message = f"No executor registered for {workflow.type}"
            return workflow
        
        try:
            await executor(workflow)
            self._transition(workflow, WorkflowState.CONFIRMED)
            
            self.audit.log(
                action=AuditAction.WORKFLOW_EXECUTED,
                actor_id=workflow.approved_by,
                target_type="workflow",
                target_id=workflow.id,
                data={"result": "success"},
            )
            
            logger.info(
                "workflow_executed",
                workflow_id=str(workflow.id),
                result="success",
            )
            
        except Exception as e:
            self._transition(workflow, WorkflowState.FAILED)
            workflow.error_message = str(e)
            workflow.retry_count += 1
            
            self.audit.log(
                action=AuditAction.WORKFLOW_FAILED,
                actor_id=workflow.approved_by,
                target_type="workflow",
                target_id=workflow.id,
                data={"error": str(e)},
            )
            
            logger.error(
                "workflow_execution_failed",
                workflow_id=str(workflow.id),
                error=str(e),
            )
        
        return workflow
    
    def cancel(self, workflow: Workflow, actor_id: UUID, reason: str) -> Workflow:
        """Cancel a workflow."""
        if workflow.state in [WorkflowState.CONFIRMED, WorkflowState.CANCELLED]:
            raise ValueError(f"Cannot cancel workflow in state {workflow.state}")
        
        self._transition(workflow, WorkflowState.CANCELLED)
        workflow.error_message = f"Cancelled: {reason}"
        
        self.audit.log(
            action=AuditAction.WORKFLOW_CANCELLED,
            actor_id=actor_id,
            target_type="workflow",
            target_id=workflow.id,
            data={"reason": reason},
        )
        
        return workflow
    
    def _transition(self, workflow: Workflow, new_state: WorkflowState):
        """Validate and perform a state transition."""
        valid_next_states = VALID_TRANSITIONS.get(WorkflowState(workflow.state), [])
        
        if new_state not in valid_next_states:
            raise ValueError(
                f"Invalid transition from {workflow.state} to {new_state}. "
                f"Valid transitions: {valid_next_states}"
            )
        
        workflow.state = new_state
        workflow.updated_at = datetime.utcnow()
    
    def _get_action_name(self, workflow_type: WorkflowType) -> str:
        """Map workflow type to permission action name."""
        mapping = {
            WorkflowType.OUTREACH_EMAIL: "send_candidate_email",
            WorkflowType.REPLY_EMAIL: "send_candidate_email",
            WorkflowType.SCHEDULE_PROPOSAL: "schedule_interview",
            WorkflowType.OFFER_DRAFT: "send_offer",
        }
        return mapping.get(workflow_type, "generate_draft")
