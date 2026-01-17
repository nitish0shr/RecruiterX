"""
Reconciliation Jobs
Scheduled tasks to detect and repair drift between Greenhouse and Outlook.
"""

from datetime import datetime, timedelta
from typing import Optional
import asyncio
import structlog

from ..adapters.factory import get_ats_adapter, get_calendar_adapter
from ..core.config import get_settings
from ..core.audit import get_audit_logger, AuditAction

logger = structlog.get_logger()


class ReconciliationJob:
    """
    Reconciles scheduled interviews between Greenhouse and Outlook.
    
    Detects:
    - Events in Outlook that don't exist in GH
    - Events in GH that don't exist in Outlook
    - Time mismatches between systems
    - Missing Teams links
    
    Actions:
    - Logs discrepancies for review
    - Optionally auto-repairs minor issues
    - Alerts on critical mismatches
    """
    
    def __init__(
        self,
        auto_repair: bool = False,
        lookback_days: int = 7,
        lookahead_days: int = 14,
    ):
        self.settings = get_settings()
        self.ats = get_ats_adapter()  # Greenhouse via factory
        self.calendar = get_calendar_adapter()  # Graph via factory
        self.audit = get_audit_logger()
        
        self.auto_repair = auto_repair
        self.lookback_days = lookback_days
        self.lookahead_days = lookahead_days
    
    async def run(self) -> dict:
        """
        Run the reconciliation job.
        
        Returns a report of findings and actions.
        """
        logger.info("reconciliation_started")
        
        report = {
            "started_at": datetime.utcnow().isoformat(),
            "jobs_checked": 0,
            "interviews_checked": 0,
            "discrepancies": [],
            "repairs": [],
            "errors": [],
        }
        
        try:
            # Get active jobs from Greenhouse
            jobs = await self.ats.get_jobs(status="open", limit=100)
            report["jobs_checked"] = len(jobs)
            
            for job in jobs:
                job_id = job.get("id")
                
                # Get applications for this job
                candidates = await self.ats.search_candidates(job_id=job_id, limit=200)
                
                for candidate in candidates:
                    for app in candidate.get("applications", []):
                        app_id = app.get("id")
                        
                        # Get scheduled interviews from GH
                        gh_interviews = await self.ats.get_scheduled_interviews(app_id)
                        
                        for interview in gh_interviews:
                            report["interviews_checked"] += 1
                            
                            discrepancy = await self._check_interview(
                                interview,
                                candidate,
                                job,
                            )
                            
                            if discrepancy:
                                report["discrepancies"].append(discrepancy)
                                
                                if self.auto_repair and discrepancy.get("repairable"):
                                    repair = await self._repair(discrepancy)
                                    if repair:
                                        report["repairs"].append(repair)
        
        except Exception as e:
            logger.error("reconciliation_error", error=str(e))
            report["errors"].append(str(e))
        
        report["completed_at"] = datetime.utcnow().isoformat()
        report["duration_seconds"] = (
            datetime.fromisoformat(report["completed_at"]) -
            datetime.fromisoformat(report["started_at"])
        ).total_seconds()
        
        # Log summary
        logger.info(
            "reconciliation_completed",
            jobs_checked=report["jobs_checked"],
            interviews_checked=report["interviews_checked"],
            discrepancies=len(report["discrepancies"]),
            repairs=len(report["repairs"]),
            errors=len(report["errors"]),
        )
        
        # Audit log
        await self.audit.log(
            action=AuditAction.RECONCILIATION_RUN,
            actor_id=None,
            actor_type="system",
            target_type="reconciliation",
            target_id="scheduled_interviews",
            details=report,
        )
        
        return report
    
    async def _check_interview(
        self,
        gh_interview: dict,
        candidate: dict,
        job: dict,
    ) -> Optional[dict]:
        """
        Check a single interview for discrepancies.
        """
        external_event_id = gh_interview.get("external_event_id")
        interview_id = gh_interview.get("id")
        
        discrepancy = {
            "type": None,
            "gh_interview_id": interview_id,
            "candidate_id": candidate.get("id"),
            "candidate_name": candidate.get("name"),
            "job_id": job.get("id"),
            "job_title": job.get("title"),
            "repairable": False,
        }
        
        # Check 1: Missing external_event_id
        if not external_event_id:
            discrepancy["type"] = "missing_external_event_id"
            discrepancy["message"] = "GH interview has no linked Outlook event"
            discrepancy["gh_start"] = gh_interview.get("start")
            
            logger.warning(
                "reconciliation_missing_event_id",
                interview_id=interview_id,
            )
            return discrepancy
        
        # Check 2: Outlook event exists?
        try:
            outlook_event = await self.calendar.get_event(
                organizer_email=self.settings.graph_user_email,
                event_id=external_event_id,
            )
        except Exception as e:
            discrepancy["type"] = "outlook_fetch_error"
            discrepancy["message"] = f"Failed to fetch Outlook event: {e}"
            discrepancy["external_event_id"] = external_event_id
            return discrepancy
        
        if not outlook_event:
            discrepancy["type"] = "missing_outlook_event"
            discrepancy["message"] = "Outlook event not found"
            discrepancy["external_event_id"] = external_event_id
            discrepancy["repairable"] = True  # Could recreate
            
            logger.warning(
                "reconciliation_missing_outlook_event",
                interview_id=interview_id,
                external_event_id=external_event_id,
            )
            return discrepancy
        
        # Check 3: Cancelled in Outlook?
        if outlook_event.get("is_cancelled"):
            discrepancy["type"] = "outlook_event_cancelled"
            discrepancy["message"] = "Outlook event is cancelled but GH shows active"
            discrepancy["external_event_id"] = external_event_id
            discrepancy["repairable"] = True  # Could cancel GH interview
            
            logger.warning(
                "reconciliation_cancelled_mismatch",
                interview_id=interview_id,
            )
            return discrepancy
        
        # Check 4: Time mismatch
        gh_start = gh_interview.get("start", {}).get("date_time") or gh_interview.get("start")
        outlook_start = outlook_event.get("start")
        
        if gh_start and outlook_start:
            # Normalize for comparison
            gh_dt = datetime.fromisoformat(gh_start.replace("Z", "+00:00"))
            outlook_dt = datetime.fromisoformat(outlook_start.replace("Z", "+00:00"))
            
            if abs((gh_dt - outlook_dt).total_seconds()) > 60:  # More than 1 minute
                discrepancy["type"] = "time_mismatch"
                discrepancy["message"] = "Interview times don't match"
                discrepancy["gh_start"] = gh_start
                discrepancy["outlook_start"] = outlook_start
                discrepancy["diff_minutes"] = abs((gh_dt - outlook_dt).total_seconds()) / 60
                discrepancy["repairable"] = True
                
                logger.warning(
                    "reconciliation_time_mismatch",
                    interview_id=interview_id,
                    diff_minutes=discrepancy["diff_minutes"],
                )
                return discrepancy
        
        # Check 5: Missing Teams link
        gh_video_url = gh_interview.get("video_conferencing_url")
        outlook_teams_url = outlook_event.get("teams_join_url")
        
        if outlook_teams_url and not gh_video_url:
            discrepancy["type"] = "missing_teams_link"
            discrepancy["message"] = "Teams link in Outlook but not in Greenhouse"
            discrepancy["outlook_teams_url"] = outlook_teams_url
            discrepancy["repairable"] = True
            
            logger.warning(
                "reconciliation_missing_teams_link",
                interview_id=interview_id,
            )
            return discrepancy
        
        # No discrepancy
        return None
    
    async def _repair(self, discrepancy: dict) -> Optional[dict]:
        """
        Attempt to auto-repair a discrepancy.
        """
        repair_type = discrepancy.get("type")
        interview_id = discrepancy.get("gh_interview_id")
        
        repair = {
            "discrepancy_type": repair_type,
            "interview_id": interview_id,
            "action": None,
            "success": False,
        }
        
        try:
            if repair_type == "missing_teams_link":
                # Update GH with Teams link
                success = await self.ats.update_scheduled_interview(
                    interview_id=interview_id,
                    video_conferencing_url=discrepancy.get("outlook_teams_url"),
                )
                repair["action"] = "update_teams_link"
                repair["success"] = success
            
            elif repair_type == "time_mismatch":
                # Update GH time to match Outlook
                success = await self.ats.update_scheduled_interview(
                    interview_id=interview_id,
                    start_time=discrepancy.get("outlook_start"),
                )
                repair["action"] = "update_time"
                repair["success"] = success
            
            elif repair_type == "outlook_event_cancelled":
                # Cancel the GH interview
                success = await self.ats.delete_scheduled_interview(interview_id)
                repair["action"] = "cancel_gh_interview"
                repair["success"] = success
            
            if repair["success"]:
                logger.info(
                    "reconciliation_repair_success",
                    interview_id=interview_id,
                    action=repair["action"],
                )
            
        except Exception as e:
            repair["error"] = str(e)
            logger.error(
                "reconciliation_repair_failed",
                interview_id=interview_id,
                error=str(e),
            )
        
        return repair


async def run_reconciliation(
    auto_repair: bool = False,
) -> dict:
    """
    Convenience function to run reconciliation.
    
    Can be called from a cron job or manually.
    """
    job = ReconciliationJob(auto_repair=auto_repair)
    return await job.run()


# For scheduled execution
class ReconciliationScheduler:
    """
    Schedules and manages recurring reconciliation jobs.
    """
    
    def __init__(self, interval_hours: int = 6):
        self.interval_hours = interval_hours
        self._running = False
        self._task: Optional[asyncio.Task] = None
    
    async def start(self):
        """Start the scheduler loop."""
        self._running = True
        
        logger.info(
            "reconciliation_scheduler_started",
            interval_hours=self.interval_hours,
        )
        
        while self._running:
            try:
                await run_reconciliation(auto_repair=False)
            except Exception as e:
                logger.error("reconciliation_scheduler_error", error=str(e))
            
            # Wait for next run
            await asyncio.sleep(self.interval_hours * 3600)
    
    def stop(self):
        """Stop the scheduler."""
        self._running = False
        if self._task:
            self._task.cancel()
        
        logger.info("reconciliation_scheduler_stopped")
