"""
Interview Support API Routes
Handles candidate packets, interview kits, and debrief packets.

Phase 2 functionality.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import structlog

from ...services.candidate_packets import get_packet_service
from ...services.interview_kits import get_kit_service
from ...services.debrief import get_debrief_service

logger = structlog.get_logger()
router = APIRouter()


# ==============================================================================
# Candidate Packets
# ==============================================================================

class BuildPacketRequest(BaseModel):
    """Request body for building a candidate packet."""
    candidate: dict  # name, resume_text, current_title, etc.
    requisition: dict  # title, level, requirements, nice_to_haves


class SummarizeResumeRequest(BaseModel):
    """Request body for summarizing a resume."""
    resume_text: str


@router.post("/packets/build")
async def build_candidate_packet(request: BuildPacketRequest):
    """
    Build a structured candidate packet.
    
    Creates an evidence-based summary WITHOUT fit scores or rankings.
    """
    service = get_packet_service()
    
    try:
        packet = await service.build_packet(
            candidate=request.candidate,
            requisition=request.requisition,
        )
        return {
            "status": "success",
            "message": "Candidate packet generated (no fit score - human decision required)",
            "packet": packet.model_dump(),
        }
    except Exception as e:
        logger.error("packet_build_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/packets/summarize-resume")
async def summarize_resume(request: SummarizeResumeRequest):
    """
    Create a one-page resume summary.
    """
    service = get_packet_service()
    
    try:
        summary = await service.summarize_resume(
            resume_text=request.resume_text,
        )
        return {
            "status": "success",
            "summary": summary,
        }
    except Exception as e:
        logger.error("resume_summary_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# Interview Kits
# ==============================================================================

class GenerateKitRequest(BaseModel):
    """Request body for generating an interview kit."""
    interview_info: dict  # interview_id, type, interviewer, competencies
    candidate_info: dict  # name, background, areas_to_explore
    role_info: dict       # title, level, requirements


class GenerateLoopKitsRequest(BaseModel):
    """Request body for generating kits for an entire interview loop."""
    interview_loop: list[dict]  # List of interview_info dicts
    candidate_info: dict
    role_info: dict


class GenerateQuestionsRequest(BaseModel):
    """Request body for generating questions for a competency."""
    competency: str
    role_context: str
    level: str = "Senior"
    count: int = 5


@router.post("/kits/generate")
async def generate_interview_kit(request: GenerateKitRequest):
    """
    Generate an interview kit for a specific interviewer.
    
    Includes questions, rubric, and compliance reminders.
    """
    service = get_kit_service()
    
    try:
        kit = await service.generate_kit(
            interview_info=request.interview_info,
            candidate_info=request.candidate_info,
            role_info=request.role_info,
        )
        return {
            "status": "success",
            "kit": kit.model_dump(),
        }
    except Exception as e:
        logger.error("kit_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/kits/generate-loop")
async def generate_loop_kits(request: GenerateLoopKitsRequest):
    """
    Generate interview kits for all interviews in a loop.
    """
    service = get_kit_service()
    
    try:
        kits = await service.generate_all_kits(
            interview_loop=request.interview_loop,
            candidate_info=request.candidate_info,
            role_info=request.role_info,
        )
        return {
            "status": "success",
            "kits": [kit.model_dump() for kit in kits],
            "count": len(kits),
        }
    except Exception as e:
        logger.error("loop_kit_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/kits/questions")
async def generate_competency_questions(request: GenerateQuestionsRequest):
    """
    Generate interview questions for a specific competency.
    
    Useful for building question banks.
    """
    service = get_kit_service()
    
    try:
        questions = await service.generate_questions_for_competency(
            competency=request.competency,
            role_context=request.role_context,
            level=request.level,
            count=request.count,
        )
        return {
            "status": "success",
            "competency": request.competency,
            "questions": questions,
        }
    except Exception as e:
        logger.error("question_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# Debrief Packets
# ==============================================================================

class GenerateDebriefRequest(BaseModel):
    """Request body for generating a debrief packet."""
    candidate_info: dict      # id, name
    role_info: dict           # id, title, competencies
    interview_feedback: list[dict]  # List of feedback from each interviewer


class SummarizeInterviewRequest(BaseModel):
    """Request body for summarizing raw interview notes."""
    interview_notes: str
    interviewer_name: str
    interview_type: str
    competencies: list[str]


@router.post("/debrief/generate")
async def generate_debrief_packet(request: GenerateDebriefRequest):
    """
    Generate a debrief packet from all interview feedback.
    
    Aggregates signals and identifies patterns WITHOUT making
    hiring recommendations (those are human decisions).
    """
    service = get_debrief_service()
    
    try:
        packet = await service.generate_packet(
            candidate_info=request.candidate_info,
            role_info=request.role_info,
            interview_feedback=request.interview_feedback,
        )
        return {
            "status": "success",
            "message": "Debrief packet generated (hiring decision is human-owned)",
            "packet": packet.model_dump(),
        }
    except Exception as e:
        logger.error("debrief_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/debrief/summarize-interview")
async def summarize_interview(request: SummarizeInterviewRequest):
    """
    Summarize raw interview notes into structured feedback.
    
    Useful for processing interviewer notes before debrief.
    """
    service = get_debrief_service()
    
    try:
        summary = await service.summarize_single_interview(
            interview_notes=request.interview_notes,
            interviewer_name=request.interviewer_name,
            interview_type=request.interview_type,
            competencies=request.competencies,
        )
        return {
            "status": "success",
            "summary": summary.model_dump(),
        }
    except Exception as e:
        logger.error("interview_summary_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
