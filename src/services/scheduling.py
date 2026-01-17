"""
Scheduling Service
Interview scheduling and coordination.

FR-10: Availability collection + scheduling proposal
FR-11: Interview logistics
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID
import structlog

from ..core.workflow import (
    WorkflowEngine,
    WorkflowType,
    WorkflowContext,
    WorkflowArtifact,
)
from ..core.audit import get_audit_logger
from ..claude.client import get_claude_client
from ..adapters.factory import get_calendar_adapter, get_email_adapter
from ..adapters.calendar import TimeSlot

logger = structlog.get_logger()


SCHEDULING_SYSTEM_PROMPT = """You are a professional recruiting coordinator handling interview scheduling.

You are:
- Efficient and organized
- Respectful of everyone's time
- Clear about logistics and expectations
- Proactive about potential issues

When parsing availability, extract specific dates and time ranges.
When writing scheduling emails, be clear and include all relevant details."""


class SchedulingService:
    """
    Service for interview scheduling and coordination.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.workflow_engine = WorkflowEngine()
        self.calendar = get_calendar_adapter()
        self.email = get_email_adapter()
        self.audit = get_audit_logger()
    
    async def parse_availability(
        self,
        email_text: str,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Parse candidate availability from email text.
        
        Returns structured availability data.
        """
        prompt = f"""Parse the candidate's availability from this email:

---
{email_text}
---

Extract:
1. Specific dates/times they mentioned
2. General availability patterns (e.g., "mornings are best")
3. Timezone if mentioned
4. Any constraints or preferences
5. Urgency or flexibility level

Output as JSON:
{{
    "specific_slots": [
        {{"date": "YYYY-MM-DD", "start_time": "HH:MM", "end_time": "HH:MM"}}
    ],
    "patterns": ["mornings preferred", "no Fridays"],
    "timezone": "timezone or null",
    "constraints": ["list of constraints"],
    "flexibility": "high/medium/low",
    "notes": "any other relevant notes"
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=SCHEDULING_SYSTEM_PROMPT,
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
                availability = json.loads(response_text[start:end])
            else:
                availability = {"error": "Could not parse availability", "raw": response_text}
        except json.JSONDecodeError:
            availability = {"error": "Invalid JSON", "raw": response_text}
        
        logger.info(
            "availability_parsed",
            slots=len(availability.get("specific_slots", [])),
        )
        
        return availability
    
    async def find_interview_slots(
        self,
        interviewers: list[str],
        candidate_availability: Optional[dict] = None,
        date_range_days: int = 14,
        duration_minutes: int = 45,
        actor_id: Optional[UUID] = None,
    ) -> list[TimeSlot]:
        """
        Find available interview slots that work for all interviewers.
        
        Optionally filters by candidate's stated availability.
        """
        await self.calendar.connect()
        
        start_date = datetime.now()
        end_date = start_date + timedelta(days=date_range_days)
        
        slots = await self.calendar.get_availability(
            emails=interviewers,
            start_date=start_date,
            end_date=end_date,
            duration_minutes=duration_minutes,
        )
        
        # Filter by candidate availability if provided
        if candidate_availability and candidate_availability.get("specific_slots"):
            # This would match against candidate's stated times
            # For now, just return the slots
            pass
        
        logger.info(
            "interview_slots_found",
            slots=len(slots),
            interviewers=interviewers,
        )
        
        return slots
    
    async def propose_schedule(
        self,
        candidate_id: str,
        interview_type: str,
        slots: list[TimeSlot],
        context: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Create a scheduling proposal for approval.
        
        Returns a workflow-tracked proposal that requires human approval
        before calendar invites are sent.
        """
        # Create workflow
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.SCHEDULE_PROPOSAL,
            context=WorkflowContext(
                candidate_id=UUID(candidate_id),
                additional_data={
                    "interview_type": interview_type,
                    "context": context,
                }
            ),
            created_by=actor_id,
        )
        
        # Format slots for the proposal
        formatted_slots = [slot.to_dict() for slot in slots[:5]]  # Top 5 slots
        
        proposal = {
            "candidate_id": candidate_id,
            "interview_type": interview_type,
            "proposed_slots": formatted_slots,
            "workflow_id": str(workflow.id),
            "status": "pending_approval",
        }
        
        # Set artifact
        self.workflow_engine.set_artifact(
            workflow,
            WorkflowArtifact(
                content_type="schedule_proposal",
                content=proposal,
            )
        )
        
        # Submit for review
        self.workflow_engine.submit_for_review(workflow)
        
        logger.info(
            "schedule_proposal_created",
            candidate_id=candidate_id,
            interview_type=interview_type,
            slots=len(formatted_slots),
        )
        
        return proposal
    
    async def confirm_schedule(
        self,
        proposal: dict,
        selected_slot_index: int,
        approver_id: UUID,
    ) -> dict:
        """
        Confirm a schedule proposal and book the meeting.
        
        This is the human approval step.
        """
        slots = proposal.get("proposed_slots", [])
        if selected_slot_index >= len(slots):
            raise ValueError(f"Invalid slot index: {selected_slot_index}")
        
        selected_slot = slots[selected_slot_index]
        
        await self.calendar.connect()
        
        # Book the meeting
        meeting = await self.calendar.schedule_meeting(
            title=f"{proposal.get('interview_type', 'Interview')} - Candidate Interview",
            start_time=datetime.fromisoformat(selected_slot["start_time"]),
            end_time=datetime.fromisoformat(selected_slot["end_time"]),
            attendees=selected_slot.get("attendees", []),
            description=f"Interview for {proposal.get('candidate_id')}",
        )
        
        logger.info(
            "schedule_confirmed",
            meeting_id=meeting["id"],
            candidate_id=proposal.get("candidate_id"),
        )
        
        return meeting
    
    async def send_logistics_email(
        self,
        meeting: dict,
        candidate: dict,
        interview_details: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate and queue a logistics email for the candidate.
        
        Includes meeting details, video link, and what to expect.
        """
        prompt = f"""Write a logistics/confirmation email for an upcoming interview.

Meeting Details:
- Date/Time: {meeting.get('start_time')}
- Duration: {meeting.get('duration_minutes', 45)} minutes
- Video Link: {meeting.get('video_link', 'TBD')}

Candidate: {candidate.get('name')}
Interview Type: {interview_details.get('type', 'Interview')}

What they should expect:
{interview_details.get('description', 'A conversation with the team')}

Who they'll meet:
{', '.join(interview_details.get('interviewers', ['Team members']))}

Include:
1. Confirmation of date/time/timezone
2. Video link and backup contact
3. What to expect
4. What to prepare
5. Who to contact with questions

Format as:
SUBJECT: [subject]

[body]"""

        response = self.claude.generate(
            prompt=prompt,
            system=SCHEDULING_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        # Parse subject and body
        lines = response_text.strip().split("\n")
        subject = "Interview Confirmation"
        body_lines = []
        in_body = False
        
        for line in lines:
            if line.upper().startswith("SUBJECT:"):
                subject = line.split(":", 1)[1].strip()
            elif in_body or not line.upper().startswith("SUBJECT"):
                in_body = True
                body_lines.append(line)
        
        body = "\n".join(body_lines).strip()
        
        # Queue for approval
        draft = await self.email.queue_email(
            recipient_email=candidate.get("email", ""),
            recipient_name=candidate.get("name", "Candidate"),
            subject=subject,
            body=body,
            email_type="logistics",
            candidate_id=candidate.get("id"),
        )
        
        logger.info(
            "logistics_email_queued",
            draft_id=draft.id,
            candidate=candidate.get("name"),
        )
        
        return {
            "draft_id": draft.id,
            "subject": subject,
            "body": body,
            "status": "pending_approval",
        }
    
    async def send_reminder(
        self,
        meeting: dict,
        recipient: dict,
        hours_before: int = 24,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate and queue a reminder email.
        """
        prompt = f"""Write a brief interview reminder email.

Meeting: {meeting.get('title', 'Interview')}
Date/Time: {meeting.get('start_time')}
Video Link: {meeting.get('video_link')}

Recipient: {recipient.get('name')}
Role: {recipient.get('role', 'participant')}  # interviewer or candidate

This is a {hours_before}-hour reminder.

Keep it short and helpful. Format as:
SUBJECT: [subject]

[body]"""

        response = self.claude.generate(
            prompt=prompt,
            system=SCHEDULING_SYSTEM_PROMPT,
            max_tokens=500,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        lines = response_text.strip().split("\n")
        subject = "Interview Reminder"
        body = response_text
        
        for line in lines:
            if line.upper().startswith("SUBJECT:"):
                subject = line.split(":", 1)[1].strip()
                body = "\n".join(lines[lines.index(line)+1:]).strip()
                break
        
        draft = await self.email.queue_email(
            recipient_email=recipient.get("email", ""),
            recipient_name=recipient.get("name", ""),
            subject=subject,
            body=body,
            email_type="logistics",
        )
        
        return {
            "draft_id": draft.id,
            "status": "pending_approval",
        }


# Global service instance
_scheduling_service: Optional[SchedulingService] = None


def get_scheduling_service() -> SchedulingService:
    """Get the global scheduling service instance."""
    global _scheduling_service
    if _scheduling_service is None:
        _scheduling_service = SchedulingService()
    return _scheduling_service
