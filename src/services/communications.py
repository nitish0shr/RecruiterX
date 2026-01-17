"""
Communications Service
Email drafting and approval-gated sending.

FR-8: Candidate email drafting
FR-9: Approval workflow for sending
"""

from typing import Optional
from uuid import UUID
import structlog

from ..core.workflow import (
    WorkflowEngine,
    WorkflowType,
    WorkflowContext,
    WorkflowArtifact,
)
from ..core.permissions import get_safety_validator
from ..core.audit import get_audit_logger
from ..claude.client import get_claude_client
from ..claude.schemas import EmailIntent
from ..adapters.factory import get_email_adapter
from ..adapters.email import EmailDraft

logger = structlog.get_logger()


COMMUNICATIONS_SYSTEM_PROMPT = """You are a professional recruiter writing candidate communications.

Your emails are:
- Professional but warm
- Concise and respectful of the recipient's time
- Clear about next steps or asks
- Free of jargon and buzzwords
- Honest and not overpromising

Never make claims you can't verify. If uncertain about something,
flag it for the recruiter to confirm.

Important: Never include automated hiring decisions, fit scores,
or language that implies the candidate has been pre-judged."""


class CommunicationsService:
    """
    Service for candidate communications.
    
    All emails require human approval before sending (FR-9).
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.workflow_engine = WorkflowEngine()
        self.email_adapter = get_email_adapter()
        self.safety = get_safety_validator()
        self.audit = get_audit_logger()
    
    async def draft_email(
        self,
        email_type: str,
        recipient: dict,
        context: dict,
        template_hints: Optional[dict] = None,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Draft an email for a candidate.
        
        Args:
            email_type: Type of email (outreach, follow_up, scheduling, etc.)
            recipient: Dict with recipient info (name, email, background)
            context: Dict with context (role, stage, previous_interactions)
            template_hints: Optional hints for the email content
        
        Returns:
            Draft email with workflow ID for approval tracking
        """
        # Create workflow for tracking
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.OUTREACH_EMAIL if email_type == "outreach" else WorkflowType.REPLY_EMAIL,
            context=WorkflowContext(
                candidate_id=UUID(context.get("candidate_id")) if context.get("candidate_id") else None,
                requisition_id=UUID(context.get("requisition_id")) if context.get("requisition_id") else None,
                additional_data={
                    "email_type": email_type,
                    "recipient": recipient,
                }
            ),
            created_by=actor_id,
        )
        
        # Generate the email
        prompt = self._build_email_prompt(email_type, recipient, context, template_hints)
        
        response = self.claude.generate(
            prompt=prompt,
            system=COMMUNICATIONS_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        # Parse subject and body from response
        subject, body = self._parse_email_response(response_text)
        
        draft = {
            "recipient_email": recipient.get("email"),
            "recipient_name": recipient.get("name"),
            "subject": subject,
            "body": body,
            "email_type": email_type,
            "workflow_id": str(workflow.id),
        }
        
        # Validate the draft for safety
        is_valid, issues = self.safety.validate_email_draft(draft)
        if not is_valid:
            draft["validation_warnings"] = issues
            logger.warning(
                "email_draft_validation_issues",
                issues=issues,
            )
        
        # Set artifact on workflow
        self.workflow_engine.set_artifact(
            workflow,
            WorkflowArtifact(
                content_type="email_draft",
                content=draft,
            )
        )
        
        logger.info(
            "email_drafted",
            email_type=email_type,
            recipient=recipient.get("email"),
            workflow_id=str(workflow.id),
        )
        
        return draft
    
    async def classify_reply_intent(
        self,
        email_text: str,
        context: Optional[dict] = None,
        actor_id: Optional[UUID] = None,
    ) -> EmailIntent:
        """
        Classify the intent of a candidate's email reply.
        
        Returns structured classification with confidence and key points.
        """
        prompt = f"""Classify the intent of this candidate email reply:

---
{email_text}
---

{"Context: " + str(context) if context else ""}

Determine:
1. The candidate's primary intent
2. Key points they're making
3. What type of response is needed
4. Whether a human should review before responding"""

        intent = self.claude.generate_structured(
            prompt=prompt,
            response_model=EmailIntent,
            system=COMMUNICATIONS_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        logger.info(
            "reply_intent_classified",
            intent=intent.intent,
            confidence=intent.confidence,
        )
        
        return intent
    
    async def draft_reply(
        self,
        original_email: str,
        intent: EmailIntent,
        context: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Draft a reply to a candidate email.
        
        Uses the classified intent to generate an appropriate response.
        """
        prompt = f"""Draft a reply to this candidate email:

---
Original Email:
{original_email}
---

Classified Intent: {intent.intent}
Key Points: {', '.join(intent.key_points)}
Suggested Response Type: {intent.suggested_response_type}

Context:
Role: {context.get('role_title', 'the role')}
Stage: {context.get('stage', 'unknown')}
Previous Interactions: {context.get('previous_interactions', 'None')}

{"Additional notes: " + context.get('notes', '') if context.get('notes') else ""}

Draft a professional, helpful reply that:
1. Addresses their questions/concerns
2. Moves the process forward
3. Is clear about next steps

Format as:
SUBJECT: Re: [subject]

[body]"""

        response = self.claude.generate(
            prompt=prompt,
            system=COMMUNICATIONS_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        subject, body = self._parse_email_response(response_text)
        
        draft = {
            "subject": subject,
            "body": body,
            "in_reply_to": original_email[:200] + "..." if len(original_email) > 200 else original_email,
            "intent_classified": intent.intent,
        }
        
        # Validate
        is_valid, issues = self.safety.validate_email_draft(draft)
        if not is_valid:
            draft["validation_warnings"] = issues
        
        return draft
    
    async def queue_for_approval(
        self,
        draft: dict,
        actor_id: Optional[UUID] = None,
    ) -> EmailDraft:
        """
        Queue a draft email for human approval.
        
        The email will not be sent until approved.
        """
        email_draft = await self.email_adapter.queue_email(
            recipient_email=draft["recipient_email"],
            recipient_name=draft["recipient_name"],
            subject=draft["subject"],
            body=draft["body"],
            email_type=draft.get("email_type", "general"),
            candidate_id=draft.get("candidate_id"),
        )
        
        logger.info(
            "email_queued_for_approval",
            draft_id=email_draft.id,
            recipient=draft["recipient_email"],
        )
        
        return email_draft
    
    async def approve_and_send(
        self,
        draft_id: str,
        approver_id: UUID,
    ) -> bool:
        """
        Approve and send a queued email.
        
        This is the human approval step required by FR-9.
        """
        # Approve
        draft = await self.email_adapter.approve_email(draft_id, str(approver_id))
        if not draft:
            logger.error("email_not_found_for_approval", draft_id=draft_id)
            return False
        
        # Send
        success = await self.email_adapter.send_email(draft_id)
        
        logger.info(
            "email_approved_and_sent" if success else "email_send_failed",
            draft_id=draft_id,
            approver_id=str(approver_id),
        )
        
        return success
    
    async def get_pending_approvals(self) -> list[EmailDraft]:
        """Get all emails pending approval."""
        return await self.email_adapter.get_pending_emails()
    
    def _build_email_prompt(
        self,
        email_type: str,
        recipient: dict,
        context: dict,
        template_hints: Optional[dict] = None,
    ) -> str:
        """Build the prompt for email generation."""
        
        type_instructions = {
            "outreach": "This is an initial outreach to a potential candidate. Be engaging but not pushy.",
            "follow_up": "This is a follow-up to previous outreach. Add value, don't just 'bump'.",
            "scheduling": "This is to schedule an interview. Be clear about logistics and next steps.",
            "rejection": "This is a rejection email. Be kind, respectful, and encourage future applications if appropriate.",
            "offer": "This is an offer email. Be enthusiastic but professional. Include key details.",
            "logistics": "This is a logistics/confirmation email. Be clear and include all necessary details.",
        }
        
        instruction = type_instructions.get(email_type, "Write a professional recruiting email.")
        
        prompt = f"""Draft a {email_type} email.

Recipient:
Name: {recipient.get('name', 'Candidate')}
Background: {recipient.get('background', 'Not specified')}

Context:
Role: {context.get('role_title', 'Open Position')}
Company: {context.get('company', 'Our Company')}
Stage: {context.get('stage', 'Not specified')}
Previous Interactions: {context.get('previous_interactions', 'None')}

{instruction}

{"Template hints: " + str(template_hints) if template_hints else ""}

Format the output as:
SUBJECT: [subject line]

[email body]

Keep the email concise - under 200 words."""

        return prompt
    
    def _parse_email_response(self, response: str) -> tuple[str, str]:
        """Parse subject and body from email response."""
        lines = response.strip().split("\n")
        
        subject = "Follow-up"
        body_lines = []
        in_body = False
        
        for line in lines:
            if line.upper().startswith("SUBJECT:"):
                subject = line.split(":", 1)[1].strip()
            elif in_body or (not line.upper().startswith("SUBJECT")):
                in_body = True
                body_lines.append(line)
        
        body = "\n".join(body_lines).strip()
        
        return subject, body


# Global service instance
_communications_service: Optional[CommunicationsService] = None


def get_communications_service() -> CommunicationsService:
    """Get the global communications service instance."""
    global _communications_service
    if _communications_service is None:
        _communications_service = CommunicationsService()
    return _communications_service
