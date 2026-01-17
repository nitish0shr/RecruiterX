"""
Requisitions API Routes
Handles requisition CRUD and JD/interview plan generation.
"""

from typing import Optional
from uuid import UUID
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import structlog

from ...services.intake import get_intake_service

logger = structlog.get_logger()
router = APIRouter()


class IntakeRequest(BaseModel):
    """Request body for creating a requisition."""
    title: str
    level: str = "Senior"
    department: str = "Engineering"
    location: str = "Remote"
    must_haves: list[str] = []
    nice_to_haves: list[str] = []
    team_context: str = ""
    headcount: int = 1


class GenerateJDRequest(BaseModel):
    """Request body for generating a JD."""
    intake_data: dict
    variant: str = "external"


@router.post("/")
async def create_requisition(request: IntakeRequest):
    """
    Create a new requisition with auto-generated JD and interview plan.
    
    This generates drafts that require human review before finalizing.
    """
    service = get_intake_service()
    
    try:
        requisition = await service.create_requisition_draft(
            intake_data=request.model_dump()
        )
        return {
            "status": "success",
            "message": "Requisition draft created with JD and interview plan",
            "requisition": requisition,
        }
    except Exception as e:
        logger.error("requisition_creation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/generate-jd")
async def generate_jd(request: GenerateJDRequest):
    """
    Generate a job description from intake data.
    
    Returns a structured JD that can be edited before publishing.
    """
    service = get_intake_service()
    
    try:
        jd = await service.generate_job_description(
            intake_data=request.intake_data,
            variant=request.variant,
        )
        return {
            "status": "success",
            "jd": jd.model_dump(),
        }
    except Exception as e:
        logger.error("jd_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{requisition_id}/scorecards")
async def generate_scorecards(requisition_id: str, requisition: dict):
    """
    Generate interview scorecards for a requisition.
    """
    service = get_intake_service()
    
    try:
        scorecards = await service.generate_scorecards(requisition)
        return {
            "status": "success",
            "scorecards": scorecards,
        }
    except Exception as e:
        logger.error("scorecard_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
