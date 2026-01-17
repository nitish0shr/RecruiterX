"""
Phase 3 API Routes
Offer workflow and analytics endpoints.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import structlog

from ...services.offer import get_offer_service
from ...services.analytics import get_analytics_service

logger = structlog.get_logger()
router = APIRouter()


# ==============================================================================
# Offer Workflow
# ==============================================================================

class OfferChecklistRequest(BaseModel):
    """Request body for generating offer checklist."""
    candidate_info: dict  # name, current_company, location
    role_info: dict       # title, level, department, target_start
    compensation: dict     # base_salary, bonus, equity, sign_on


class OfferEmailRequest(BaseModel):
    """Request body for drafting offer email."""
    candidate_info: dict   # name, email
    offer_details: dict    # title, base_salary, start_date, benefits_summary


class NegotiationGuideRequest(BaseModel):
    """Request body for negotiation preparation."""
    offer_details: dict
    candidate_context: str
    market_data: Optional[dict] = None


class RejectionEmailRequest(BaseModel):
    """Request body for drafting rejection email."""
    candidate_info: dict
    stage: str = "offer"
    personalization_notes: Optional[str] = None


@router.post("/offer/checklist")
async def generate_offer_checklist(request: OfferChecklistRequest):
    """
    Generate a comprehensive offer checklist.
    
    Tracks approvals, compensation components, and required actions.
    """
    service = get_offer_service()
    
    try:
        checklist = await service.generate_offer_checklist(
            candidate_info=request.candidate_info,
            role_info=request.role_info,
            compensation=request.compensation,
        )
        return {
            "status": "success",
            "checklist": checklist,
        }
    except Exception as e:
        logger.error("checklist_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/offer/email/draft")
async def draft_offer_email(request: OfferEmailRequest):
    """
    Draft an offer email.
    
    Creates a draft that requires approval before sending.
    """
    service = get_offer_service()
    
    try:
        draft = await service.draft_offer_email(
            candidate_info=request.candidate_info,
            offer_details=request.offer_details,
        )
        return {
            "status": "success",
            "message": "Offer email drafted. Approval required before sending.",
            "draft": draft,
        }
    except Exception as e:
        logger.error("offer_email_draft_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/offer/negotiation-guide")
async def generate_negotiation_guide(request: NegotiationGuideRequest):
    """
    Generate a negotiation preparation guide.
    """
    service = get_offer_service()
    
    try:
        guide = await service.generate_negotiation_guide(
            offer_details=request.offer_details,
            candidate_context=request.candidate_context,
            market_data=request.market_data,
        )
        return {
            "status": "success",
            "guide": guide,
        }
    except Exception as e:
        logger.error("negotiation_guide_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/rejection/email/draft")
async def draft_rejection_email(request: RejectionEmailRequest):
    """
    Draft a graceful rejection email.
    
    Maintains positive candidate experience.
    """
    service = get_offer_service()
    
    try:
        draft = await service.draft_rejection_email(
            candidate_info=request.candidate_info,
            stage=request.stage,
            personalization_notes=request.personalization_notes,
        )
        return {
            "status": "success",
            "message": "Rejection email drafted. Approval required.",
            "draft": draft,
        }
    except Exception as e:
        logger.error("rejection_email_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# ==============================================================================
# Analytics
# ==============================================================================

class PipelineMetricsRequest(BaseModel):
    """Request body for pipeline metrics."""
    candidates: list[dict]
    date_range_days: int = 30


class BottleneckAnalysisRequest(BaseModel):
    """Request body for bottleneck analysis."""
    metrics: dict


class WeeklyReportRequest(BaseModel):
    """Request body for weekly report."""
    requisitions: list[dict]
    candidates: list[dict]
    activities: list[dict] = []


class CandidateExperienceRequest(BaseModel):
    """Request body for experience tracking."""
    candidate: dict


@router.post("/analytics/pipeline-metrics")
async def calculate_pipeline_metrics(request: PipelineMetricsRequest):
    """
    Calculate pipeline metrics.
    
    Returns conversion rates, time-in-stage, and funnel data.
    """
    service = get_analytics_service()
    
    try:
        metrics = await service.calculate_pipeline_metrics(
            candidates=request.candidates,
            date_range_days=request.date_range_days,
        )
        return {
            "status": "success",
            "metrics": metrics,
        }
    except Exception as e:
        logger.error("metrics_calculation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analytics/bottlenecks")
async def identify_bottlenecks(request: BottleneckAnalysisRequest):
    """
    Identify pipeline bottlenecks from metrics.
    
    Provides AI-powered insights and recommendations.
    """
    service = get_analytics_service()
    
    try:
        analysis = await service.identify_bottlenecks(
            metrics=request.metrics,
        )
        return {
            "status": "success",
            "analysis": analysis,
        }
    except Exception as e:
        logger.error("bottleneck_analysis_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analytics/weekly-report")
async def generate_weekly_report(request: WeeklyReportRequest):
    """
    Generate a weekly recruiting report.
    """
    service = get_analytics_service()
    
    try:
        report = await service.generate_weekly_report(
            requisitions=request.requisitions,
            candidates=request.candidates,
            activities=request.activities,
        )
        return {
            "status": "success",
            "report": report,
        }
    except Exception as e:
        logger.error("report_generation_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analytics/candidate-experience")
async def track_candidate_experience(request: CandidateExperienceRequest):
    """
    Track candidate experience SLAs.
    """
    service = get_analytics_service()
    
    try:
        tracking = await service.track_candidate_experience(
            candidate=request.candidate,
        )
        return {
            "status": "success",
            "tracking": tracking,
        }
    except Exception as e:
        logger.error("experience_tracking_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
