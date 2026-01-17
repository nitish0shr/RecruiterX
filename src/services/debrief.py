"""
Debrief Packet Service
Aggregates interview feedback into structured debrief packets.

FR-13: Debrief packet generator

IMPORTANT: This service summarizes interview signals and identifies patterns.
It does NOT make or recommend hiring decisions - those are human-owned.
"""

from typing import Optional
from uuid import UUID
import structlog

from ..claude.client import get_claude_client
from ..claude.schemas import DebriefPacket, InterviewerSummary, SignalMapEntry
from ..core.audit import get_audit_logger
from ..core.permissions import get_safety_validator

logger = structlog.get_logger()


DEBRIEF_SYSTEM_PROMPT = """You are an expert at synthesizing interview feedback.

Your debrief packets are:
- Objective and evidence-based
- Organized by competency
- Clear about consensus vs disagreement
- Honest about remaining questions

CRITICAL RULES:
1. NEVER recommend hire/reject/advance decisions
2. NEVER use phrases like "should hire", "not recommended", or "pass"
3. DO summarize what interviewers observed
4. DO identify where interviewers agree vs disagree
5. DO highlight open questions that remain

The "logistics_next_steps" field is for LOGISTICS ONLY:
- "Schedule reference calls"
- "Arrange follow-up technical screen"
- "Pending compensation discussion"

NEVER include decision language in logistics_next_steps."""


class DebriefPacketService:
    """
    Service for generating debrief packets from interview feedback.
    
    Summarizes signals without making hiring recommendations.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.audit = get_audit_logger()
        self.safety = get_safety_validator()
    
    async def generate_packet(
        self,
        candidate_info: dict,
        role_info: dict,
        interview_feedback: list[dict],
        actor_id: Optional[UUID] = None,
    ) -> DebriefPacket:
        """
        Generate a debrief packet from interview feedback.
        
        Args:
            candidate_info: Dict with candidate details
            role_info: Dict with role information
            interview_feedback: List of feedback dicts, each with:
                - interviewer_name
                - interview_type
                - competencies_assessed
                - signal (strong_yes, yes, mixed, no, strong_no)
                - notes / observations
                - strengths
                - concerns
        
        Returns:
            Structured DebriefPacket (NO hire/reject recommendations)
        """
        # Format feedback for the prompt
        formatted_feedback = self._format_feedback(interview_feedback)
        
        prompt = f"""Create a debrief packet summarizing all interview feedback.

CANDIDATE:
Name: {candidate_info.get('name', 'Candidate')}
Role Applied For: {role_info.get('title', 'Open Position')}

---

INTERVIEW FEEDBACK:

{formatted_feedback}

---

ROLE COMPETENCIES:
{', '.join(role_info.get('competencies', ['Not specified']))}

---

Create a debrief packet that:
1. Summarizes each interviewer's feedback
2. Maps signals to competencies (who assessed what, what they found)
3. Identifies where interviewers agree
4. Highlights any contradictions or disagreements
5. Lists remaining open questions

For logistics_next_steps, include ONLY process items like:
- "Schedule reference calls"
- "Clarify timeline with candidate"

DO NOT include any hiring recommendations."""

        packet = self.claude.generate_structured(
            prompt=prompt,
            response_model=DebriefPacket,
            system=DEBRIEF_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        # Set IDs
        packet.candidate_id = candidate_info.get('id', 'unknown')
        packet.candidate_name = candidate_info.get('name', 'Unknown')
        packet.role_id = role_info.get('id', 'unknown')
        packet.role_title = role_info.get('title', 'Open Position')
        
        # Validate for safety
        is_valid, issues = self.safety.validate_candidate_packet(packet.model_dump())
        if not is_valid:
            logger.warning(
                "debrief_packet_safety_issues",
                candidate=candidate_info.get('name'),
                issues=issues,
            )
        
        logger.info(
            "debrief_packet_generated",
            candidate=candidate_info.get('name'),
            interviewers=len(packet.interviewer_summaries),
            contradictions=len(packet.contradictions),
        )
        
        return packet
    
    async def summarize_single_interview(
        self,
        interview_notes: str,
        interviewer_name: str,
        interview_type: str,
        competencies: list[str],
        actor_id: Optional[UUID] = None,
    ) -> InterviewerSummary:
        """
        Summarize a single interviewer's notes into structured feedback.
        
        Useful for processing raw interview notes.
        """
        prompt = f"""Summarize this interview feedback.

