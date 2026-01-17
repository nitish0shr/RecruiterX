"""
Approvals API Routes
Handles the approval queue for emails and other gated actions.
"""

from uuid import UUID
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import structlog

from ...services.communications import get_communications_service
from ...adapters.factory import get_email_adapter

logger = structlog.get_logger()
router = APIRouter()


class ApproveRequest(BaseModel):
    """Request body for approving an item."""
    approver_id: str


class RejectRequest(BaseModel):
    """Request body for rejecting an item."""
    rejector_id: str
    reason: str


@router.get("/emails")
async def list_pending_emails():
    """
    List all emails pending approval.
    
    Returns drafts that need human review before sending.
    """
    service = get_communications_service()
    
    try:
        pending = await service.get_pending_approvals()
        return {
            "status": "success",
            "count": len(pending),
            "emails": [
                {
                    "id": draft.id,
                    "recipient_email": draft.recipient_email,
                    "recipient_name": draft.recipient_name,
                    "subject": draft.subject,
                    "body": draft.body[:200] + "..." if len(draft.body) > 200 else draft.body,
                    "email_type": draft.email_type,
                    "created_at": draft.created_at.isoformat(),
                }
                for draft in pending
            ],
        }
    except Exception as e:
        logger.error("list_pending_emails_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/emails/{draft_id}")
async def get_email_draft(draft_id: str):
    """
    Get full details of a specific email draft.
    """
    adapter = get_email_adapter()
    
    draft = await adapter.get_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    
    return {
        "status": "success",
        "draft": {
            "id": draft.id,
            "recipient_email": draft.recipient_email,
            "recipient_name": draft.recipient_name,
            "subject": draft.subject,
            "body": draft.body,
            "email_type": draft.email_type,
            "status": draft.status,
            "created_at": draft.created_at.isoformat(),
        },
    }


@router.post("/emails/{draft_id}/approve")
async def approve_email(draft_id: str, request: ApproveRequest):
    """
    Approve an email for sending.
    
    This is the human approval step required for all outbound emails.
    """
    service = get_communications_service()
    
    try:
        success = await service.approve_and_send(
            draft_id=draft_id,
            approver_id=UUID(request.approver_id),
        )
        
        if not success:
            raise HTTPException(status_code=400, detail="Failed to approve and send email")
        
        return {
            "status": "success",
            "message": "Email approved and sent",
            "draft_id": draft_id,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("email_approval_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/emails/{draft_id}/reject")
async def reject_email(draft_id: str, request: RejectRequest):
    """
    Reject an email draft.
    
    The email will not be sent. Provide a reason for the rejection.
    """
    adapter = get_email_adapter()
    
    try:
        draft = await adapter.reject_email(
            draft_id=draft_id,
            rejector_id=request.rejector_id,
            reason=request.reason,
        )
        
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found")
        
        return {
            "status": "success",
            "message": "Email rejected",
            "draft_id": draft_id,
            "reason": request.reason,
        }
    except Exception as e:
        logger.error("email_rejection_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
