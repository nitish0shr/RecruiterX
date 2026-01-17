"""
Offer Workflow Service
Handles offer preparation, approval routing, and candidate communication.

FR-14: Offer checklist generator
FR-15: Offer workflow with approvals

IMPORTANT: All offer-related communications and decisions require human approval.
This service assists with preparation but humans own the decisions.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4
import structlog

from ..core.workflow import WorkflowEngine, WorkflowType, WorkflowContext, WorkflowArtifact
from ..claude.client import get_claude_client
from ..core.audit import get_audit_logger
from ..adapters.factory import get_email_adapter

logger = structlog.get_logger()


OFFER_SYSTEM_PROMPT = """You are an expert recruiting coordinator preparing offer materials.

Your offer materials are:
- Clear and professional
- Complete with all relevant details
- Legally compliant
- Enthusiastic but not overselling

For offer emails:
- Lead with genuine excitement
- Be clear about compensation and benefits
- Include next steps and timeline
- Provide contact for questions

For checklists:
- Include all required approvals
- Track compensation components
- Note any special considerations
- List required documents"""


class OfferService:
    """
    Service for offer workflow management.
    
    All offer-related actions require human approval.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.workflow_engine = WorkflowEngine()
        self.email_adapter = get_email_adapter()
        self.audit = get_audit_logger()
    
    async def generate_offer_checklist(
        self,
        candidate_info: dict,
        role_info: dict,
        compensation: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate a comprehensive offer checklist.
        
        Ensures all required steps and approvals are tracked.
        """
        prompt = f"""Create a comprehensive offer checklist for this candidate.

CANDIDATE:
Name: {candidate_info.get('name', 'Candidate')}
Current Company: {candidate_info.get('current_company', 'Not specified')}
Current Title: {candidate_info.get('current_title', 'Not specified')}
Location: {candidate_info.get('location', 'Not specified')}

ROLE:
Title: {role_info.get('title', 'Open Position')}
Level: {role_info.get('level', 'Not specified')}
Department: {role_info.get('department', 'Not specified')}
Start Date Target: {role_info.get('target_start', 'TBD')}

COMPENSATION:
Base Salary: {compensation.get('base_salary', 'TBD')}
Bonus: {compensation.get('bonus', 'N/A')}
Equity: {compensation.get('equity', 'N/A')}
Sign-on: {compensation.get('sign_on', 'N/A')}
Other: {compensation.get('other', 'N/A')}

Special Considerations:
{candidate_info.get('special_considerations', 'None noted')}

---

Create a checklist with:
1. Pre-offer approvals needed
2. Compensation components to finalize
3. Required documents/forms
4. Communication steps
5. Post-acceptance actions

Output as JSON:
{{
    "approvals_required": [
        {{"approver": "...", "status": "pending", "notes": "..."}}
    ],
    "compensation_checklist": [
        {{"component": "base_salary", "amount": "...", "status": "confirmed/pending"}}
    ],
    "documents_needed": ["Offer letter", "..."],
    "communication_steps": [
        {{"step": "Verbal offer call", "owner": "Recruiter", "status": "pending"}}
    ],
    "post_acceptance": ["Background check", "..."],
    "special_notes": "..."
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=OFFER_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        import json
        try:
            start = response_text.find("{")
            end = response_text.rfind("}") + 1
            if start >= 0 and end > start:
                checklist = json.loads(response_text[start:end])
            else:
                checklist = {"error": "Could not parse checklist"}
        except json.JSONDecodeError:
            checklist = {"error": "Invalid JSON"}
        
        logger.info(
            "offer_checklist_generated",
            candidate=candidate_info.get('name'),
            approvals=len(checklist.get('approvals_required', [])),
        )
        
        return checklist
    
    async def draft_offer_email(
        self,
        candidate_info: dict,
        offer_details: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Draft an offer email for the candidate.
        
        This creates a draft that requires approval before sending.
        """
        # Create workflow for tracking
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.OFFER_EMAIL,
            context=WorkflowContext(
                candidate_id=UUID(candidate_info.get('id')) if candidate_info.get('id') else None,
                additional_data={
                    "offer_details": offer_details,
                }
            ),
            created_by=actor_id,
        )
        
        prompt = f"""Draft an offer email for this candidate.

CANDIDATE:
Name: {candidate_info.get('name', 'Candidate')}

OFFER DETAILS:
Title: {offer_details.get('title', 'Position')}
Base Salary: {offer_details.get('base_salary', 'Competitive')}
Start Date: {offer_details.get('start_date', 'TBD')}
Response Deadline: {offer_details.get('deadline', 'One week from receipt')}

Additional Benefits:
{offer_details.get('benefits_summary', 'Standard benefits package')}

Recruiter: {offer_details.get('recruiter_name', 'Your Recruiter')}
Hiring Manager: {offer_details.get('hiring_manager', 'The Team')}

---

Draft a warm, professional offer email that:
1. Expresses genuine excitement
2. Clearly states the offer
3. Explains next steps
4. Provides recruiter contact info

Format as:
SUBJECT: [subject line]

[email body]"""

        response = self.claude.generate(
            prompt=prompt,
            system=OFFER_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        # Parse email
        lines = response_text.strip().split("\n")
        subject = "Offer Letter"
        body_lines = []
        in_body = False
        
        for line in lines:
            if line.upper().startswith("SUBJECT:"):
                subject = line.split(":", 1)[1].strip()
            elif in_body or not line.upper().startswith("SUBJECT"):
                in_body = True
                body_lines.append(line)
        
        body = "\n".join(body_lines).strip()
        
        draft = {
            "recipient_email": candidate_info.get("email", ""),
            "recipient_name": candidate_info.get("name", "Candidate"),
            "subject": subject,
            "body": body,
            "email_type": "offer",
            "workflow_id": str(workflow.id),
            "offer_details": offer_details,
        }
        
        # Set artifact
        self.workflow_engine.set_artifact(
            workflow,
            WorkflowArtifact(
                content_type="offer_email_draft",
                content=draft,
            )
        )
        
        logger.info(
            "offer_email_drafted",
            candidate=candidate_info.get('name'),
            workflow_id=str(workflow.id),
        )
        
        return draft
    
    async def generate_negotiation_guide(
        self,
        offer_details: dict,
        candidate_context: str,
        market_data: Optional[dict] = None,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate a negotiation preparation guide.
        
        Helps recruiters prepare for potential negotiations.
        """
        prompt = f"""Create a negotiation preparation guide for this offer.

CURRENT OFFER:
Title: {offer_details.get('title', 'Position')}
Base: {offer_details.get('base_salary', 'TBD')}
Bonus: {offer_details.get('bonus', 'N/A')}
Equity: {offer_details.get('equity', 'N/A')}
Sign-on: {offer_details.get('sign_on', 'N/A')}

CANDIDATE CONTEXT:
{candidate_context}

{"MARKET DATA:" + str(market_data) if market_data else ""}

---

Create a guide with:
1. Likely negotiation points
2. Possible counter-offer ranges
3. Non-monetary alternatives
4. Talk tracks for common asks
5. Walk-away boundaries

Output as JSON:
{{
    "likely_asks": ["...", "..."],
    "counter_ranges": {{
        "base_salary": {{"min": "...", "max": "...", "notes": "..."}},
        "sign_on": {{"min": "...", "max": "...", "notes": "..."}}
    }},
    "non_monetary_options": ["Remote flexibility", "..."],
    "talk_tracks": [
        {{"scenario": "Asks for higher base", "response": "..."}}
    ],
    "boundaries": "What we cannot flex on"
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=OFFER_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        import json
        try:
            start = response_text.find("{")
            end = response_text.rfind("}") + 1
            if start >= 0 and end > start:
                guide = json.loads(response_text[start:end])
            else:
                guide = {"error": "Could not parse guide"}
        except json.JSONDecodeError:
            guide = {"error": "Invalid JSON"}
        
        return guide
    
    async def draft_rejection_email(
        self,
        candidate_info: dict,
        stage: str = "offer",
        personalization_notes: Optional[str] = None,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Draft a graceful rejection email.
        
        Maintains positive candidate experience even in rejection.
        """
        prompt = f"""Draft a kind, professional rejection email.

CANDIDATE:
Name: {candidate_info.get('name', 'Candidate')}
Stage: {stage}
Role Applied: {candidate_info.get('role_applied', 'the position')}

{"Personalization notes: " + personalization_notes if personalization_notes else ""}

---

Write an email that:
1. Thanks them genuinely for their time
2. Delivers the decision clearly but kindly
3. Offers encouragement for their career
4. Leaves the door open for future opportunities
5. Does NOT give specific feedback (that's a separate conversation)

Format as:
SUBJECT: [subject]

[body]"""

        response = self.claude.generate(
            prompt=prompt,
            system=OFFER_SYSTEM_PROMPT,
            max_tokens=800,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        lines = response_text.strip().split("\n")
        subject = "Thank you for your interest"
        body = response_text
        
        for line in lines:
            if line.upper().startswith("SUBJECT:"):
                subject = line.split(":", 1)[1].strip()
                body = "\n".join(lines[lines.index(line)+1:]).strip()
                break
        
        return {
            "recipient_email": candidate_info.get("email", ""),
            "recipient_name": candidate_info.get("name", "Candidate"),
            "subject": subject,
            "body": body,
            "email_type": "rejection",
            "requires_approval": True,
        }


# Global service instance
_offer_service: Optional[OfferService] = None


def get_offer_service() -> OfferService:
    """Get the global offer service instance."""
    global _offer_service
    if _offer_service is None:
        _offer_service = OfferService()
    return _offer_service
