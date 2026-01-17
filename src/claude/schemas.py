"""
Structured Output Schemas
Pydantic models for Claude's structured outputs.

These schemas ensure consistent, parseable responses for:
- Candidate packets
- Interview kits
- Debrief packets
- JD drafts
- Outreach sequences

IMPORTANT: These schemas deliberately exclude fit scores, rankings,
or any hire/reject recommendations. The system summarizes and structures
information—humans make decisions.
"""

from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field


# ==============================================================================
# Candidate Packet (FR-4, FR-5)
# ==============================================================================

class EvidenceHighlight(BaseModel):
    """A specific piece of evidence from the candidate's materials."""
    claim: str = Field(description="The claim or skill being evidenced")
    source_snippet: str = Field(description="Direct quote or paraphrase from source")
    source_location: str = Field(description="Where this was found, e.g., 'Resume, Experience section'")


class RequirementCheck(BaseModel):
    """Assessment of whether a requirement is met, with evidence."""
    requirement: str = Field(description="The job requirement being checked")
    status: Literal["met", "partially_met", "unknown", "not_observed"] = Field(
        description="Whether the requirement appears to be met"
    )
    evidence: Optional[str] = Field(
        default=None,
        description="Supporting evidence if available"
    )
    follow_up_question: Optional[str] = Field(
        default=None,
        description="Question to clarify this in an interview"
    )


class CandidatePacket(BaseModel):
    """
    Structured candidate summary for hiring manager review.
    
    NOTE: This is NOT a scoring or ranking tool. It summarizes what we know
    and don't know about a candidate. Humans decide fit.
    """
    candidate_id: str
    role_id: str
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    
    # Summary section
    summary: str = Field(
        description="2-3 sentence overview of the candidate's background"
    )
    
    # What we know
    evidence_highlights: list[EvidenceHighlight] = Field(
        description="Key evidence points from the candidate's materials"
    )
    
    # Requirements checklist (NOT a score)
    requirements_checklist: list[RequirementCheck] = Field(
        description="How the candidate's profile maps to job requirements"
    )
    
    # What we don't know / need to explore
    follow_up_questions: list[str] = Field(
        description="Questions to ask to fill knowledge gaps"
    )
    
    # Logistics info
    logistics: dict = Field(
        default_factory=dict,
        description="Location, availability, timezone, etc."
    )
    
    # Neutral observations (NOT red flags or concerns)
    observations: list[str] = Field(
        default_factory=list,
        description="Neutral observations that may warrant follow-up, e.g., 'Career gap 2019-2020'"
    )


# ==============================================================================
# Interview Kit (FR-12)
# ==============================================================================

class InterviewQuestion(BaseModel):
    """A structured interview question with evaluation guidance."""
    question: str = Field(description="The interview question")
    competency: str = Field(description="The competency this question assesses")
    what_good_looks_like: str = Field(
        description="Description of a strong answer"
    )
    what_to_probe: Optional[str] = Field(
        default=None,
        description="Follow-up areas to explore"
    )


class RubricItem(BaseModel):
    """A rubric item for consistent evaluation."""
    competency: str
    strong_yes: str = Field(description="Behavioral anchor for 'Strong Yes'")
    yes: str = Field(description="Behavioral anchor for 'Yes'")
    mixed: str = Field(description="Behavioral anchor for 'Mixed'")
    no: str = Field(description="Behavioral anchor for 'No'")
    strong_no: str = Field(description="Behavioral anchor for 'Strong No'")


class InterviewKit(BaseModel):
    """
    Complete interview kit for a single interviewer.
    
    Contains focus area, questions, rubric, and compliance reminders.
    """
    interview_id: str
    candidate_name: str
    role_title: str
    interviewer_name: str
    interview_type: str = Field(
        description="e.g., 'Technical', 'Behavioral', 'Hiring Manager'"
    )
    
    # Focus areas
    competencies: list[str] = Field(
        description="The competencies this interviewer should focus on"
    )
    
    # Questions
    questions: list[InterviewQuestion] = Field(
        description="Prepared questions for the interview"
    )
    
    # Rubric
    rubric: list[RubricItem] = Field(
        description="Evaluation rubric for each competency"
    )
    
    # Compliance
    do_not_ask: list[str] = Field(
        default_factory=lambda: [
            "Age, birth date, or graduation year",
            "Marital or family status",
            "Religious beliefs or practices",
            "Disability or health conditions",
            "National origin or citizenship",
            "Arrest record (convictions may be discussed per policy)",
        ],
        description="Topics to avoid per legal/policy requirements"
    )
    
    # Candidate context (what to know going in)
    candidate_context: Optional[str] = Field(
        default=None,
        description="Relevant background for the interviewer"
    )


# ==============================================================================
# Debrief Packet (FR-13)
# ==============================================================================

class InterviewerSummary(BaseModel):
    """Summary of a single interviewer's feedback."""
    interviewer_name: str
    interview_type: str
    competencies_assessed: list[str]
    
    signal: Literal["strong_yes", "yes", "mixed", "no", "strong_no"] = Field(
        description="The interviewer's overall signal"
    )
    
    key_evidence: list[str] = Field(
        description="Key observations supporting the signal"
    )
    
    concerns: list[str] = Field(
        default_factory=list,
        description="Any concerns raised by this interviewer"
    )
    
    strengths: list[str] = Field(
        default_factory=list,
        description="Strengths observed by this interviewer"
    )


