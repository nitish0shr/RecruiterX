"""
Email Adapter
Handles email sending with approval queue.

SAFETY: No email is sent automatically. All emails go through an approval queue.
"""

from datetime import datetime
from typing import Optional
from uuid import uuid4
import structlog

from .base import MockAdapter
from ..core.config import get_settings

logger = structlog.get_logger()


class EmailDraft:
    """An email draft waiting in the approval queue."""
    
    def __init__(
        self,
        recipient_email: str,
        recipient_name: str,
        subject: str,
        body: str,
        email_type: str,
        candidate_id: Optional[str] = None,
    ):
        self.id = str(uuid4())
        self.recipient_email = recipient_email
        self.recipient_name = recipient_name
        self.subject = subject
        self.body = body
        self.email_type = email_type
        self.candidate_id = candidate_id
        self.created_at = datetime.utcnow()
        self.approved_at: Optional[datetime] = None
        self.approved_by: Optional[str] = None
        self.sent_at: Optional[datetime] = None
        self.status = "pending"  # pending, approved, sent, failed


class EmailAdapter(MockAdapter):
    """
    Email adapter with approval queue.
    
    SAFETY: All emails require approval before sending.
    The only exception is if email_type is in EmailConfig.auto_send_types
    AND EmailConfig.auto_send_enabled is True.
    """
    
    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        self._draft_queue: dict[str, EmailDraft] = {}
        self._sent_emails: list[dict] = []
    
    async def queue_email(
        self,
        recipient_email: str,
        recipient_name: str,
        subject: str,
        body: str,
        email_type: str,
        candidate_id: Optional[str] = None,
    ) -> EmailDraft:
        """
        Queue an email for approval.
        
        Returns the draft object with its ID for later reference.
        """
        draft = EmailDraft(
            recipient_email=recipient_email,
            recipient_name=recipient_name,
            subject=subject,
            body=body,
            email_type=email_type,
            candidate_id=candidate_id,
        )
        
        self._draft_queue[draft.id] = draft
        
        logger.info(
            "email_queued",
            draft_id=draft.id,
            recipient=recipient_email,
            email_type=email_type,
        )
        
        # Check if auto-send is enabled for this type
        settings = get_settings()
        if (
            settings.email.auto_send_enabled
            and email_type in settings.email.auto_send_types
        ):
            logger.warning(
                "email_auto_approved",
                draft_id=draft.id,
                email_type=email_type,
            )
            await self.approve_email(draft.id, "system")
            await self.send_email(draft.id)
        
        return draft
    
    async def get_pending_emails(self) -> list[EmailDraft]:
        """Get all emails pending approval."""
        return [d for d in self._draft_queue.values() if d.status == "pending"]
    
    async def get_draft(self, draft_id: str) -> Optional[EmailDraft]:
        """Get a specific draft by ID."""
        return self._draft_queue.get(draft_id)
    
    async def approve_email(self, draft_id: str, approver_id: str) -> Optional[EmailDraft]:
        """Approve an email for sending."""
        draft = self._draft_queue.get(draft_id)
        if not draft:
            return None
        
        if draft.status != "pending":
            logger.warning(
                "email_already_processed",
                draft_id=draft_id,
                status=draft.status,
            )
            return draft
        
        draft.status = "approved"
        draft.approved_at = datetime.utcnow()
        draft.approved_by = approver_id
        
        logger.info(
            "email_approved",
            draft_id=draft_id,
            approver_id=approver_id,
        )
        
        return draft
    
    async def reject_email(
        self,
        draft_id: str,
        rejector_id: str,
        reason: str,
    ) -> Optional[EmailDraft]:
        """Reject an email draft."""
        draft = self._draft_queue.get(draft_id)
        if not draft:
            return None
        
        draft.status = "rejected"
        
        logger.info(
            "email_rejected",
            draft_id=draft_id,
            rejector_id=rejector_id,
            reason=reason,
        )
        
        return draft
    
    async def send_email(self, draft_id: str) -> bool:
        """
        Send an approved email.
        
        In mock mode, this just logs and marks as sent.
        In production, this would use SMTP or an email service.
        """
        draft = self._draft_queue.get(draft_id)
        if not draft:
            logger.error("email_not_found", draft_id=draft_id)
            return False
        
        if draft.status != "approved":
            logger.error(
                "email_not_approved",
                draft_id=draft_id,
                status=draft.status,
            )
            return False
        
        # In mock mode, just mark as sent
        # Production would actually send via SMTP/API here
        draft.status = "sent"
        draft.sent_at = datetime.utcnow()
        
        self._sent_emails.append({
            "id": draft.id,
            "to": draft.recipient_email,
            "subject": draft.subject,
            "sent_at": draft.sent_at.isoformat(),
        })
        
        logger.info(
            "email_sent",
            draft_id=draft_id,
            recipient=draft.recipient_email,
        )
        
        return True
    
    async def get_sent_emails(
        self,
        candidate_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        """Get sent email history."""
        results = self._sent_emails
        
        if candidate_id:
            results = [
                e for e in results
                if self._draft_queue.get(e["id"], {}).candidate_id == candidate_id
            ]
        
        return results[-limit:]


# Global adapter instance
_email_adapter: Optional[EmailAdapter] = None


def get_email_adapter() -> EmailAdapter:
    """Get the global email adapter instance."""
    global _email_adapter
    if _email_adapter is None:
        _email_adapter = EmailAdapter()
    return _email_adapter
