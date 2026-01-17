"""
Google Calendar Adapter
Real integration with Google Calendar API.

Requires OAuth2 credentials or service account.
"""

from datetime import datetime, timedelta
from typing import Optional
import structlog

from .base import BaseAdapter
from ..core.config import get_settings

logger = structlog.get_logger()


class GoogleCalendarAdapter(BaseAdapter):
    """
    Adapter for Google Calendar integration.
    
    Supports both OAuth2 and service account authentication.
    Requires google-auth and google-api-python-client packages.
    """
    
    def __init__(self):
        self.settings = get_settings()
        self._service = None
        self._credentials = None
    
    def _get_credentials(self):
        """Get Google API credentials."""
        try:
            from google.oauth2 import service_account
            from google.auth.transport.requests import Request
            
            # Service account auth (preferred for backend)
            if self.settings.google_service_account_file:
                return service_account.Credentials.from_service_account_file(
                    self.settings.google_service_account_file,
                    scopes=['https://www.googleapis.com/auth/calendar']
                )
            
            # OAuth2 with refresh token
            from google.oauth2.credentials import Credentials
            
            if self.settings.google_refresh_token:
                return Credentials(
                    token=None,
                    refresh_token=self.settings.google_refresh_token,
                    client_id=self.settings.google_client_id,
                    client_secret=self.settings.google_client_secret,
                    token_uri="https://oauth2.googleapis.com/token",
                )
            
            raise ValueError("No Google credentials configured")
            
        except ImportError:
            logger.warning("google_api_not_installed", 
                          message="Install google-auth google-api-python-client")
            return None
    
    @property
    def service(self):
        """Lazy-initialize Google Calendar service."""
        if self._service is None:
            try:
                from googleapiclient.discovery import build
                
                creds = self._get_credentials()
                if creds:
                    self._service = build('calendar', 'v3', credentials=creds)
            except ImportError:
                logger.error("google_api_import_failed")
            except Exception as e:
                logger.error("google_calendar_init_failed", error=str(e))
        
        return self._service
    
    async def connect(self) -> bool:
        """Test connection to Google Calendar."""
        try:
            if self.service:
                self.service.calendarList().list(maxResults=1).execute()
                return True
            return False
        except Exception as e:
            logger.error("google_calendar_connect_failed", error=str(e))
            return False
    
    async def disconnect(self) -> None:
        """Close service connection."""
        self._service = None
    
    async def health_check(self) -> dict:
        """Check Google Calendar API health."""
        try:
            if not self.service:
                return {"status": "unhealthy", "error": "Service not initialized"}
            
            self.service.calendarList().list(maxResults=1).execute()
            return {"status": "healthy", "api": "google_calendar"}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
    
    # =========================================================================
    # Availability
    # =========================================================================
    
    async def get_availability(
        self,
        calendar_ids: list[str],
        start_time: datetime,
        end_time: datetime,
    ) -> dict:
        """
        Get free/busy information for calendars.
        
        Returns dict with calendar_id -> list of busy periods.
        """
        if not self.service:
            return {"error": "Service not initialized"}
        
        try:
            body = {
                "timeMin": start_time.isoformat() + "Z",
                "timeMax": end_time.isoformat() + "Z",
                "timeZone": "UTC",
                "items": [{"id": cal_id} for cal_id in calendar_ids],
            }
            
            result = self.service.freebusy().query(body=body).execute()
            
            availability = {}
            for cal_id, cal_data in result.get("calendars", {}).items():
                busy_periods = cal_data.get("busy", [])
                availability[cal_id] = {
                    "busy": [
                        {
                            "start": bp["start"],
                            "end": bp["end"],
                        }
                        for bp in busy_periods
                    ],
                    "errors": cal_data.get("errors", []),
                }
            
            return availability
            
        except Exception as e:
            logger.error("get_availability_failed", error=str(e))
            return {"error": str(e)}
    
    async def find_available_slots(
        self,
        calendar_ids: list[str],
        start_date: datetime,
        end_date: datetime,
        duration_minutes: int = 60,
        working_hours: tuple = (9, 17),
    ) -> list[dict]:
        """
        Find available time slots across multiple calendars.
        
        Returns list of available slots when all participants are free.
        """
        if not self.service:
            return []
        
        availability = await self.get_availability(
            calendar_ids=calendar_ids,
            start_time=start_date,
            end_time=end_date,
        )
        
        if "error" in availability:
            return []
        
        # Merge all busy periods
        all_busy = []
        for cal_id, cal_data in availability.items():
            all_busy.extend(cal_data.get("busy", []))
        
        # Sort busy periods
        all_busy.sort(key=lambda x: x["start"])
        
        # Find gaps between busy periods within working hours
        available_slots = []
        current_date = start_date.date()
        end_date_only = end_date.date()
        
        while current_date <= end_date_only:
            day_start = datetime.combine(
                current_date,
                datetime.min.time().replace(hour=working_hours[0])
            )
            day_end = datetime.combine(
                current_date,
                datetime.min.time().replace(hour=working_hours[1])
            )
            
            # Find free slots for this day
            cursor = day_start
            for busy in all_busy:
                busy_start = datetime.fromisoformat(busy["start"].replace("Z", "+00:00")).replace(tzinfo=None)
                busy_end = datetime.fromisoformat(busy["end"].replace("Z", "+00:00")).replace(tzinfo=None)
                
                if busy_start.date() != current_date:
                    continue
                
                if cursor + timedelta(minutes=duration_minutes) <= busy_start:
                    available_slots.append({
                        "start": cursor.isoformat(),
                        "end": (cursor + timedelta(minutes=duration_minutes)).isoformat(),
                        "duration_minutes": duration_minutes,
                    })
                
                cursor = max(cursor, busy_end)
            
            # Check remaining time in day
            if cursor + timedelta(minutes=duration_minutes) <= day_end:
                available_slots.append({
                    "start": cursor.isoformat(),
                    "end": (cursor + timedelta(minutes=duration_minutes)).isoformat(),
                    "duration_minutes": duration_minutes,
                })
            
            current_date += timedelta(days=1)
        
        return available_slots[:20]  # Limit results
    
    # =========================================================================
    # Events
    # =========================================================================
    
    async def create_event(
        self,
        calendar_id: str,
        summary: str,
        start_time: datetime,
        end_time: datetime,
        attendees: list[str],
        description: str = "",
        location: str = "",
        video_conference: bool = True,
    ) -> Optional[dict]:
        """
        Create a calendar event (interview).
        
        Optionally adds Google Meet video conference.
        """
        if not self.service:
            return None
        
        event = {
            "summary": summary,
            "description": description,
            "location": location,
            "start": {
                "dateTime": start_time.isoformat(),
                "timeZone": "UTC",
            },
            "end": {
                "dateTime": end_time.isoformat(),
                "timeZone": "UTC",
            },
            "attendees": [{"email": email} for email in attendees],
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "email", "minutes": 24 * 60},  # 1 day before
                    {"method": "popup", "minutes": 30},
                ],
            },
        }
        
        # Add Google Meet
        if video_conference:
            event["conferenceData"] = {
                "createRequest": {
                    "requestId": f"interview-{start_time.timestamp()}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }
        
        try:
            result = self.service.events().insert(
                calendarId=calendar_id,
                body=event,
                conferenceDataVersion=1 if video_conference else 0,
                sendUpdates="all",  # Send invites
            ).execute()
            
            logger.info(
                "calendar_event_created",
                event_id=result.get("id"),
                summary=summary,
            )
            
            return {
                "id": result.get("id"),
                "html_link": result.get("htmlLink"),
                "meet_link": result.get("hangoutLink"),
                "start": result.get("start", {}).get("dateTime"),
                "end": result.get("end", {}).get("dateTime"),
            }
            
        except Exception as e:
            logger.error("create_event_failed", error=str(e))
            return None
    
    async def update_event(
        self,
        calendar_id: str,
        event_id: str,
        updates: dict,
    ) -> Optional[dict]:
        """Update an existing event."""
        if not self.service:
            return None
        
        try:
            # Get existing event
            event = self.service.events().get(
                calendarId=calendar_id,
                eventId=event_id,
            ).execute()
            
            # Apply updates
            event.update(updates)
            
            result = self.service.events().update(
                calendarId=calendar_id,
                eventId=event_id,
                body=event,
                sendUpdates="all",
            ).execute()
            
            return {
                "id": result.get("id"),
                "html_link": result.get("htmlLink"),
                "updated": result.get("updated"),
            }
            
        except Exception as e:
            logger.error("update_event_failed", error=str(e))
            return None
    
    async def delete_event(
        self,
        calendar_id: str,
        event_id: str,
        notify_attendees: bool = True,
    ) -> bool:
        """Delete/cancel an event."""
        if not self.service:
            return False
        
        try:
            self.service.events().delete(
                calendarId=calendar_id,
                eventId=event_id,
                sendUpdates="all" if notify_attendees else "none",
            ).execute()
            
            logger.info("calendar_event_deleted", event_id=event_id)
            return True
            
        except Exception as e:
            logger.error("delete_event_failed", error=str(e))
            return False
    
    async def get_upcoming_events(
        self,
        calendar_id: str,
        max_results: int = 10,
    ) -> list[dict]:
        """Get upcoming events from a calendar."""
        if not self.service:
            return []
        
        try:
            now = datetime.utcnow().isoformat() + "Z"
            
            result = self.service.events().list(
                calendarId=calendar_id,
                timeMin=now,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            ).execute()
            
            events = result.get("items", [])
            
            return [
                {
                    "id": event.get("id"),
                    "summary": event.get("summary"),
                    "start": event.get("start", {}).get("dateTime"),
                    "end": event.get("end", {}).get("dateTime"),
                    "attendees": [a.get("email") for a in event.get("attendees", [])],
                    "meet_link": event.get("hangoutLink"),
                    "html_link": event.get("htmlLink"),
                }
                for event in events
            ]
            
        except Exception as e:
            logger.error("get_events_failed", error=str(e))
            return []


# Global instance
_google_calendar_adapter: Optional[GoogleCalendarAdapter] = None


def get_google_calendar_adapter() -> GoogleCalendarAdapter:
    """Get the global Google Calendar adapter instance."""
    global _google_calendar_adapter
    if _google_calendar_adapter is None:
        _google_calendar_adapter = GoogleCalendarAdapter()
    return _google_calendar_adapter
