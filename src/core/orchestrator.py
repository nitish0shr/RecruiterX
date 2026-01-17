"""
Recruiting Orchestrator
Connects webhooks to workflows for end-to-end automation.

This is the central coordination point that:
1. Receives events from webhooks
2. Determines appropriate actions
3. Invokes AI services to draft content
4. Routes drafts through approval workflow
5. Executes approved actions via adapters
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID, uuid4
import json
import structlog

from ..core.workflow import (
    WorkflowEngine, 
    WorkflowType, 
    WorkflowContext, 
    WorkflowArtifact,
    WorkflowState,
)
from ..core.idempotency import get_idempotency_manager
from ..core.audit import get_audit_logger, AuditAction
from ..core.config import get_settings
from ..adapters.factory import get_ats_adapter, get_calendar_adapter, get_email_adapter
from ..claude.client import get_claude_client

logger = structlog.get_logger()


class RecruitingOrchestrator:
    """
    Orchestrates end-to-end recruiting workflows.
    
    Event-driven architecture:
    - Webhooks trigger events
    - Orchestrator determines next action
    - AI drafts content
    - Human approves
    - Orchestrator executes
    """
    
    def __init__(self):
        self.settings = get_settings()
        self.workflow_engine = WorkflowEngine()
        self.idempotency = get_idempotency_manager()
        self.audit = get_audit_logger()
        self.ats = get_ats_adapter()  # Greenhouse via factory
        self.calendar = get_calendar_adapter()  # Graph calendar via factory
        self.email = get_email_adapter()  # Graph email via factory
        
        # Register executors for each workflow type
        self._register_executors()
    
    def _register_executors(self):
        """Register workflow execution handlers."""
        self.workflow_engine.register_executor(
            WorkflowType.OUTREACH_EMAIL,
            self._execute_send_email,
        )
        self.workflow_engine.register_executor(
            WorkflowType.SCHEDULE_PROPOSAL,
            self._execute_schedule_interview,
        )
        self.workflow_engine.register_executor(
            WorkflowType.REPLY_EMAIL,
            self._execute_send_email,
        )
    
    # =========================================================================
    # Event Handlers (called from webhooks)
    # =========================================================================
    
    async def handle_application_created(
        self,
        webhook_id: str,
        application: dict,
        candidate: dict,
        job: dict,
    ) -> Optional[dict]:
        """
        Handle new application created in Greenhouse.
        
        Triggers: Draft availability/interest email
        """
        # Idempotency check
        idem_key = f"app_created_{application.get('id')}"
        if self.idempotency.is_duplicate("orchestrator", "application_created", idem_key):
            logger.info("orchestrator_duplicate_application", application_id=application.get('id'))
            return {"status": "duplicate", "key": idem_key}
        
        logger.info(
            "orchestrator_application_created",
            webhook_id=webhook_id,
            application_id=application.get('id'),
            candidate_name=candidate.get('name'),
            job_title=job.get('title'),
        )
        
        # Create workflow context
        context = WorkflowContext(
            requisition_id=UUID(str(job.get('id'))) if job.get('id') else None,
            candidate_id=UUID(str(candidate.get('id'))) if candidate.get('id') else None,
            additional_data={
                "application_id": application.get('id'),
                "candidate_email": self._get_candidate_email(candidate),
                "candidate_name": candidate.get('name'),
                "job_title": job.get('title'),
                "current_stage": application.get('current_stage', {}).get('name'),
            }
        )
        
        # Create workflow for outreach email
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.OUTREACH_EMAIL,
            context=context,
        )
        
        # Draft the email using AI
        draft = await self._draft_availability_email(candidate, job)
        
        if draft:
            artifact = WorkflowArtifact(
                content_type="email",
                content=draft,
                model_used="claude-3-5-sonnet",
            )
            self.workflow_engine.set_artifact(workflow, artifact)
            
            # Submit for human review
            self.workflow_engine.submit_for_review(workflow)
        
        # Record idempotency
        self.idempotency.record("orchestrator", "application_created", idem_key)
        
        return {
            "status": "workflow_created",
            "workflow_id": str(workflow.id),
            "type": "outreach_email",
            "candidate": candidate.get('name'),
        }
    
    async def handle_stage_change(
        self,
        webhook_id: str,
        application: dict,
        candidate: dict,
        job: dict,
        new_stage: str,
    ) -> Optional[dict]:
        """
        Handle candidate moving to a new stage.
        
        Routes based on stage:
        - "Phone Screen" → Schedule screen
        - "Onsite" → Schedule onsite + send interview kit
        - "Offer" → Draft offer email
        """
        idem_key = f"stage_{application.get('id')}_{new_stage}"
        if self.idempotency.is_duplicate("orchestrator", "stage_change", idem_key):
            return {"status": "duplicate"}
        
        logger.info(
            "orchestrator_stage_change",
            webhook_id=webhook_id,
            candidate_name=candidate.get('name'),
            new_stage=new_stage,
        )
        
        stage_lower = new_stage.lower()
        
        if "screen" in stage_lower or "phone" in stage_lower:
            result = await self._trigger_scheduling_flow(
                application, candidate, job, 
                interview_type="phone_screen"
            )
        elif "onsite" in stage_lower or "interview" in stage_lower:
            result = await self._trigger_scheduling_flow(
                application, candidate, job,
                interview_type="onsite"
            )
        elif "offer" in stage_lower:
            result = await self._trigger_offer_flow(application, candidate, job)
        else:
            result = {"status": "no_action", "stage": new_stage}
        
        self.idempotency.record("orchestrator", "stage_change", idem_key)
        return result
    
    async def handle_inbox_message(
        self,
        message: dict,
    ) -> Optional[dict]:
        """
        Handle incoming email from candidate.
        
        Parses for:
        - Availability slots
        - Reschedule requests
        - Questions
        """
        message_id = message.get('id')
        
        idem_key = f"inbox_{message_id}"
        if self.idempotency.is_duplicate("orchestrator", "inbox_message", idem_key):
            return {"status": "duplicate"}
        
        from_email = message.get('from_email')
        subject = message.get('subject')
        body = message.get('body_html') or ""
        
        logger.info(
            "orchestrator_inbox_message",
            message_id=message_id,
            from_email=from_email,
            subject=subject,
        )
        
        # Try to find matching candidate in Greenhouse
        candidates = await self.ats.search_candidates(query=from_email, limit=5)
        
        if not candidates:
            logger.info("orchestrator_unknown_sender", email=from_email)
            self.idempotency.record("orchestrator", "inbox_message", idem_key)
            return {"status": "unknown_sender", "email": from_email}
        
        candidate = candidates[0]
        
        # Parse the email for availability
        availability = await self._parse_availability(body, subject)
        
        if availability and availability.get("slots"):
            # Find available interviewers and schedule
            result = await self._process_availability_response(
                candidate=candidate,
                availability=availability,
            )
        else:
            # General response - may need human review
            result = {"status": "needs_review", "candidate_id": candidate.get('id')}
        
        self.idempotency.record("orchestrator", "inbox_message", idem_key)
        
        # Mark message as read
        # mark_as_read is an email operation, but our GraphEmailWrapper
        # doesn't expose it directly. For now, we skip this as it's non-critical.
        # TODO: Add mark_as_read to GraphEmailWrapper if needed
        # await self.email.mark_as_read(message_id)
        
        return result
    
    # =========================================================================
    # Flow Triggers
    # =========================================================================
    
    async def _trigger_scheduling_flow(
        self,
        application: dict,
        candidate: dict,
        job: dict,
        interview_type: str,
    ) -> dict:
        """Trigger the scheduling workflow for an interview."""
        
        context = WorkflowContext(
            requisition_id=UUID(str(job.get('id'))) if job.get('id') else None,
            candidate_id=UUID(str(candidate.get('id'))) if candidate.get('id') else None,
            additional_data={
                "application_id": application.get('id'),
                "candidate_email": self._get_candidate_email(candidate),
                "candidate_name": candidate.get('name'),
                "job_title": job.get('title'),
                "interview_type": interview_type,
            }
        )
        
        # Get hiring team for interviewers
        job_details = await self.ats.get_job(str(job.get('id')))
        interviewers = job_details.get('hiring_team', []) if job_details else []
        context.additional_data["interviewers"] = interviewers
        
        # Create scheduling workflow
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.SCHEDULE_PROPOSAL,
            context=context,
        )
        
        # Draft availability request email
        draft = await self._draft_availability_email(candidate, job)
        
        if draft:
            artifact = WorkflowArtifact(
                content_type="email",
                content=draft,
            )
            self.workflow_engine.set_artifact(workflow, artifact)
            self.workflow_engine.submit_for_review(workflow)
        
        return {
            "status": "scheduling_workflow_created",
            "workflow_id": str(workflow.id),
            "interview_type": interview_type,
        }
    
    async def _trigger_offer_flow(
        self,
        application: dict,
        candidate: dict,
        job: dict,
    ) -> dict:
        """Trigger the offer workflow."""
        
        context = WorkflowContext(
            requisition_id=UUID(str(job.get('id'))) if job.get('id') else None,
            candidate_id=UUID(str(candidate.get('id'))) if candidate.get('id') else None,
            additional_data={
                "application_id": application.get('id'),
                "candidate_email": self._get_candidate_email(candidate),
                "candidate_name": candidate.get('name'),
                "job_title": job.get('title'),
            }
        )
        
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.OFFER_DRAFT,
            context=context,
        )
        
        # Offer drafting would happen here
        # For now, just create the workflow for manual handling
        
        return {
            "status": "offer_workflow_created",
            "workflow_id": str(workflow.id),
        }
    
    # =========================================================================
    # AI-Powered Drafting
    # =========================================================================
    
    async def _draft_availability_email(
        self,
        candidate: dict,
        job: dict,
    ) -> Optional[dict]:
        """Draft an availability request email using Claude."""
        
        client = get_claude_client()
        
        prompt = f"""Draft a professional email to {candidate.get('name')} 
        regarding their application for the {job.get('title')} position.
        
        Ask for their availability for an initial phone screen.
        Be warm, professional, and concise.
        
        Candidate email: {self._get_candidate_email(candidate)}
        
        Return JSON with: subject, body_html, to_email, to_name"""
        
        try:
            from pydantic import BaseModel
            
            class DraftedEmail(BaseModel):
                subject: str
                body: str
            
            result = await client.generate_structured(
                prompt=prompt,
                response_model=DraftedEmail,
                system="You are a professional recruiting coordinator.",
            )
            
            return {
                "subject": result.subject,
                "body_html": result.body,
                "to_email": self._get_candidate_email(candidate),
                "to_name": candidate.get('name'),
            }
        except Exception as e:
            logger.error("draft_email_failed", error=str(e))
            return None
    
    async def _parse_availability(
        self,
        email_body: str,
        subject: str,
    ) -> Optional[dict]:
        """Parse candidate's availability from email reply."""
        
        client = get_claude_client()
        
        prompt = f"""Parse this email for interview availability slots.
        
        Subject: {subject}
        Body: {email_body}
        
        Extract any specific dates/times mentioned.
        Return JSON with:
        - has_availability: boolean
        - slots: list of {{date, start_time, end_time, timezone}}
        - needs_clarification: boolean
        - notes: any relevant notes
        """
        
        try:
            from pydantic import BaseModel
            from typing import Optional as Opt
            
            class AvailabilitySlot(BaseModel):
                date: str
                start_time: str
                end_time: str
                timezone: str = "UTC"
            
            class ParsedAvailability(BaseModel):
                has_availability: bool
                slots: list[AvailabilitySlot] = []
                needs_clarification: bool = False
                notes: Opt[str] = None
            
            result = await client.generate_structured(
                prompt=prompt,
                response_model=ParsedAvailability,
                system="You are parsing emails for interview scheduling.",
            )
            
            return result.model_dump()
        except Exception as e:
            logger.error("parse_availability_failed", error=str(e))
            return None
    
    async def _process_availability_response(
        self,
        candidate: dict,
        availability: dict,
    ) -> dict:
        """Process parsed availability and try to schedule."""
        
        slots = availability.get("slots", [])
        if not slots:
            return {"status": "no_slots_found"}
        
        # Get candidate's application
        apps = candidate.get("applications", [])
        if not apps:
            return {"status": "no_application"}
        
        app = apps[0]
        job_id = app.get("job_id")
        
        # Get interviewers from job
        job = await self.ats.get_job(job_id)
        if not job:
            return {"status": "job_not_found"}
        
        interviewer_emails = [
            ht.get("email") for ht in job.get("hiring_team", [])
            if ht.get("email")
        ]
        
        if not interviewer_emails:
            return {"status": "no_interviewers"}
        
        # Check interviewer availability against candidate slots
        for slot in slots:
            try:
                start = datetime.fromisoformat(f"{slot['date']}T{slot['start_time']}")
                end = datetime.fromisoformat(f"{slot['date']}T{slot['end_time']}")
            except:
                continue
            
            # Check if interviewers are free
            schedule = await self.calendar.get_schedule(
                emails=interviewer_emails,
                start_time=start,
                end_time=end,
            )
            
            if "error" not in schedule:
                # Found a working slot - create the event
                event = await self.calendar.create_event(
                    organizer_email=self.settings.graph_user_email,
                    subject=f"Interview: {candidate.get('name')} for {job.get('title')}",
                    start_time=start,
                    end_time=end,
                    attendees=[self._get_candidate_email(candidate)] + interviewer_emails,
                    body_html=f"Interview with {candidate.get('name')}",
                    is_online_meeting=True,
                )
                
                if event:
                    # Write back to Greenhouse
                    gh_interview = await self.ats.create_scheduled_interview(
                        application_id=str(app.get('id')),
                        interview_type_id=str(app.get('current_stage', {}).get('id', '1')),
                        start_time=start.isoformat(),
                        end_time=end.isoformat(),
                        interviewers=[{"email": e} for e in interviewer_emails],
                        external_event_id=event.get('id'),
                        video_conferencing_url=event.get('teams_join_url'),
                    )
                    
                    logger.info(
                        "orchestrator_interview_scheduled",
                        candidate=candidate.get('name'),
                        outlook_event=event.get('id'),
                        gh_interview=gh_interview.get('id') if gh_interview else None,
                    )
                    
                    return {
                        "status": "scheduled",
                        "outlook_event_id": event.get('id'),
                        "gh_interview_id": gh_interview.get('id') if gh_interview else None,
                        "start": start.isoformat(),
                        "teams_url": event.get('teams_join_url'),
                    }
        
        return {"status": "no_matching_slot"}
    
    # =========================================================================
    # Workflow Executors (called after approval)
    # =========================================================================
    
    async def _execute_send_email(self, workflow) -> bool:
        """Execute sending an approved email."""
        
        if not workflow.artifact:
            logger.error("workflow_no_artifact", workflow_id=str(workflow.id))
            return False
        
        email_data = workflow.artifact.content
        
        # Queue email for approval via the email adapter
        draft = await self.email.queue_email(
            recipient_email=email_data.get("to_email"),
            recipient_name=email_data.get("to_name"),
            subject=email_data.get("subject"),
            body=email_data.get("body_html"),
            email_type="workflow",
            candidate_id=email_data.get("candidate_id"),
        )
        # Note: Email is queued, not sent directly. Approval required.
        result = draft is not None
        
        if result:
            logger.info(
                "workflow_email_sent",
                workflow_id=str(workflow.id),
                to=email_data.get("to_email"),
            )
            return True
        else:
            logger.error(
                "workflow_email_failed",
                workflow_id=str(workflow.id),
            )
            return False
    
    async def _execute_schedule_interview(self, workflow) -> bool:
        """Execute scheduling an approved interview."""
        
        context = workflow.context
        data = context.additional_data
        
        # Get slot from artifact
        if not workflow.artifact:
            return False
        
        slot = workflow.artifact.content.get("selected_slot")
        if not slot:
            return False
        
        # Create Outlook event
        event = await self.calendar.create_event(
            organizer_email=self.settings.graph_user_email,
            subject=f"Interview: {data.get('candidate_name')} for {data.get('job_title')}",
            start_time=datetime.fromisoformat(slot.get('start')),
            end_time=datetime.fromisoformat(slot.get('end')),
            attendees=[data.get('candidate_email')] + [
                i.get('email') for i in data.get('interviewers', [])
            ],
            is_online_meeting=True,
        )
        
        if not event:
            return False
        
        # Write to Greenhouse
        await self.ats.create_scheduled_interview(
            application_id=str(data.get('application_id')),
            interview_type_id="1",  # Would come from context
            start_time=slot.get('start'),
            end_time=slot.get('end'),
            interviewers=data.get('interviewers', []),
            external_event_id=event.get('id'),
            video_conferencing_url=event.get('teams_join_url'),
        )
        
        return True
    
    # =========================================================================
    # Helpers
    # =========================================================================
    
    def _get_candidate_email(self, candidate: dict) -> Optional[str]:
        """Extract email from candidate dict."""
        if candidate.get('email'):
            return candidate['email']
        
        emails = candidate.get('email_addresses', [])
        if emails:
            return emails[0].get('value')
        
        return None


# Global instance
_orchestrator: Optional[RecruitingOrchestrator] = None


def get_orchestrator() -> RecruitingOrchestrator:
    """Get the global orchestrator instance."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = RecruitingOrchestrator()
    return _orchestrator
