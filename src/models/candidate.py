"""
Candidate Model
Represents a candidate in the recruiting pipeline.
"""

from datetime import datetime
import enum
import uuid

from sqlalchemy import Column, String, Text, DateTime, JSON, ForeignKey, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .database import Base


class CandidateStage(str, enum.Enum):
    """Pipeline stages for candidates."""
    SOURCED = "sourced"
    APPLIED = "applied"
    SCREENING = "screening"
    PHONE_SCREEN = "phone_screen"
    TECHNICAL = "technical"
    ONSITE = "onsite"
    HIRING_MANAGER = "hiring_manager"
    TEAM_FIT = "team_fit"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class CandidateSource(str, enum.Enum):
    """How the candidate entered the pipeline."""
    INBOUND = "inbound"  # Applied directly
    SOURCED = "sourced"  # Recruiter sourced
    REFERRAL = "referral"
    AGENCY = "agency"
    INTERNAL = "internal"
    OTHER = "other"


class Candidate(Base):
    """
    A candidate in the recruiting pipeline.
    
    Note: We deliberately do NOT store fit scores or rankings.
    The 'packet' field contains structured summaries, not evaluations.
    """
    __tablename__ = "candidates"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Linked requisition
    requisition_id = Column(UUID(as_uuid=True), ForeignKey("requisitions.id"))
    
    # Basic info
    name = Column(String(255), nullable=False)
    email = Column(String(255))
    phone = Column(String(50))
    
    # Profile
    current_title = Column(String(255))
    current_company = Column(String(255))
    location = Column(String(255))
    linkedin_url = Column(String(500))
    
    # Source
    source = Column(SQLEnum(CandidateSource), default=CandidateSource.INBOUND)
    source_details = Column(String(255))  # Referrer name, agency, etc.
    
    # Pipeline
    stage = Column(SQLEnum(CandidateStage), default=CandidateStage.APPLIED)
    
    # Resume and materials
    resume_text = Column(Text)  # Extracted resume text
    resume_url = Column(String(500))  # Link to stored file
    
    # Generated packet (CandidatePacket schema as JSON)
    # NOTE: This is a summary, NOT a scoring/ranking
    packet = Column(JSON, default=dict)
    
    # Interview history
    interviews = Column(JSON, default=list)
    # Structure: [
    #   {"type": "phone_screen", "date": "...", "interviewer": "...", "notes_id": "..."},
    #   ...
    # ]
    
    # Communication log references
    communication_thread_id = Column(String(100))
    
    # Tags (for filtering)
    tags = Column(JSON, default=list)
    
    # Ownership
    recruiter_id = Column(UUID(as_uuid=True))
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Stage history
    stage_history = Column(JSON, default=list)
    # Structure: [
    #   {"stage": "applied", "at": "...", "by": "..."},
    #   {"stage": "phone_screen", "at": "...", "by": "..."},
    # ]
    
    # Relationships
    requisition = relationship("Requisition", back_populates="candidates")
    
    def __repr__(self):
        return f"<Candidate {self.id}: {self.name}>"
    
    def move_to_stage(self, new_stage: CandidateStage, actor_id: str = None):
        """
        Move candidate to a new stage and log the transition.
        
        Note: This is a helper method. The actual stage change
        should go through a workflow with approval if required.
        """
        old_stage = self.stage
        self.stage = new_stage
        
        if self.stage_history is None:
            self.stage_history = []
        
        self.stage_history.append({
            "from_stage": old_stage.value if old_stage else None,
            "to_stage": new_stage.value,
            "at": datetime.utcnow().isoformat(),
            "by": str(actor_id) if actor_id else None,
        })
        
        self.updated_at = datetime.utcnow()
