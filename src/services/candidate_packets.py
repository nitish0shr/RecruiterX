"""
Candidate Packet Service
Builds structured candidate summaries for hiring manager review.

FR-4: Candidate packet builder
FR-5: Resume + note summarization

IMPORTANT: This service summarizes what we know and don't know.
It does NOT compute fit scores, rankings, or hire/reject recommendations.
"""

from typing import Optional
from uuid import UUID
import structlog

from ..claude.client import get_claude_client
from ..claude.schemas import CandidatePacket, EvidenceHighlight, RequirementCheck
from ..core.audit import get_audit_logger
from ..core.permissions import get_safety_validator

logger = structlog.get_logger()


PACKET_SYSTEM_PROMPT = """You are an expert recruiting analyst creating candidate summaries.

Your summaries are:
- Objective and evidence-based
- Clear about what is known vs unknown
- Focused on job-relevant information
- Neutral in tone (no value judgments)

CRITICAL RULES:
1. NEVER assign a fit score, ranking, or percentage
2. NEVER recommend hire/reject/advance decisions
3. NEVER use phrases like "perfect fit", "not qualified", or "should hire"
4. DO identify what evidence exists and what questions remain
5. DO highlight specific, verifiable claims from the resume

Frame gaps as questions to explore, not as negatives."""


class CandidatePacketService:
    """
    Service for building structured candidate packets.
    
    Packets summarize candidate information without scoring or ranking.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.audit = get_audit_logger()
        self.safety = get_safety_validator()
    
    async def build_packet(
        self,
        candidate: dict,
        requisition: dict,
        actor_id: Optional[UUID] = None,
    ) -> CandidatePacket:
        """
        Build a structured candidate packet.
        
        Args:
            candidate: Dict with candidate data (name, resume_text, etc.)
            requisition: Dict with role requirements
        
        Returns:
            CandidatePacket with structured summary (NO scores)
        """
        prompt = f"""Create a structured candidate packet for hiring manager review.

CANDIDATE:
Name: {candidate.get('name', 'Unknown')}
Current Role: {candidate.get('current_title', 'Not specified')}
Current Company: {candidate.get('current_company', 'Not specified')}
Location: {candidate.get('location', 'Not specified')}

Resume/Profile:
{candidate.get('resume_text', 'No resume text available')[:6000]}

---

ROLE REQUIREMENTS:
Title: {requisition.get('title', 'Open Position')}
Level: {requisition.get('level', 'Not specified')}

Must-Have Requirements:
{self._format_list(requisition.get('requirements', requisition.get('must_haves', [])))}

Nice-to-Have:
{self._format_list(requisition.get('nice_to_haves', []))}

---

Create a packet that:
1. Summarizes the candidate's background (2-3 sentences)
2. Identifies evidence for each requirement (with source quotes)
3. Flags what we don't know yet
4. Suggests follow-up questions for interviews
5. Notes any logistics info (location, availability)

DO NOT:
- Assign a fit score or ranking
- Make hire/reject recommendations
- Use judgmental language"""

        packet = self.claude.generate_structured(
            prompt=prompt,
            response_model=CandidatePacket,
            system=PACKET_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        # Validate the packet for safety
        is_valid, issues = self.safety.validate_candidate_packet(packet.model_dump())
        if not is_valid:
            logger.warning(
                "packet_safety_issues",
                candidate=candidate.get('name'),
                issues=issues,
            )
        
        logger.info(
            "candidate_packet_built",
            candidate=candidate.get('name'),
            evidence_count=len(packet.evidence_highlights),
            questions_count=len(packet.follow_up_questions),
        )
        
        return packet
    
    async def summarize_resume(
        self,
        resume_text: str,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Create a one-page summary of a resume.
        
        Returns structured summary for quick review.
        """
        prompt = f"""Summarize this resume into a structured one-page overview.

RESUME:
{resume_text[:8000]}

---

Create a summary with:
1. **Overview** (2-3 sentences on who they are)
2. **Experience Timeline** (companies, roles, dates - bullet points)
3. **Key Skills** (technical and soft skills mentioned)
4. **Notable Achievements** (specific accomplishments with numbers if available)
5. **Education** (degrees, institutions)
6. **What's Not Clear** (gaps or unclear areas to explore)

Output as JSON:
{{
    "overview": "...",
    "experience": [
        {{"company": "...", "role": "...", "dates": "...", "highlights": ["..."]}}
    ],
    "skills": {{"technical": ["..."], "soft": ["..."]}},
    "achievements": ["..."],
    "education": ["..."],
    "unclear": ["..."]
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=PACKET_SYSTEM_PROMPT,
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
                summary = json.loads(response_text[start:end])
            else:
                summary = {"error": "Could not parse summary", "raw": response_text}
        except json.JSONDecodeError:
            summary = {"error": "Invalid JSON", "raw": response_text}
        
        logger.info("resume_summarized")
        
        return summary
    
    async def update_packet_with_new_info(
        self,
        existing_packet: CandidatePacket,
        new_info: str,
        info_source: str,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Update a candidate packet with newly learned information.
        
        Tracks what changed for audit purposes.
        """
        prompt = f"""Update this candidate packet with new information.

EXISTING PACKET:
{existing_packet.model_dump_json(indent=2)}

---

NEW INFORMATION:
Source: {info_source}

{new_info}

---

Analyze:
1. What new evidence does this provide?
2. What questions from the packet are now answered?
3. What new questions arise?
4. Have any observations changed?

Output as JSON:
{{
    "new_evidence": [
        {{"claim": "...", "source_snippet": "...", "source_location": "{info_source}"}}
    ],
    "questions_answered": [
        {{"question": "...", "answer": "..."}}
    ],
    "new_questions": ["..."],
    "updated_observations": ["..."],
    "summary_of_changes": "..."
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=PACKET_SYSTEM_PROMPT,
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
                update = json.loads(response_text[start:end])
            else:
                update = {"error": "Could not parse update"}
        except json.JSONDecodeError:
            update = {"error": "Invalid JSON"}
        
        logger.info(
            "packet_updated",
            source=info_source,
            new_evidence=len(update.get("new_evidence", [])),
        )
        
        return update
    
    def _format_list(self, items: list) -> str:
        """Format a list as bullet points."""
        if not items:
            return "- None specified"
        return "\n".join(f"- {item}" for item in items)


# Global service instance
_packet_service: Optional[CandidatePacketService] = None


def get_packet_service() -> CandidatePacketService:
    """Get the global candidate packet service instance."""
    global _packet_service
    if _packet_service is None:
        _packet_service = CandidatePacketService()
    return _packet_service
