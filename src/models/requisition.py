"""
Requisition Model
Represents a job opening/requisition in the system.
"""

from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import Column, String, Text, DateTime, JSON, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
import enum

from .database import Base


class RequisitionStatus(str, enum.Enum):
    DRAFT = "draft"
    OPEN = "open"
    ON_HOLD = "on_hold"
    CLOSED = "closed"
    FILLED = "filled"
    CANCELLED = "cancelled"


class Requisition(Base):
    """
    A job requisition/opening.
    
    Contains the job details, requirements, interview plan,
    and links to candidates in the pipeline.
    """
    __tablename__ = "requisitions"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Basic info
    title = Column(String(255), nullable=False)
    level = Column(String(50))  # Senior, Staff, Principal, etc.
    department = Column(String(100))
    team = Column(String(100))
    
    # Location
    location = Column(String(255))
    remote_policy = Column(String(50))  # Remote, Hybrid, On-site
    
    # Status
    status = Column(
        SQLEnum(RequisitionStatus),
        default=RequisitionStatus.DRAFT,
        nullable=False
    )
    
    # Detailed info (stored as JSON for flexibility)
    intake_data = Column(JSON, default=dict)  # Original intake form
    requirements = Column(JSON, default=list)  # Must-haves
    nice_to_haves = Column(JSON, default=list)
    
    # Generated content
    jd_draft = Column(Text)  # Generated job description
    jd_approved = Column(Text)  # Approved final JD
    
    # Interview plan
    interview_plan = Column(JSON, default=dict)
    # Structure: {
    #   "stages": ["phone_screen", "technical", "hiring_manager", "team_fit"],
    #   "competencies": [...],
    #   "panel": {...}
    # }
    
    # Scorecards (per stage)
    scorecards = Column(JSON, default=dict)
    
    # Ownership
    hiring_manager_id = Column(UUID(as_uuid=True))
    recruiter_id = Column(UUID(as_uuid=True))
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    opened_at = Column(DateTime)  # When moved to OPEN
    closed_at = Column(DateTime)  # When moved to CLOSED/FILLED
    
    # Relationships
    candidates = relationship("Candidate", back_populates="requisition")
    
    def __repr__(self):
        return f"<Requisition {self.id}: {self.title}>"
