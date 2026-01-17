"""
Calendar Adapter
Handles calendar availability lookup and meeting scheduling.
"""

from datetime import datetime, timedelta
from typing import Optional
import structlog

from .base import MockAdapter
from ..core.config import get_settings

logger = structlog.get_logger()


class TimeSlot:
    """A proposed meeting time slot."""
    
    def __init__(
        self,
        start_time: datetime,
        end_time: datetime,
        attendees: list[str],
    ):
        self.start_time = start_time
        self.end_time = end_time
        self.attendees = attendees
    
    def to_dict(self) -> dict:
        return {
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "attendees": self.attendees,
            "duration_minutes": int((self.end_time - self.start_time).total_seconds() / 60),
        }


class CalendarAdapter(MockAdapter):
    """
    Mock calendar adapter for development and testing.
    
    Simulates calendar availability and meeting scheduling.
    Replace with Google Calendar or Outlook integration for production.
    """
    
    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        self._meetings: list[dict] = []
        self._availability: dict[str, list[dict]] = {}  # email -> busy blocks
    
    async def get_availability(
        self,
        emails: list[str],
        start_date: datetime,
        end_date: datetime,
        duration_minutes: int = 45,
    ) -> list[TimeSlot]:
        """
        Find available time slots for given attendees.
        
        Returns slots where all attendees are available.
        """
        settings = get_settings()
        slots = []
        
        current = start_date.replace(
            hour=settings.scheduling.working_hours_start,
            minute=0,
            second=0,
            microsecond=0,
        )
        
        while current < end_date:
            # Skip weekends
            if current.weekday() >= 5:
                current += timedelta(days=1)
                continue
            
            # Check working hours
            if (
                current.hour >= settings.scheduling.working_hours_start
                and current.hour < settings.scheduling.working_hours_end
            ):
                slot_end = current + timedelta(minutes=duration_minutes)
                
                # Check if slot is within working hours
                if slot_end.hour <= settings.scheduling.working_hours_end:
                    # In mock mode, assume 70% of slots are available
                    # Production would check actual calendar APIs
                    if hash(str(current) + str(emails)) % 10 < 7:
                        slots.append(TimeSlot(
                            start_time=current,
                            end_time=slot_end,
                            attendees=emails,
                        ))
            
            # Move to next slot
            current += timedelta(minutes=settings.scheduling.buffer_between_interviews_minutes + duration_minutes)
            
            # If we've passed end of work day, move to next day
            if current.hour >= settings.scheduling.working_hours_end:
                current = (current + timedelta(days=1)).replace(
                    hour=settings.scheduling.working_hours_start,
                    minute=0,
                )
            
            # Limit results
            if len(slots) >= 20:
                break
        
        logger.info(
            "calendar_availability_checked",
            emails=emails,
            slots_found=len(slots),
        )
        
        return slots
    
    async def schedule_meeting(
        self,
        title: str,
        start_time: datetime,
        end_time: datetime,
        attendees: list[str],
        description: Optional[str] = None,
        video_link: Optional[str] = None,
    ) -> dict:
        """
        Schedule a meeting (in mock mode, just stores it).
        
        Returns the meeting details with a generated ID.
        """
        from uuid import uuid4
        
        meeting = {
            "id": str(uuid4()),
            "title": title,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "attendees": attendees,
            "description": description,
            "video_link": video_link or f"https://meet.example.com/{uuid4().hex[:8]}",
            "created_at": datetime.utcnow().isoformat(),
        }
        
        self._meetings.append(meeting)
        
        logger.info(
            "meeting_scheduled",
            meeting_id=meeting["id"],
            title=title,
            attendees=attendees,
        )
        
        return meeting
    
    async def cancel_meeting(self, meeting_id: str, reason: str) -> bool:
        """Cancel a scheduled meeting."""
        for meeting in self._meetings:
            if meeting["id"] == meeting_id:
                meeting["status"] = "cancelled"
                meeting["cancellation_reason"] = reason
                meeting["cancelled_at"] = datetime.utcnow().isoformat()
                
                logger.info(
                    "meeting_cancelled",
                    meeting_id=meeting_id,
                    reason=reason,
                )
                return True
        
        return False
    
    async def get_upcoming_meetings(
        self,
        email: str,
        limit: int = 10,
    ) -> list[dict]:
        """Get upcoming meetings for an attendee."""
        now = datetime.utcnow()
        results = []
        
        for meeting in self._meetings:
            if email in meeting["attendees"]:
                meeting_time = datetime.fromisoformat(meeting["start_time"])
                if meeting_time > now and meeting.get("status") != "cancelled":
                    results.append(meeting)
        
        results.sort(key=lambda m: m["start_time"])
        return results[:limit]


# Global adapter instance
_calendar_adapter: Optional[CalendarAdapter] = None


def get_calendar_adapter() -> CalendarAdapter:
    """Get the global calendar adapter instance."""
    global _calendar_adapter
    if _calendar_adapter is None:
        _calendar_adapter = CalendarAdapter()
    return _calendar_adapter
