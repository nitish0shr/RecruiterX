"""
ATS Adapter
Adapter for Applicant Tracking System integration.

This is a mock implementation for development.
Production implementations would integrate with Greenhouse, Lever, etc.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID, uuid4
import structlog

from .base import MockAdapter

logger = structlog.get_logger()


class ATSAdapter(MockAdapter):
    """
    Mock ATS adapter for development and testing.
    
    Simulates an ATS with in-memory data storage.
    Replace with real implementation for production.
    """
    
    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        self._candidates: dict[str, dict] = {}
        self._requisitions: dict[str, dict] = {}
        self._interviews: dict[str, dict] = {}
    
    # =========================================================================
    # Candidate Operations
    # =========================================================================
    
    async def get_candidate(self, candidate_id: str) -> Optional[dict]:
        """Retrieve a candidate by ID."""
        return self._candidates.get(candidate_id)
    
    async def search_candidates(
        self,
        requisition_id: Optional[str] = None,
        stage: Optional[str] = None,
        skills: Optional[list[str]] = None,
        limit: int = 20,
    ) -> list[dict]:
        """Search candidates with filters."""
        results = list(self._candidates.values())
        
        if requisition_id:
            results = [c for c in results if c.get("requisition_id") == requisition_id]
        
        if stage:
            results = [c for c in results if c.get("stage") == stage]
        
        if skills:
            skills_lower = [s.lower() for s in skills]
            results = [
                c for c in results
                if any(s.lower() in str(c.get("skills", [])).lower() for s in skills_lower)
            ]
        
        return results[:limit]
    
    async def create_candidate(self, data: dict) -> dict:
        """Create a new candidate record."""
        candidate_id = str(uuid4())
        candidate = {
            "id": candidate_id,
            "created_at": datetime.utcnow().isoformat(),
            "stage": "applied",
            **data,
        }
        self._candidates[candidate_id] = candidate
        logger.info("ats_candidate_created", candidate_id=candidate_id)
        return candidate
    
    async def update_candidate(self, candidate_id: str, data: dict) -> Optional[dict]:
        """Update a candidate record."""
        if candidate_id not in self._candidates:
            return None
        
        self._candidates[candidate_id].update(data)
        self._candidates[candidate_id]["updated_at"] = datetime.utcnow().isoformat()
        logger.info("ats_candidate_updated", candidate_id=candidate_id)
        return self._candidates[candidate_id]
    
    async def update_candidate_stage(
        self,
        candidate_id: str,
        new_stage: str,
        actor_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Move a candidate to a new pipeline stage."""
        if candidate_id not in self._candidates:
            return None
        
        old_stage = self._candidates[candidate_id].get("stage")
        self._candidates[candidate_id]["stage"] = new_stage
        self._candidates[candidate_id]["updated_at"] = datetime.utcnow().isoformat()
        
        # Add to stage history
        history = self._candidates[candidate_id].get("stage_history", [])
        history.append({
            "from": old_stage,
            "to": new_stage,
            "at": datetime.utcnow().isoformat(),
            "by": actor_id,
        })
        self._candidates[candidate_id]["stage_history"] = history
        
        logger.info(
            "ats_candidate_stage_changed",
            candidate_id=candidate_id,
            old_stage=old_stage,
            new_stage=new_stage,
        )
        return self._candidates[candidate_id]
    
    # =========================================================================
    # Requisition Operations
    # =========================================================================
    
    async def get_requisition(self, requisition_id: str) -> Optional[dict]:
        """Retrieve a requisition by ID."""
        return self._requisitions.get(requisition_id)
    
    async def create_requisition(self, data: dict) -> dict:
        """Create a new requisition."""
        req_id = str(uuid4())
        requisition = {
            "id": req_id,
            "created_at": datetime.utcnow().isoformat(),
            "status": "draft",
            **data,
        }
        self._requisitions[req_id] = requisition
        logger.info("ats_requisition_created", requisition_id=req_id)
        return requisition
    
    async def update_requisition(self, requisition_id: str, data: dict) -> Optional[dict]:
        """Update a requisition."""
        if requisition_id not in self._requisitions:
            return None
        
        self._requisitions[requisition_id].update(data)
        self._requisitions[requisition_id]["updated_at"] = datetime.utcnow().isoformat()
        return self._requisitions[requisition_id]
    
    async def get_pipeline_stats(self, requisition_id: str) -> dict:
        """Get pipeline statistics for a requisition."""
        candidates = await self.search_candidates(requisition_id=requisition_id, limit=1000)
        
        stats = {
            "total": len(candidates),
            "by_stage": {},
        }
        
        for candidate in candidates:
            stage = candidate.get("stage", "unknown")
            stats["by_stage"][stage] = stats["by_stage"].get(stage, 0) + 1
        
        return stats
    
    # =========================================================================
    # Interview Operations
    # =========================================================================
    
    async def get_interview_feedback(
        self,
        candidate_id: str,
        interview_type: Optional[str] = None,
    ) -> list[dict]:
        """Get interview feedback for a candidate."""
        feedback = []
        for interview in self._interviews.values():
            if interview.get("candidate_id") == candidate_id:
                if interview_type is None or interview.get("type") == interview_type:
                    feedback.append(interview)
        return feedback
    
    async def create_interview_record(self, data: dict) -> dict:
        """Create an interview record."""
        interview_id = str(uuid4())
        interview = {
            "id": interview_id,
            "created_at": datetime.utcnow().isoformat(),
            **data,
        }
        self._interviews[interview_id] = interview
        return interview
    
    async def submit_interview_feedback(
        self,
        interview_id: str,
        feedback: dict,
    ) -> Optional[dict]:
        """Submit feedback for an interview."""
        if interview_id not in self._interviews:
            return None
        
        self._interviews[interview_id]["feedback"] = feedback
        self._interviews[interview_id]["feedback_submitted_at"] = datetime.utcnow().isoformat()
        return self._interviews[interview_id]


# Global adapter instance
_ats_adapter: Optional[ATSAdapter] = None


def get_ats_adapter() -> ATSAdapter:
    """Get the global ATS adapter instance."""
    global _ats_adapter
    if _ats_adapter is None:
        _ats_adapter = ATSAdapter()
    return _ats_adapter