class SignalMapEntry(BaseModel):
    """Aggregated signal for a single competency across interviewers."""
    competency: str
    signals: dict[str, str] = Field(
        description="Interviewer name → signal mapping"
    )
    consensus: Optional[str] = Field(
        default=None,
        description="Consensus view if clear, otherwise None"
    )
    evidence: list[str] = Field(
        description="Supporting evidence quotes"
    )


class DebriefPacket(BaseModel):
    """
    Comprehensive debrief packet aggregating all interview feedback.
    
    NOTE: This packet summarizes evidence. It does NOT make or recommend
    hiring decisions. "Next step recommendations" are logistics only
    (e.g., "schedule follow-up technical screen") not verdicts.
    """
    candidate_id: str
    candidate_name: str
    role_id: str
    role_title: str
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    
    # Per-interviewer summaries
    interviewer_summaries: list[InterviewerSummary] = Field(
        description="Summary from each interviewer"
    )
    
    # Aggregated signal map
    signal_map: list[SignalMapEntry] = Field(
        description="Competency-level signal aggregation"
    )
    
    # Open questions
    open_questions: list[str] = Field(
        description="Questions that remain unanswered"
    )
    
    # Contradictions between interviewers
    contradictions: list[str] = Field(
        default_factory=list,
        description="Areas where interviewers disagreed"
    )
    
    # Logistics-only next steps (NOT hire/reject recommendations)
    logistics_next_steps: list[str] = Field(
        default_factory=list,
        description="Suggested logistics actions, e.g., 'schedule reference calls'"
    )


# ==============================================================================
# JD Generation (FR-2)
# ==============================================================================

class JobDescription(BaseModel):
    """Generated job description."""
    title: str
    level: str = Field(description="e.g., 'Senior', 'Staff', 'Principal'")
    location: str
    remote_policy: str = Field(description="e.g., 'Remote', 'Hybrid', 'On-site'")
    
    # Content sections
    about_role: str = Field(description="2-3 paragraph role overview")
    responsibilities: list[str] = Field(description="Key responsibilities")
    requirements: list[str] = Field(description="Must-have qualifications")
    nice_to_have: list[str] = Field(description="Preferred qualifications")
    
    # Benefits/perks (optional)
    benefits: list[str] = Field(default_factory=list)
    
    # Process info
    interview_process: Optional[str] = Field(
        default=None,
        description="Overview of the interview process"
    )
    
    # Compliance
    eeo_statement: str = Field(
        default="We are an equal opportunity employer and value diversity."
    )


# ==============================================================================
# Outreach Sequence (FR-7)
# ==============================================================================

class OutreachMessage(BaseModel):
    """A single message in an outreach sequence."""
    sequence_number: int = Field(description="1, 2, 3, etc.")
    channel: Literal["email", "linkedin"] = Field(default="email")
    subject: Optional[str] = Field(default=None, description="Email subject")
    body: str = Field(description="Message body")
    send_delay_days: int = Field(
        default=0,
        description="Days to wait after previous message"
    )


class OutreachSequence(BaseModel):
    """Complete outreach sequence for a sourcing campaign."""
    role_title: str
    target_persona: str = Field(
        description="Description of ideal candidate profile"
    )
    tone: Literal["direct", "warm", "concise", "enthusiastic"] = Field(
        default="warm"
    )
    messages: list[OutreachMessage] = Field(
        description="The sequence of messages"
    )


# ==============================================================================
# Email Intent Classification (FR-8)
# ==============================================================================

class EmailIntent(BaseModel):
    """Classification of a candidate's email reply."""
    intent: Literal[
        "interested",
        "not_interested",
        "not_now",
        "questions",
        "scheduling",
        "negotiation",
        "withdrawal",
        "unclear"
    ]
    confidence: float = Field(ge=0, le=1, description="Confidence in classification")
    key_points: list[str] = Field(
        description="Key points extracted from the email"
    )
    suggested_response_type: str = Field(
        description="Suggested type of response"
    )
    requires_human_review: bool = Field(
        default=True,
        description="Whether this needs human review before responding"
    )


# ==============================================================================
# Search Strategy (FR-6)
# ==============================================================================

class SearchStrategy(BaseModel):
    """Generated sourcing search strategy."""
    role_title: str
    
    # Boolean strings for various platforms
    boolean_strings: dict[str, str] = Field(
        description="Platform → boolean string mapping (LinkedIn, GitHub, etc.)"
    )
    
    # Title variations
    title_variations: list[str] = Field(
        description="Alternative job titles to search for"
    )
    
    # Target companies
    target_companies: list[str] = Field(
        description="Companies likely to have relevant candidates"
    )
    
    # Skills to prioritize
    priority_skills: list[str]
    secondary_skills: list[str]
    
    # Geographic targeting
    locations: list[str]
    remote_friendly: bool
