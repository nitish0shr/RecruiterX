"""
Permissions and Safety Controls
Enforces hard blocks on disallowed actions and approval requirements.

Key principle: The system can draft, summarize, and propose—but humans decide.
"""

from typing import Optional
from uuid import UUID

import structlog

from .config import get_settings
from .audit import get_audit_logger, AuditAction

logger = structlog.get_logger()


class PermissionDenied(Exception):
    """Raised when an action is blocked by safety policy."""
    pass


class ApprovalRequired(Exception):
    """Raised when an action requires human approval first."""
    pass


class Role:
    """User roles in the recruiting system."""
    ADMIN = "admin"
    RECRUITER = "recruiter"
    COORDINATOR = "coordinator"
    HIRING_MANAGER = "hiring_manager"
    INTERVIEWER = "interviewer"
    READONLY = "readonly"


# Role-based permissions
ROLE_PERMISSIONS = {
    Role.ADMIN: {
        "manage_templates",
        "manage_users",
        "view_all_requisitions",
        "view_all_candidates",
        "approve_workflows",
        "configure_safety_policies",
        "view_audit_logs",
    },
    Role.RECRUITER: {
        "create_requisition",
        "edit_requisition",
        "view_candidates",
        "edit_candidates",
        "approve_workflows",
        "send_communications",
        "schedule_interviews",
        "create_offers",
    },
    Role.COORDINATOR: {
        "view_candidates",
        "schedule_interviews",
        "send_logistics_emails",
        "approve_scheduling_workflows",
    },
    Role.HIRING_MANAGER: {
        "create_requisition",
        "view_own_requisitions",
        "view_own_candidates",
        "approve_jd_workflows",
        "view_interview_kits",
        "view_debrief_packets",
        "approve_offers",
    },
    Role.INTERVIEWER: {
        "view_assigned_interviews",
        "view_interview_kits",
        "submit_feedback",
    },
    Role.READONLY: {
        "view_own_requisitions",
        "view_own_candidates",
    },
}


def check_permission(action: str, actor_id: Optional[UUID] = None) -> bool:
    """
    Check if an action is allowed by safety policy.
    
    Raises:
        PermissionDenied: If the action is blocked
        ApprovalRequired: If the action needs human approval first
    
    Returns:
        True if the action is allowed
    """
    settings = get_settings()
    audit = get_audit_logger()
    
    # Check hard blocks first
    if action in settings.safety.blocked_actions:
        audit.log_blocked_action(
            action_name=action,
            actor_id=actor_id,
            reason="Action is in blocked_actions list",
        )
        logger.warning(
            "blocked_action_attempted",
            action=action,
            actor_id=str(actor_id) if actor_id else None,
        )
        raise PermissionDenied(
            f"Action '{action}' is not allowed. This action could result in "
            "automated hiring decisions, which violates our safety policy. "
            "All candidate-impacting decisions must be made by humans."
        )
    
    # Check if approval is required
    if action in settings.safety.approval_required_actions:
        # This doesn't block, but signals that approval is needed
        logger.info(
            "approval_required_for_action",
            action=action,
        )
        raise ApprovalRequired(
            f"Action '{action}' requires human approval before execution."
        )
    
    # Auto-allowed actions pass through
    if action in settings.safety.auto_allowed_actions:
        return True
    
    # Default: require approval for unknown actions
    logger.warning(
        "unknown_action_defaulting_to_approval",
        action=action,
    )
    raise ApprovalRequired(
        f"Action '{action}' is not in the auto-allowed list and requires approval."
    )


def check_role_permission(
    user_role: str,
    permission: str,
    actor_id: Optional[UUID] = None,
) -> bool:
    """
    Check if a user's role grants a specific permission.
    
    Args:
        user_role: The user's role (e.g., "recruiter")
        permission: The permission to check (e.g., "approve_workflows")
        actor_id: The user's ID for audit logging
    
    Returns:
        True if permitted
    
    Raises:
        PermissionDenied: If the role doesn't have the permission
    """
    role_perms = ROLE_PERMISSIONS.get(user_role, set())
    
    if permission not in role_perms:
        audit = get_audit_logger()
        audit.log(
            action=AuditAction.PERMISSION_DENIED,
            actor_id=actor_id,
            input_data={
                "role": user_role,
                "permission": permission,
            },
        )
        raise PermissionDenied(
            f"Role '{user_role}' does not have permission '{permission}'."
        )
    
    return True


def validate_no_ranking_or_scoring(content: str) -> bool:
    """
    Validate that generated content doesn't contain fit scores or rankings.
    
    This is a safety check to ensure the model doesn't accidentally
    output candidate rankings or scores.
    """
    forbidden_patterns = [
        "fit score",
        "fit_score",
        "candidate ranking",
        "ranked #",
        "rank: ",
        "/100",  # Score patterns
        "score: ",
        "compatibility score",
        "match score",
        "recommendation: hire",
        "recommendation: reject",
        "should hire",
        "should not hire",
        "do not advance",
        "auto-reject",
    ]
    
    content_lower = content.lower()
    for pattern in forbidden_patterns:
        if pattern in content_lower:
            logger.warning(
                "forbidden_pattern_detected",
                pattern=pattern,
            )
            return False
    
    return True


class SafetyValidator:
    """
    Validates model outputs for safety compliance.
    """
    
    def __init__(self):
        self.audit = get_audit_logger()
    
    def validate_candidate_packet(self, packet: dict) -> tuple[bool, list[str]]:
        """
        Validate a generated candidate packet doesn't violate policies.
        
        Returns:
            (is_valid, list_of_issues)
        """
        issues = []
        
        # Check for forbidden fields
        forbidden_fields = ["fit_score", "ranking", "hire_recommendation", "reject_recommendation"]
        for field in forbidden_fields:
            if field in packet:
                issues.append(f"Forbidden field present: {field}")
        
        # Check content for forbidden patterns
        content_str = str(packet)
        if not validate_no_ranking_or_scoring(content_str):
            issues.append("Content contains forbidden scoring/ranking patterns")
        
        return len(issues) == 0, issues
    
    def validate_email_draft(self, email: dict) -> tuple[bool, list[str]]:
        """
        Validate an email draft for safety and compliance.
        """
        issues = []
        
        body = email.get("body", "")
        
        # Check for uncertain claims that should be flagged
        uncertain_phrases = [
            "i assume",
            "i believe you",
            "based on my understanding",
            "if i'm not mistaken",
        ]
        
        body_lower = body.lower()
        for phrase in uncertain_phrases:
            if phrase in body_lower:
                issues.append(f"Contains uncertain claim that should be verified: '{phrase}'")
        
        # Check for promises the system shouldn't make
        forbidden_promises = [
            "guaranteed",
            "you will definitely",
            "we will hire",
            "you're a perfect fit",
        ]
        
        for phrase in forbidden_promises:
            if phrase in body_lower:
                issues.append(f"Contains inappropriate promise: '{phrase}'")
        
        return len(issues) == 0, issues


# Global safety validator
_safety_validator: Optional[SafetyValidator] = None


def get_safety_validator() -> SafetyValidator:
    """Get the global safety validator instance."""
    global _safety_validator
    if _safety_validator is None:
        _safety_validator = SafetyValidator()
    return _safety_validator
