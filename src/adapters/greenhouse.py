"""
Greenhouse ATS Adapter
Real integration with Greenhouse Harvest API.

Supports both:
- Basic Auth with API key (legacy)
- OAuth 2.0 Client Credentials (Harvest V3)

Greenhouse API docs: https://developers.greenhouse.io/harvest.html
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID
import httpx
import structlog

from .base import BaseAdapter
from ..core.config import get_settings

logger = structlog.get_logger()


class GreenhouseAdapter(BaseAdapter):
    """
    Adapter for Greenhouse ATS integration.

    Authentication modes:
    1. OAuth (preferred): Set GREENHOUSE_CLIENT_ID and GREENHOUSE_CLIENT_SECRET
    2. Basic Auth (legacy): Set GREENHOUSE_API_KEY

    OAuth is automatically used if client credentials are present.
    """

    # OAuth token endpoint
    OAUTH_TOKEN_URL = "https://api.greenhouse.io/oauth/token"

    def __init__(self):
        self.settings = get_settings()
        self.base_url = "https://harvest.greenhouse.io/v1"
        self._client: Optional[httpx.AsyncClient] = None
        self._connected = False

        # OAuth state
        self._access_token: Optional[str] = None
        self._token_expires_at: Optional[datetime] = None

        # Determine auth mode
        self._use_oauth = bool(
            self.settings.greenhouse_client_id and
            self.settings.greenhouse_client_secret
        )

        if self._use_oauth:
            logger.info("greenhouse_using_oauth_auth")
        elif self.settings.greenhouse_api_key:
            logger.info("greenhouse_using_basic_auth")
        else:
            logger.warning("greenhouse_no_credentials_configured")

    async def _get_oauth_token(self) -> str:
        """Get or refresh OAuth access token using client credentials flow."""
        now = datetime.utcnow()

        # Return cached token if still valid (with 5 min buffer)
        if (
            self._access_token
            and self._token_expires_at
            and now < self._token_expires_at - timedelta(minutes=5)
        ):
            return self._access_token

        # Request new token
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.OAUTH_TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.settings.greenhouse_client_id,
                    "client_secret": self.settings.greenhouse_client_secret,
                },
            )

            if response.status_code != 200:
                logger.error(
                    "greenhouse_oauth_token_error",
                    status=response.status_code,
                    body=response.text,
                )
                raise Exception(f"Failed to get Greenhouse OAuth token: {response.text}")

            data = response.json()
            self._access_token = data["access_token"]
            expires_in = data.get("expires_in", 3600)
            self._token_expires_at = now + timedelta(seconds=expires_in)

            logger.info("greenhouse_oauth_token_acquired", expires_in=expires_in)
            return self._access_token

    async def _get_client(self) -> httpx.AsyncClient:
        """Get authenticated HTTP client."""
        if self._client is None:
            if self._use_oauth:
                # OAuth: Get token first
                token = await self._get_oauth_token()
                self._client = httpx.AsyncClient(
                    base_url=self.base_url,
                    timeout=30.0,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                        "On-Behalf-Of": self.settings.greenhouse_user_id or "",
                    }
                )
            else:
                # Basic Auth with API key
                self._client = httpx.AsyncClient(
                    base_url=self.base_url,
                    auth=(self.settings.greenhouse_api_key, ""),
                    timeout=30.0,
                    headers={
                        "Content-Type": "application/json",
                        "On-Behalf-Of": self.settings.greenhouse_user_id or "",
                    }
                )
        elif self._use_oauth:
            # Refresh token if needed for OAuth
            token = await self._get_oauth_token()
            self._client.headers["Authorization"] = f"Bearer {token}"

        return self._client

    async def connect(self) -> bool:
        """Test connection to Greenhouse."""
        try:
            client = await self._get_client()
            response = await client.get("/users")
            self._connected = response.status_code == 200
            if self._connected:
                logger.info("greenhouse_connected", auth_mode="oauth" if self._use_oauth else "basic")
            else:
                logger.error("greenhouse_connection_failed", status=response.status_code, body=response.text[:200])
            return self._connected
        except Exception as e:
            logger.error("greenhouse_connection_failed", error=str(e))
            return False
    
    async def disconnect(self) -> None:
        """Close HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
    
    async def health_check(self) -> dict:
        """Check Greenhouse API health."""
        try:
            response = await (await self._get_client()).get("/users?per_page=1")
            return {
                "status": "healthy" if response.status_code == 200 else "unhealthy",
                "api": "greenhouse",
                "response_time_ms": response.elapsed.total_seconds() * 1000,
            }
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
    
    # =========================================================================
    # Candidates
    # =========================================================================
    
    async def get_candidate(self, candidate_id: str) -> Optional[dict]:
        """Get a candidate by ID."""
        try:
            response = await (await self._get_client()).get(f"/candidates/{candidate_id}")
            if response.status_code == 200:
                return self._normalize_candidate(response.json())
            return None
        except Exception as e:
            logger.error("get_candidate_failed", id=candidate_id, error=str(e))
            return None
    
    async def search_candidates(
        self,
        query: Optional[str] = None,
        job_id: Optional[str] = None,
        stage: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        """Search candidates with filters."""
        params = {"per_page": min(limit, 100)}
        
        if job_id:
            params["job_id"] = job_id
        
        try:
            response = await (await self._get_client()).get("/candidates", params=params)
            if response.status_code == 200:
                candidates = response.json()
                return [self._normalize_candidate(c) for c in candidates]
            return []
        except Exception as e:
            logger.error("search_candidates_failed", error=str(e))
            return []
    
    async def create_candidate(self, candidate_data: dict) -> Optional[dict]:
        """Create a new candidate."""
        payload = {
            "first_name": candidate_data.get("first_name", ""),
            "last_name": candidate_data.get("last_name", ""),
            "email_addresses": [
                {"value": candidate_data.get("email"), "type": "personal"}
            ] if candidate_data.get("email") else [],
            "phone_numbers": [
                {"value": candidate_data.get("phone"), "type": "mobile"}
            ] if candidate_data.get("phone") else [],
            "applications": [
                {"job_id": candidate_data.get("job_id")}
            ] if candidate_data.get("job_id") else [],
        }
        
        if candidate_data.get("resume_url"):
            payload["attachments"] = [{
                "filename": "resume.pdf",
                "type": "resume",
                "url": candidate_data["resume_url"],
            }]
        
        try:
            response = await (await self._get_client()).post("/candidates", json=payload)
            if response.status_code in (200, 201):
                return self._normalize_candidate(response.json())
            logger.error("create_candidate_failed", status=response.status_code, body=response.text)
            return None
        except Exception as e:
            logger.error("create_candidate_failed", error=str(e))
            return None
    
    async def update_candidate_stage(
        self,
        application_id: str,
        stage_id: str,
    ) -> bool:
        """Move candidate to a new stage."""
        payload = {"stage_id": int(stage_id)}
        
        try:
            response = await (await self._get_client()).put(
                f"/applications/{application_id}/move",
                json=payload
            )
            return response.status_code == 200
        except Exception as e:
            logger.error("update_stage_failed", error=str(e))
            return False
    
    async def add_note(
        self,
        candidate_id: str,
        note_text: str,
        visibility: str = "public",
    ) -> bool:
        """Add a note to a candidate."""
        payload = {
            "user_id": self.settings.greenhouse_user_id,
            "body": note_text,
            "visibility": visibility,
        }
        
        try:
            response = await (await self._get_client()).post(
                f"/candidates/{candidate_id}/activity_feed/notes",
                json=payload
            )
            return response.status_code in (200, 201)
        except Exception as e:
            logger.error("add_note_failed", error=str(e))
            return False
    
    # =========================================================================
    # Jobs / Requisitions
    # =========================================================================
    
    async def get_job(self, job_id: str) -> Optional[dict]:
        """Get a job by ID."""
        try:
            response = await (await self._get_client()).get(f"/jobs/{job_id}")
            if response.status_code == 200:
                return self._normalize_job(response.json())
            return None
        except Exception as e:
            logger.error("get_job_failed", error=str(e))
            return None
    
    async def get_jobs(
        self,
        status: str = "open",
        limit: int = 50,
    ) -> list[dict]:
        """Get list of jobs."""
        params = {"per_page": min(limit, 100), "status": status}
        
        try:
            response = await (await self._get_client()).get("/jobs", params=params)
            if response.status_code == 200:
                return [self._normalize_job(j) for j in response.json()]
            return []
        except Exception as e:
            logger.error("get_jobs_failed", error=str(e))
            return []
    
    async def get_job_stages(self, job_id: str) -> list[dict]:
        """Get stages for a job."""
        try:
            response = await (await self._get_client()).get(f"/jobs/{job_id}/stages")
            if response.status_code == 200:
                return response.json()
            return []
        except Exception as e:
            logger.error("get_stages_failed", error=str(e))
            return []
    
    # =========================================================================
    # Interview Feedback
    # =========================================================================
    
    async def get_scorecards(
        self,
        application_id: str,
    ) -> list[dict]:
        """Get submitted scorecards for an application."""
        try:
            response = await (await self._get_client()).get(
                f"/applications/{application_id}/scorecards"
            )
            if response.status_code == 200:
                return [self._normalize_scorecard(s) for s in response.json()]
            return []
        except Exception as e:
            logger.error("get_scorecards_failed", error=str(e))
            return []
    
    async def submit_scorecard(
        self,
        application_id: str,
        interview_id: str,
        overall_recommendation: str,
        attributes: list[dict],
    ) -> bool:
        """Submit a scorecard."""
        payload = {
            "interview": int(interview_id),
            "overall_recommendation": overall_recommendation,  # "yes", "no", "strong_yes", etc.
            "attributes": attributes,  # [{"name": "...", "rating": "...", "notes": "..."}]
        }
        
        try:
            response = await (await self._get_client()).post(
                f"/applications/{application_id}/scorecards",
                json=payload
            )
            return response.status_code in (200, 201)
        except Exception as e:
            logger.error("submit_scorecard_failed", error=str(e))
            return False
    
    # =========================================================================
    # Scheduled Interviews
    # =========================================================================
    
    async def get_scheduled_interviews(
        self,
        application_id: str,
    ) -> list[dict]:
        """Get scheduled interviews for an application."""
        try:
            response = await (await self._get_client()).get(
                f"/applications/{application_id}/scheduled_interviews"
            )
            if response.status_code == 200:
                return response.json()
            return []
        except Exception as e:
            logger.error("get_interviews_failed", error=str(e))
            return []
    
    async def create_scheduled_interview(
        self,
        application_id: str,
        interview_type_id: str,
        start_time: str,  # ISO8601 format
        end_time: str,    # ISO8601 format
        interviewers: list[dict],  # [{"email": "...", "user_id": optional}]
        external_event_id: Optional[str] = None,  # Outlook event ID
        video_conferencing_url: Optional[str] = None,  # Teams link
        location: Optional[str] = None,
    ) -> Optional[dict]:
        """
        Create a scheduled interview in Greenhouse.
        
        This is the critical write-back that links Outlook events to GH.
        
        Args:
            application_id: GH application ID
            interview_type_id: GH interview type/stage ID
            start_time: ISO8601 datetime
            end_time: ISO8601 datetime
            interviewers: List of interviewer dicts with email and optional user_id
            external_event_id: Outlook/Graph event ID for reconciliation
            video_conferencing_url: Teams meeting join URL
            location: Optional location string
        """
        payload = {
            "start": start_time,
            "end": end_time,
            "interview_type_id": int(interview_type_id),
            "interviewers": [
                {"user_id": i.get("user_id"), "email": i.get("email")}
                for i in interviewers
            ],
        }
        
        # External event ID for reconciliation with Outlook
        if external_event_id:
            payload["external_event_id"] = external_event_id
        
        # Video conferencing (Teams link)
        if video_conferencing_url:
            payload["video_conferencing_url"] = video_conferencing_url
        
        if location:
            payload["location"] = location
        
        try:
            response = await (await self._get_client()).post(
                f"/applications/{application_id}/scheduled_interviews",
                json=payload
            )
            
            if response.status_code in (200, 201):
                data = response.json()
                logger.info(
                    "greenhouse_interview_created",
                    application_id=application_id,
                    interview_id=data.get("id"),
                    external_event_id=external_event_id,
                )
                return {
                    "id": str(data.get("id")),
                    "application_id": application_id,
                    "start": data.get("start"),
                    "end": data.get("end"),
                    "external_event_id": external_event_id,
                    "video_conferencing_url": video_conferencing_url,
                }
            else:
                logger.error(
                    "greenhouse_interview_create_failed",
                    status=response.status_code,
                    body=response.text,
                )
                return None
                
        except Exception as e:
            logger.error("greenhouse_interview_create_exception", error=str(e))
            return None
    
    async def update_scheduled_interview(
        self,
        interview_id: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        interviewers: Optional[list[dict]] = None,
        external_event_id: Optional[str] = None,
        video_conferencing_url: Optional[str] = None,
    ) -> bool:
        """Update an existing scheduled interview."""
        payload = {}
        
        if start_time:
            payload["start"] = start_time
        if end_time:
            payload["end"] = end_time
        if interviewers:
            payload["interviewers"] = interviewers
        if external_event_id:
            payload["external_event_id"] = external_event_id
        if video_conferencing_url:
            payload["video_conferencing_url"] = video_conferencing_url
        
        try:
            response = await (await self._get_client()).patch(
                f"/scheduled_interviews/{interview_id}",
                json=payload
            )
            
            if response.status_code == 200:
                logger.info("greenhouse_interview_updated", interview_id=interview_id)
                return True
            else:
                logger.error(
                    "greenhouse_interview_update_failed",
                    status=response.status_code,
                )
                return False
                
        except Exception as e:
            logger.error("greenhouse_interview_update_exception", error=str(e))
            return False
    
    async def delete_scheduled_interview(
        self,
        interview_id: str,
    ) -> bool:
        """Delete/cancel a scheduled interview."""
        try:
            response = await (await self._get_client()).delete(
                f"/scheduled_interviews/{interview_id}"
            )
            
            if response.status_code in (200, 204):
                logger.info("greenhouse_interview_deleted", interview_id=interview_id)
                return True
            else:
                logger.error(
                    "greenhouse_interview_delete_failed",
                    status=response.status_code,
                )
                return False
                
        except Exception as e:
            logger.error("greenhouse_interview_delete_exception", error=str(e))
            return False

    # =========================================================================
    # Normalization helpers
    # =========================================================================
    
    def _normalize_candidate(self, gh_candidate: dict) -> dict:
        """Convert Greenhouse candidate format to our internal format."""
        emails = gh_candidate.get("email_addresses", [])
        phones = gh_candidate.get("phone_numbers", [])
        apps = gh_candidate.get("applications", [])
        
        return {
            "id": str(gh_candidate.get("id")),
            "name": f"{gh_candidate.get('first_name', '')} {gh_candidate.get('last_name', '')}".strip(),
            "email": emails[0]["value"] if emails else None,
            "phone": phones[0]["value"] if phones else None,
            "current_title": gh_candidate.get("title"),
            "current_company": gh_candidate.get("company"),
            "applications": [
                {
                    "id": str(app.get("id")),
                    "job_id": str(app.get("job_id")),
                    "stage": app.get("current_stage", {}).get("name"),
                    "status": app.get("status"),
                }
                for app in apps
            ],
            "created_at": gh_candidate.get("created_at"),
            "updated_at": gh_candidate.get("updated_at"),
            "source": "greenhouse",
        }
    
    def _normalize_job(self, gh_job: dict) -> dict:
        """Convert Greenhouse job format to our internal format."""
        return {
            "id": str(gh_job.get("id")),
            "title": gh_job.get("name"),
            "status": gh_job.get("status"),
            "departments": [d.get("name") for d in gh_job.get("departments", [])],
            "offices": [o.get("name") for o in gh_job.get("offices", [])],
            "hiring_team": [
                {"name": ht.get("name"), "email": ht.get("email")}
                for ht in gh_job.get("hiring_team", [])
            ],
            "created_at": gh_job.get("created_at"),
            "opened_at": gh_job.get("opened_at"),
        }
    
    def _normalize_scorecard(self, gh_scorecard: dict) -> dict:
        """Convert Greenhouse scorecard format."""
        return {
            "id": str(gh_scorecard.get("id")),
            "interviewer": gh_scorecard.get("interviewer", {}).get("name"),
            "overall_recommendation": gh_scorecard.get("overall_recommendation"),
            "submitted_at": gh_scorecard.get("submitted_at"),
            "attributes": gh_scorecard.get("attributes", []),
        }


# Global instance
_greenhouse_adapter: Optional[GreenhouseAdapter] = None


def get_greenhouse_adapter() -> GreenhouseAdapter:
    """Get the global Greenhouse adapter instance."""
    global _greenhouse_adapter
    if _greenhouse_adapter is None:
        _greenhouse_adapter = GreenhouseAdapter()
    return _greenhouse_adapter
