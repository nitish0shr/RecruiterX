"""
Sourcing Service
Assistive sourcing tools (NO scraping of prohibited sites).

FR-6: Search strategy assistant
FR-7: Outreach sequence builder
"""

from typing import Optional
from uuid import UUID
import structlog

from ..claude.client import get_claude_client
from ..claude.schemas import SearchStrategy, OutreachSequence, OutreachMessage
from ..core.audit import get_audit_logger

logger = structlog.get_logger()


SOURCING_SYSTEM_PROMPT = """You are an expert technical sourcer who finds great candidates.

You create:
- Effective boolean search strings for LinkedIn, GitHub, and other platforms
- Targeted company lists based on role requirements
- Compelling outreach messages that get responses

Your searches are:
- Specific enough to find relevant candidates
- Broad enough to not miss great people
- Free of discriminatory criteria

Your outreach is:
- Personalized and genuine
- Concise and respectful of time
- Clear about the opportunity
- Not pushy or salesy"""


class SourcingService:
    """
    Service for sourcing support and outreach.
    
    NOTE: This service generates search strategies and outreach templates.
    It does NOT scrape any websites directly. Candidate data must enter
    the system through approved sources.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.audit = get_audit_logger()
    
    async def generate_search_strategy(
        self,
        role_context: dict,
        actor_id: Optional[UUID] = None,
    ) -> SearchStrategy:
        """
        Generate a sourcing search strategy.
        
        Args:
            role_context: Dict containing:
                - title: Job title
                - level: Seniority level
                - skills: Required skills
                - locations: Target locations
                - remote_ok: Whether remote is acceptable
                - company_context: Type of companies to target
        
        Returns:
            SearchStrategy with boolean strings, title variations, etc.
        """
        prompt = f"""Create a sourcing strategy for this role:

Title: {role_context.get('title', 'Software Engineer')}
Level: {role_context.get('level', 'Senior')}

Required Skills:
{self._format_list(role_context.get('skills', []))}

Target Locations: {', '.join(role_context.get('locations', ['Remote']))}
Remote OK: {role_context.get('remote_ok', True)}

Company Context:
{role_context.get('company_context', 'Tech companies of all sizes')}

Generate:
1. Boolean search strings for LinkedIn, GitHub, and general search
2. Alternative job titles to search
3. Target companies likely to have these candidates
4. Priority vs secondary skills to filter on"""

        strategy = self.claude.generate_structured(
            prompt=prompt,
            response_model=SearchStrategy,
            system=SOURCING_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        logger.info(
            "search_strategy_generated",
            title=strategy.role_title,
            title_variations=len(strategy.title_variations),
            target_companies=len(strategy.target_companies),
        )
        
        return strategy
    
    async def generate_outreach_sequence(
        self,
        role_info: dict,
        candidate_persona: str,
        tone: str = "warm",
        num_messages: int = 3,
        actor_id: Optional[UUID] = None,
    ) -> OutreachSequence:
        """
        Generate an outreach message sequence.
        
        Args:
            role_info: Information about the role
            candidate_persona: Description of ideal candidate
            tone: "direct", "warm", "concise", or "enthusiastic"
            num_messages: Number of messages in sequence (2-5)
        
        Returns:
            OutreachSequence with personalized messages
        """
        prompt = f"""Create a {num_messages}-message outreach sequence for this sourcing campaign:

Role: {role_info.get('title', 'Software Engineer')} at {role_info.get('company', 'a growth-stage startup')}
Level: {role_info.get('level', 'Senior')}

What makes this role compelling:
{role_info.get('selling_points', 'Great team, interesting problems, competitive compensation')}

Target candidate persona:
{candidate_persona}

Tone: {tone}

Create {num_messages} messages:
1. Initial outreach (attention-grabbing but not gimmicky)
2. Follow-up if no response (add value, don't just "bump")
{"3. Final follow-up (graceful close)" if num_messages >= 3 else ""}
{"4. Re-engagement after time passes" if num_messages >= 4 else ""}
{"5. Referral ask if not interested" if num_messages >= 5 else ""}

Each message should:
- Be concise (under 150 words)
- Feel personal, not templated
- Have a clear ask
- Be appropriate for LinkedIn InMail or email"""

        sequence = self.claude.generate_structured(
            prompt=prompt,
            response_model=OutreachSequence,
            system=SOURCING_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        logger.info(
            "outreach_sequence_generated",
            role=sequence.role_title,
            messages=len(sequence.messages),
            tone=sequence.tone,
        )
        
        return sequence
    
    async def personalize_outreach(
        self,
        template: OutreachMessage,
        candidate_info: dict,
        actor_id: Optional[UUID] = None,
    ) -> str:
        """
        Personalize an outreach template for a specific candidate.
        
        Args:
            template: The outreach message template
            candidate_info: Dict with candidate details:
                - name: Candidate name
                - current_role: Current job title
                - current_company: Current employer
                - background_notes: Relevant background info
                - connection_points: Shared connections/interests
        
        Returns:
            Personalized message text
        """
        prompt = f"""Personalize this outreach message for a specific candidate:

Template:
{template.body}

Candidate:
Name: {candidate_info.get('name', 'there')}
Current Role: {candidate_info.get('current_role', 'their current position')}
Current Company: {candidate_info.get('current_company', 'their company')}

Background Notes:
{candidate_info.get('background_notes', 'No additional notes')}

Connection Points:
{candidate_info.get('connection_points', 'None identified')}

Personalize the message to feel genuine and relevant to this person.
Keep the core pitch but add personal touches.
Output only the personalized message, nothing else."""

        response = self.claude.generate(
            prompt=prompt,
            system=SOURCING_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        personalized = ""
        for block in response.content:
            if block.type == "text":
                personalized = block.text.strip()
                break
        
        logger.info(
            "outreach_personalized",
            candidate=candidate_info.get('name'),
        )
        
        return personalized
    
    async def generate_talent_map(
        self,
        role_context: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate a talent mapping template.
        
        Returns a structured template for tracking potential candidates
        by company, with suggested target companies.
        """
        prompt = f"""Create a talent mapping strategy for this role:

Title: {role_context.get('title', 'Software Engineer')}
Skills: {', '.join(role_context.get('skills', ['Python', 'AWS']))}
Location: {', '.join(role_context.get('locations', ['Remote']))}

For each company category, suggest specific companies and typical titles
to search for.

Output as JSON:
{{
    "categories": [
        {{
            "category": "Direct Competitors",
            "companies": ["Company A", "Company B"],
            "typical_titles": ["Title 1", "Title 2"],
            "sourcing_notes": "How to approach candidates from these companies"
        }}
    ],
    "total_estimated_talent_pool": "rough estimate",
    "recommended_approach": "overall strategy notes"
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=SOURCING_SYSTEM_PROMPT,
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
                talent_map = json.loads(response_text[start:end])
            else:
                talent_map = {"error": "Could not parse talent map"}
        except json.JSONDecodeError:
            talent_map = {"error": "Invalid JSON", "raw": response_text}
        
        logger.info(
            "talent_map_generated",
            categories=len(talent_map.get("categories", [])),
        )
        
        return talent_map
    
    def _format_list(self, items: list) -> str:
        """Format a list as bullet points."""
        if not items:
            return "- None specified"
        return "\n".join(f"- {item}" for item in items)


# Global service instance
_sourcing_service: Optional[SourcingService] = None


def get_sourcing_service() -> SourcingService:
    """Get the global sourcing service instance."""
    global _sourcing_service
    if _sourcing_service is None:
        _sourcing_service = SourcingService()
    return _sourcing_service
