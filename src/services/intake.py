"""
Intake Service
Handles requisition intake and JD generation.

FR-1: Intake form/workflow
FR-2: JD generation
FR-3: Interview plan generator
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
from ..core.audit import get_audit_logger
from ..claude.client import get_claude_client
from ..claude.schemas import JobDescription, InterviewKit

logger = structlog.get_logger()


# System prompts for different generation tasks
JD_SYSTEM_PROMPT = """You are an expert technical recruiter and job description writer.

Your job descriptions are:
- Clear and specific about responsibilities
- Honest about requirements (distinguish must-haves from nice-to-haves)
- Inclusive and free of biased language
- Engaging without being gimmicky

You write in a professional but approachable tone.
Always include an EEO statement at the end."""

INTERVIEW_PLAN_SYSTEM_PROMPT = """You are an expert interview designer who creates structured, 
competency-based interview processes.

Your interview plans:
- Assess real job-relevant skills
- Distribute competency coverage across interviewers
- Include behavioral and technical questions
- Have clear rubrics for consistent evaluation
- Avoid illegal or biased questions

Design for signal quality, not interview theater."""


class IntakeService:
    """
    Service for requisition intake and JD/interview plan generation.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.workflow_engine = WorkflowEngine()
        self.audit = get_audit_logger()
    
    async def create_requisition_draft(
        self,
        intake_data: dict,
        created_by: Optional[UUID] = None,
    ) -> dict:
        """
        Create a new requisition from intake data.
        
        Args:
            intake_data: Structured intake form data with:
                - title: Job title
                - level: Seniority level
                - department: Department/team
                - location: Location/remote policy
                - must_haves: Required skills/qualifications
                - nice_to_haves: Preferred qualifications
                - team_context: Team and role context
                - headcount: Number of positions
                - timeline: Hiring timeline
        
        Returns:
            Draft requisition with generated JD
        """
        logger.info("creating_requisition_draft", title=intake_data.get("title"))
        
        # Create workflow for tracking
        workflow = self.workflow_engine.create_workflow(
            workflow_type=WorkflowType.JD_GENERATION,
            context=WorkflowContext(additional_data=intake_data),
            created_by=created_by,
        )
        
        # Generate JD
        jd = await self.generate_job_description(intake_data, created_by)
        
        # Generate interview plan
        interview_plan = await self.generate_interview_plan(intake_data, jd, created_by)
        
        # Create the requisition draft
        requisition = {
            "intake_data": intake_data,
            "jd_draft": jd.model_dump(),
            "interview_plan": interview_plan,
            "status": "draft",
            "workflow_id": str(workflow.id),
        }
        
        # Set artifact on workflow
        self.workflow_engine.set_artifact(
            workflow,
            WorkflowArtifact(
                content_type="requisition",
                content=requisition,
            )
        )
        
        logger.info(
            "requisition_draft_created",
            title=intake_data.get("title"),
            workflow_id=str(workflow.id),
        )
        
        return requisition
    
    async def generate_job_description(
        self,
        intake_data: dict,
        actor_id: Optional[UUID] = None,
        variant: str = "external",
    ) -> JobDescription:
        """
        Generate a job description from intake data.
        
        Args:
            intake_data: Requisition intake data
            variant: "external" (public posting) or "internal" (internal posting)
        
        Returns:
            Structured JobDescription
        """
        prompt = f"""Generate a job description for the following role:

Title: {intake_data.get('title', 'Software Engineer')}
Level: {intake_data.get('level', 'Senior')}
Department: {intake_data.get('department', 'Engineering')}
Location: {intake_data.get('location', 'Remote')}

Must-have qualifications:
{self._format_list(intake_data.get('must_haves', []))}

Nice-to-have qualifications:
{self._format_list(intake_data.get('nice_to_haves', []))}

Team context:
{intake_data.get('team_context', 'A collaborative engineering team focused on building great products.')}

Variant: {variant} ({"for public job boards" if variant == "external" else "for internal employees"})

Generate a complete, professional job description."""

        jd = self.claude.generate_structured(
            prompt=prompt,
            response_model=JobDescription,
            system=JD_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        logger.info(
            "jd_generated",
            title=jd.title,
            variant=variant,
        )
        
        return jd
    
    async def generate_interview_plan(
        self,
        intake_data: dict,
        jd: JobDescription,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate an interview plan based on the JD and requirements.
        
        Returns a structured interview plan with stages, competencies,
        and panel suggestions.
        """
        prompt = f"""Design an interview process for this role:

Title: {jd.title}
Level: {jd.level}

Key Requirements:
{self._format_list(jd.requirements)}

Nice-to-haves:
{self._format_list(jd.nice_to_have)}

Create an interview plan with:
1. Interview stages (typically 3-5)
2. Competencies to assess at each stage
3. Suggested panel composition
4. Key areas to probe

Output as JSON with this structure:
{{
    "stages": [
        {{
            "name": "Phone Screen",
            "duration_minutes": 30,
            "interviewer_type": "Recruiter",
            "competencies": ["communication", "basic_fit"],
            "focus": "Initial screening and candidate interest"
        }}
    ],
    "competencies": [
        {{
            "name": "technical_skills",
            "description": "Core technical abilities for the role",
            "assessed_in": ["technical_interview"]
        }}
    ],
    "notes": "Additional notes about the interview process"
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=INTERVIEW_PLAN_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        # Extract JSON from response
        import json
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        # Try to parse JSON from the response
        try:
            # Find JSON in the response
            start = response_text.find("{")
            end = response_text.rfind("}") + 1
            if start >= 0 and end > start:
                plan = json.loads(response_text[start:end])
            else:
                plan = {"error": "Could not parse interview plan", "raw": response_text}
        except json.JSONDecodeError:
            plan = {"error": "Invalid JSON in response", "raw": response_text}
        
        logger.info("interview_plan_generated", stages=len(plan.get("stages", [])))
        
        return plan
    
    async def generate_scorecards(
        self,
        requisition: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate scorecards for each interview stage.
        
        Returns a dict mapping stage name to scorecard rubric.
        """
        interview_plan = requisition.get("interview_plan", {})
        stages = interview_plan.get("stages", [])
        competencies = interview_plan.get("competencies", [])
        
        scorecards = {}
        
        for stage in stages:
            stage_name = stage.get("name", "Interview")
            stage_competencies = stage.get("competencies", [])
            
            prompt = f"""Create a scorecard for the "{stage_name}" interview stage.

Competencies to assess: {', '.join(stage_competencies)}

All competencies in this role:
{self._format_list([c.get('name') + ': ' + c.get('description', '') for c in competencies])}

Create a rubric with:
- Clear behavioral anchors for each rating level (Strong Yes, Yes, Mixed, No, Strong No)
- 3-5 key questions to ask
- What good answers look like
- Red flags to watch for

Output as JSON with structure:
{{
    "stage": "{stage_name}",
    "criteria": [
        {{
            "competency": "name",
            "question": "sample question",
            "strong_yes": "behavioral anchor",
            "yes": "behavioral anchor",
            "mixed": "behavioral anchor",
            "no": "behavioral anchor",
            "strong_no": "behavioral anchor"
        }}
    ],
    "red_flags": ["list of concerning signals"],
    "do_not_ask": ["legally problematic topics"]
}}"""

            response = self.claude.generate(
                prompt=prompt,
                system=INTERVIEW_PLAN_SYSTEM_PROMPT,
                actor_id=actor_id,
            )
            
            response_text = ""
            for block in response.content:
                if block.type == "text":
                    response_text = block.text
                    break
            
            try:
                import json
                start = response_text.find("{")
                end = response_text.rfind("}") + 1
                if start >= 0 and end > start:
                    scorecards[stage_name] = json.loads(response_text[start:end])
                else:
                    scorecards[stage_name] = {"error": "Could not parse scorecard"}
            except json.JSONDecodeError:
                scorecards[stage_name] = {"error": "Invalid JSON"}
        
        logger.info("scorecards_generated", stages=list(scorecards.keys()))
        
        return scorecards
    
    def _format_list(self, items: list) -> str:
        """Format a list as bullet points."""
        if not items:
            return "- None specified"
        return "\n".join(f"- {item}" for item in items)


# Global service instance
_intake_service: Optional[IntakeService] = None


def get_intake_service() -> IntakeService:
    """Get the global intake service instance."""
    global _intake_service
    if _intake_service is None:
        _intake_service = IntakeService()
    return _intake_service
