"""
Candidates API Routes
Handles candidate management and communications.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import structlog

from ...services.communications import get_communications_service
from ...services.sourcing import get_sourcing_service

logger = structlog.get_logger()
router = APIRouter()


class DraftEmailRequest(BaseModel):
    """Request body for drafting an email."""
    email_type: str  # outreach, follow_up, scheduling, etc.
    recipient: dict  # name, email, background
    context: dict    # role, stage, previous_interactions


class ClassifyIntentRequest(BaseModel):
    """Request body for classifying reply intent."""
    email_text: str
    context: Optional[dict] = None


class OutreachSequenceRequest(BaseModel):
    """Request body for generating outreach sequence."""
    role_info: dict
    candidate_persona: str
    tone: str = "warm"
    num_messages: int = 3


@router.post("/emails/draft")
async def draft_email(request: DraftEmailRequest):
    """
    Draft an email for a candidate.
    
    The draft requires approval before sending.
    """
    service = get_communications_service()
    
    try:
        draft = await service.draft_email(
            email_type=request.email_type,
            recipient=request.recipient,
            context=request.context,
        )
        return {
            "status": "success",
            "message": "Email draft created. Approval required before sending.",
            "draft": draft,
        }
    except Exception as e:
        logger.error("email_draft_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/emails/classify-intent")
async def classify_reply_intent(request: ClassifyIntentRequest):
    """
    Classify the intent of a candidate's email reply.
    
    Returns structured classification to help route the response.
    """
    service = get_communications_service()
    
    try:
        intent = await service.classify_reply_intent(
            email_text=request.email_text,
            context=request.context,
        )
        return {
            "status": "success",
            "intent": intent.model_dump(),
        }
    except Exception as e:
        logger.error("intent_classification_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/outreach/sequence")
async def generate_outreach_sequence(request: OutreachSequenceRequest):
    """
    Generate an outreach message sequence.
    
    Returns personalized messages for a sourcing campaign.
    """
    service = get_sourcing_service()
    
    try:
        sequence = await service.generate_outreach_sequence(
            role_info=request.role_info,
            candidate_persona=request.candidate_persona,
            tone=request.tone,
            num_messages=request.num_messages,
        )
        return {
            "status": "success",
            "sequence": sequence.model_dump(),
        }
    except Exception as e:
        logger.error("outreach_sequence_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


class SearchStrategyRequest(BaseModel):
    """Request body for generating search strategy."""
    title: str
    level: str = "Senior"
    skills: list[str] = []
    locations: list[str] = ["Remote"]
    remote_ok: bool = True
    company_context: str = ""


@router.post("/sourcing/strategy")
async def generate_search_strategy(request: SearchStrategyRequest):
    """
    Generate a sourcing search strategy.
    
    Returns boolean strings, title variations, and target companies.
    """
    service = get_sourcing_service()
    
    try:
        strategy = await service.generate_search_strategy(
            role_context=request.model_dump()
        )
        return {
            "status": "success",
            "strategy": strategy.model_dump(),
        }
    except Exception as e:
        logger.error("search_strategy_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
