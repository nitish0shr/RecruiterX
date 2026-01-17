"""
Interview Kit Service
Generates per-interviewer interview kits with questions and rubrics.

FR-12: Interview kit generator
"""

from typing import Optional
from uuid import UUID
import structlog

from ..claude.client import get_claude_client
from ..claude.schemas import InterviewKit, InterviewQuestion, RubricItem
from ..core.audit import get_audit_logger

logger = structlog.get_logger()


KIT_SYSTEM_PROMPT = """You are an expert interview designer creating structured interview kits.

Your interview kits are:
- Focused on specific competencies
- Designed to gather behavioral evidence
- Consistent across interviewers
- Free of illegal or biased questions

Each question should:
- Be open-ended and behavioral
- Target a specific competency
- Have clear "good answer" indicators
- Avoid leading or hypothetical framing (prefer "Tell me about a time...")

COMPLIANCE REMINDERS (always include in do_not_ask):
- Age, birth date, graduation year
- Marital/family status, pregnancy plans
- Religious beliefs or practices
- Disability or health conditions
- National origin or citizenship status
- Arrest record (convictions may be discussed per org policy)"""


class InterviewKitService:
    """
    Service for generating interview kits.
    
    Creates per-interviewer kits with competency-focused questions and rubrics.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.audit = get_audit_logger()
    
    async def generate_kit(
        self,
        interview_info: dict,
        candidate_info: dict,
        role_info: dict,
        actor_id: Optional[UUID] = None,
    ) -> InterviewKit:
        """
        Generate an interview kit for a specific interviewer.
        
        Args:
            interview_info: Dict with interview details:
                - interview_id
                - interview_type (technical, behavioral, etc.)
                - interviewer_name
                - competencies: List of competencies to assess
                - duration_minutes
            candidate_info: Dict with candidate background
            role_info: Dict with role requirements
        
        Returns:
            Structured InterviewKit
        """
        competencies = interview_info.get('competencies', ['general'])
        
        prompt = f"""Create an interview kit for this interview.

INTERVIEW INFO:
Type: {interview_info.get('interview_type', 'General')}
Interviewer: {interview_info.get('interviewer_name', 'Interviewer')}
Duration: {interview_info.get('duration_minutes', 45)} minutes
Competencies to Assess: {', '.join(competencies)}

CANDIDATE:
Name: {candidate_info.get('name', 'Candidate')}
Background: {candidate_info.get('background', 'See resume')}
Areas to Explore: {candidate_info.get('areas_to_explore', 'Standard interview')}

ROLE:
Title: {role_info.get('title', 'Open Position')}
Level: {role_info.get('level', 'Not specified')}
Key Requirements: {', '.join(role_info.get('requirements', [])[:5])}

---

Create a kit with:
1. 4-6 questions targeting the assigned competencies
2. "What good looks like" for each question
3. A rubric with behavioral anchors for each rating level
4. Brief candidate context (what to know going in)

Focus questions on the specific competencies assigned to this interviewer.
Use behavioral format: "Tell me about a time when..."
"""

        kit = self.claude.generate_structured(
            prompt=prompt,
            response_model=InterviewKit,
            system=KIT_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        # Ensure interview_id is set
        kit.interview_id = interview_info.get('interview_id', 'unknown')
        
        logger.info(
            "interview_kit_generated",
            interview_id=kit.interview_id,
            interviewer=kit.interviewer_name,
            questions=len(kit.questions),
            competencies=kit.competencies,
        )
        
        return kit
    
    async def generate_all_kits(
        self,
        interview_loop: list[dict],
        candidate_info: dict,
        role_info: dict,
        actor_id: Optional[UUID] = None,
    ) -> list[InterviewKit]:
        """
        Generate kits for all interviews in a loop.
        
        Args:
            interview_loop: List of interview info dicts
            candidate_info: Candidate background
            role_info: Role requirements
        
        Returns:
            List of InterviewKits, one per interview
        """
        kits = []
        
        for interview in interview_loop:
            kit = await self.generate_kit(
                interview_info=interview,
                candidate_info=candidate_info,
                role_info=role_info,
                actor_id=actor_id,
            )
            kits.append(kit)
        
        logger.info(
            "interview_loop_kits_generated",
            candidate=candidate_info.get('name'),
            kit_count=len(kits),
        )
        
        return kits
    
    async def generate_questions_for_competency(
        self,
        competency: str,
        role_context: str,
        level: str = "Senior",
        count: int = 5,
        actor_id: Optional[UUID] = None,
    ) -> list[dict]:
        """
        Generate interview questions for a specific competency.
        
        Useful for building question banks.
        """
        prompt = f"""Generate {count} behavioral interview questions for this competency.

COMPETENCY: {competency}
ROLE CONTEXT: {role_context}
LEVEL: {level}

For each question, provide:
1. The question (behavioral format preferred)
2. What you're assessing
3. What a strong answer looks like
4. Follow-up probes

Output as JSON array:
[
    {{
        "question": "Tell me about a time when...",
        "assessing": "what this question reveals",
        "strong_answer": "indicators of a good response",
        "probes": ["follow-up 1", "follow-up 2"]
    }}
]"""

        response = self.claude.generate(
            prompt=prompt,
            system=KIT_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        import json
        try:
            start = response_text.find("[")
            end = response_text.rfind("]") + 1
            if start >= 0 and end > start:
                questions = json.loads(response_text[start:end])
            else:
                questions = []
        except json.JSONDecodeError:
            questions = []
        
        logger.info(
            "competency_questions_generated",
            competency=competency,
            count=len(questions),
        )
        
        return questions
    
    async def generate_rubric(
        self,
        competency: str,
        role_level: str = "Senior",
        actor_id: Optional[UUID] = None,
    ) -> RubricItem:
        """
        Generate a detailed rubric for a competency.
        """
        prompt = f"""Create a detailed evaluation rubric for this competency.

COMPETENCY: {competency}
ROLE LEVEL: {role_level}

Create behavioral anchors for each rating level:
- Strong Yes: Exceptional demonstration
- Yes: Solid demonstration
- Mixed: Some evidence, some concerns
- No: Did not demonstrate
- Strong No: Concerning gaps

Be specific and behavioral. Avoid vague language."""

        rubric = self.claude.generate_structured(
            prompt=prompt,
            response_model=RubricItem,
            system=KIT_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        return rubric


# Global service instance
_kit_service: Optional[InterviewKitService] = None


def get_kit_service() -> InterviewKitService:
    """Get the global interview kit service instance."""
    global _kit_service
    if _kit_service is None:
        _kit_service = InterviewKitService()
    return _kit_service