INTERVIEWER: {interviewer_name}
INTERVIEW TYPE: {interview_type}
COMPETENCIES ASSESSED: {', '.join(competencies)}

RAW NOTES:
{interview_notes[:4000]}

---

Create a structured summary with:
1. Overall signal (strong_yes, yes, mixed, no, strong_no)
2. Key evidence supporting the signal
3. Specific strengths observed
4. Any concerns raised

Be objective and evidence-based."""

        summary = self.claude.generate_structured(
            prompt=prompt,
            response_model=InterviewerSummary,
            system=DEBRIEF_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        # Ensure interviewer info is set
        summary.interviewer_name = interviewer_name
        summary.interview_type = interview_type
        summary.competencies_assessed = competencies
        
        logger.info(
            "interview_summarized",
            interviewer=interviewer_name,
            signal=summary.signal,
        )
        
        return summary
    
    async def identify_contradictions(
        self,
        feedback_items: list[InterviewerSummary],
        actor_id: Optional[UUID] = None,
    ) -> list[str]:
        """
        Analyze feedback for contradictions between interviewers.
        """
        # Format summaries
        formatted = "\n\n".join([
            f"**{f.interviewer_name}** ({f.interview_type}):\n"
            f"Signal: {f.signal}\n"
            f"Evidence: {', '.join(f.key_evidence[:3])}\n"
            f"Concerns: {', '.join(f.concerns) if f.concerns else 'None'}"
            for f in feedback_items
        ])
        
        prompt = f"""Analyze this interview feedback for contradictions.

{formatted}

---

Identify any areas where interviewers:
1. Gave different signals for the same competency
2. Made conflicting observations
3. Reached different conclusions from similar evidence

Output as a JSON array of contradiction descriptions:
["Contradiction 1: ...", "Contradiction 2: ..."]

If no contradictions, return an empty array: []"""

        response = self.claude.generate(
            prompt=prompt,
            system=DEBRIEF_SYSTEM_PROMPT,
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
                contradictions = json.loads(response_text[start:end])
            else:
                contradictions = []
        except json.JSONDecodeError:
            contradictions = []
        
        return contradictions
    
    async def generate_signal_map(
        self,
        feedback_items: list[InterviewerSummary],
        competencies: list[str],
        actor_id: Optional[UUID] = None,
    ) -> list[SignalMapEntry]:
        """
        Create a competency-level signal map across all interviewers.
        """
        entries = []
        
        for competency in competencies:
            signals = {}
            evidence = []
            
            for feedback in feedback_items:
                if competency.lower() in [c.lower() for c in feedback.competencies_assessed]:
                    signals[feedback.interviewer_name] = feedback.signal
                    evidence.extend(feedback.key_evidence[:2])
            
            if signals:
                # Determine consensus
                signal_values = list(signals.values())
                if len(set(signal_values)) == 1:
                    consensus = signal_values[0]
                else:
                    consensus = None
                
                entries.append(SignalMapEntry(
                    competency=competency,
                    signals=signals,
                    consensus=consensus,
                    evidence=evidence[:5],
                ))
        
        return entries
    
    def _format_feedback(self, feedback_list: list[dict]) -> str:
        """Format feedback list for the prompt."""
        formatted = []
        for i, fb in enumerate(feedback_list, 1):
            section = f"""
### Interviewer {i}: {fb.get('interviewer_name', 'Unknown')}
Type: {fb.get('interview_type', 'Interview')}
Competencies: {', '.join(fb.get('competencies_assessed', []))}
Signal: {fb.get('signal', 'Not provided')}

Observations:
{fb.get('notes', fb.get('observations', 'No notes'))}

Strengths: {', '.join(fb.get('strengths', ['None noted']))}
Concerns: {', '.join(fb.get('concerns', ['None noted']))}
"""
            formatted.append(section)
        
        return "\n".join(formatted)


# Global service instance
_debrief_service: Optional[DebriefPacketService] = None


def get_debrief_service() -> DebriefPacketService:
    """Get the global debrief packet service instance."""
    global _debrief_service
    if _debrief_service is None:
        _debrief_service = DebriefPacketService()
    return _debrief_service
