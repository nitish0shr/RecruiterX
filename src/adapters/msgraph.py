"""
Microsoft Graph API Adapter
Real integration with Microsoft 365 (Outlook, Calendar, Teams).

Uses OAuth2 Client Credentials flow for application permissions.
Requires Azure AD app registration with:
- Mail.Send (application)
- Calendars.ReadWrite (application)
- Schedule.Read.All (application)
- OnlineMeetings.ReadWrite.All (application, optional)
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4
import httpx
import structlog

from .base import BaseAdapter
from ..core.config import get_settings

logger = structlog.get_logger()


class MicrosoftGraphAdapter(BaseAdapter):
    """
    Adapter for Microsoft Graph API (Outlook Mail, Calendar, Teams).
    
    Environment variables required:
    - AZURE_TENANT_ID
    - AZURE_CLIENT_ID  
    - AZURE_CLIENT_SECRET
    - GRAPH_USER_EMAIL (the service account email for sending)
    """
    
    def __init__(self):
        self.settings = get_settings()
        self.tenant_id = self.settings.azure_tenant_id
        self.client_id = self.settings.azure_client_id
        self.client_secret = self.settings.azure_client_secret
        self.user_email = self.settings.graph_user_email
        
        self.token_url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        self.base_url = "https://graph.microsoft.com/v1.0"
        
        self._access_token: Optional[str] = None
        self._token_expires_at: Optional[datetime] = None
        self._client: Optional[httpx.AsyncClient] = None
    
    # =========================================================================
    # OAuth2 Token Management
    # =========================================================================
    
    async def _get_access_token(self) -> str:
        """Get or refresh OAuth2 access token using client credentials flow."""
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
                self.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": "https://graph.microsoft.com/.default",
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    "graph_token_error",
                    status=response.status_code,
                    body=response.text,
                )
                raise Exception(f"Failed to get Graph token: {response.text}")
            
            data = response.json()
            self._access_token = data["access_token"]
            self._token_expires_at = now + timedelta(seconds=data["expires_in"])
            
            logger.info("graph_token_acquired", expires_in=data["expires_in"])
            return self._access_token
    
    async def _get_client(self) -> httpx.AsyncClient:
        """Get authenticated HTTP client."""
        token = await self._get_access_token()

        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=30.0,
            )

        # Update auth header
        self._client.headers["Authorization"] = f"Bearer {token}"
        self._client.headers["Content-Type"] = "application/json"

        return self._client

    async def connect(self) -> bool:
        """Test connection to Graph API."""
        try:
            client = await self._get_client()
            response = await client.get(f"/users/{self.user_email}")
            return response.status_code == 200
        except Exception as e:
            logger.error("graph_connection_failed", error=str(e))
            return False
    
    async def disconnect(self) -> None:
        """Close HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
    
    async def health_check(self) -> dict:
        """Check Graph API health."""
        try:
            client = await self._get_client()
            response = await client.get(f"/users/{self.user_email}")
            return {
                "status": "healthy" if response.status_code == 200 else "unhealthy",
                "api": "microsoft_graph",
                "response_time_ms": response.elapsed.total_seconds() * 1000,
            }
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
    
    # =========================================================================
    # Email Operations
    # =========================================================================
    
    async def send_email(
        self,
        to_email: str,
        to_name: str,
        subject: str,
        body_html: str,
        reply_to: Optional[str] = None,
        cc: Optional[list[str]] = None,
        importance: str = "normal",
        conversation_id: Optional[str] = None,
    ) -> Optional[dict]:
        """
        Send an email via Graph API.
        
        Returns message ID and other metadata on success.
        """
        client = await self._get_client()
        
        message = {
            "subject": subject,
            "body": {
                "contentType": "HTML",
                "content": body_html,
            },
            "toRecipients": [
                {"emailAddress": {"address": to_email, "name": to_name}}
            ],
            "importance": importance,
        }
        
        if cc:
            message["ccRecipients"] = [
                {"emailAddress": {"address": email}} for email in cc
            ]
        
        if reply_to:
            message["replyTo"] = [{"emailAddress": {"address": reply_to}}]
        
        # Note: Graph API sendMail does NOT return the message ID directly
        # We need to save as draft first, then send, to get the ID
        # For now, use sendMail for simplicity
        
        try:
            response = await client.post(
                f"/users/{self.user_email}/sendMail",
                json={"message": message, "saveToSentItems": True},
            )
            
            if response.status_code == 202:  # Accepted
                logger.info(
                    "graph_email_sent",
                    to=to_email,
                    subject=subject,
                )
                return {
                    "status": "sent",
                    "to": to_email,
                    "subject": subject,
                    "sent_at": datetime.utcnow().isoformat(),
                }
            else:
                logger.error(
                    "graph_email_failed",
                    status=response.status_code,
                    body=response.text,
                )
                return None
                
        except Exception as e:
            logger.error("graph_email_exception", error=str(e))
            return None
    
    async def get_inbox_messages(
        self,
        folder: str = "inbox",
        unread_only: bool = True,
        since: Optional[datetime] = None,
        limit: int = 50,
    ) -> list[dict]:
        """
        Get messages from inbox (for polling ingestion).
        
        For production, use Graph subscriptions instead.
        """
        client = await self._get_client()
        
        # Build OData filter
        filters = []
        if unread_only:
            filters.append("isRead eq false")
        if since:
            filters.append(f"receivedDateTime ge {since.isoformat()}Z")
        
        params = {
            "$top": limit,
            "$orderby": "receivedDateTime desc",
            "$select": "id,subject,from,receivedDateTime,body,conversationId,internetMessageId",
        }
        
        if filters:
            params["$filter"] = " and ".join(filters)
        
        try:
            response = await client.get(
                f"/users/{self.user_email}/mailFolders/{folder}/messages",
                params=params,
            )
            
            if response.status_code == 200:
                messages = response.json().get("value", [])
                return [self._normalize_email(m) for m in messages]
            else:
                logger.error("graph_inbox_failed", status=response.status_code)
                return []
                
        except Exception as e:
            logger.error("graph_inbox_exception", error=str(e))
            return []
    
    async def mark_as_read(self, message_id: str) -> bool:
        """Mark a message as read."""
        client = await self._get_client()
        
        try:
            response = await client.patch(
                f"/users/{self.user_email}/messages/{message_id}",
                json={"isRead": True},
            )
            return response.status_code == 200
        except Exception as e:
            logger.error("graph_mark_read_failed", error=str(e))
            return False
    
    # =========================================================================
    # Calendar Operations
    # =========================================================================
    
    async def get_schedule(
        self,
        emails: list[str],
        start_time: datetime,
        end_time: datetime,
        timezone: str = "UTC",
    ) -> dict:
        """
        Get free/busy availability for multiple users.
        
        Uses the /getSchedule endpoint which is the correct way
        to check availability across users.
        """
        client = await self._get_client()
        
        payload = {
            "schedules": emails,
            "startTime": {
                "dateTime": start_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": timezone,
            },
            "endTime": {
                "dateTime": end_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": timezone,
            },
            "availabilityViewInterval": 30,  # 30-minute slots
        }
        
        try:
            response = await client.post(
                f"/users/{self.user_email}/calendar/getSchedule",
                json=payload,
            )
            
            if response.status_code == 200:
                data = response.json()
                return self._normalize_schedule(data.get("value", []))
            else:
                logger.error(
                    "graph_schedule_failed",
                    status=response.status_code,
                    body=response.text,
                )
                return {"error": response.text}
                
        except Exception as e:
            logger.error("graph_schedule_exception", error=str(e))
            return {"error": str(e)}
    
    async def find_available_slots(
        self,
        emails: list[str],
        start_date: datetime,
        end_date: datetime,
        duration_minutes: int = 60,
        working_hours: tuple = (9, 17),
        timezone: str = "UTC",
    ) -> list[dict]:
        """
        Find mutually available time slots across all attendees.
        """
        schedule = await self.get_schedule(
            emails=emails,
            start_time=start_date,
            end_time=end_date,
            timezone=timezone,
        )
        
        if "error" in schedule:
            return []
        
        # Parse availability views and find common free slots
        available_slots = []
        current = start_date
        
        while current < end_date:
            # Skip weekends
            if current.weekday() >= 5:
                current += timedelta(days=1)
                current = current.replace(hour=working_hours[0], minute=0)
                continue
            
            # Check working hours
            if current.hour < working_hours[0]:
                current = current.replace(hour=working_hours[0], minute=0)
                continue
            
            if current.hour >= working_hours[1]:
                current += timedelta(days=1)
                current = current.replace(hour=working_hours[0], minute=0)
                continue
            
            slot_end = current + timedelta(minutes=duration_minutes)
            
            # Check if all attendees are free
            all_free = True
            for email, avail in schedule.items():
                if not self._is_free_in_slot(avail, current, slot_end):
                    all_free = False
                    break
            
            if all_free:
                available_slots.append({
                    "start": current.isoformat(),
                    "end": slot_end.isoformat(),
                    "duration_minutes": duration_minutes,
                    "attendees": emails,
                })
            
            current += timedelta(minutes=30)  # 30-minute increments
            
            if len(available_slots) >= 10:
                break
        
        return available_slots
    
    async def create_event(
        self,
        organizer_email: str,
        subject: str,
        start_time: datetime,
        end_time: datetime,
        attendees: list[str],
        body_html: str = "",
        location: str = "",
        is_online_meeting: bool = True,
        timezone: str = "UTC",
    ) -> Optional[dict]:
        """
        Create a calendar event with optional Teams meeting.
        
        Returns event details including Teams join URL.
        """
        client = await self._get_client()
        
        event = {
            "subject": subject,
            "body": {
                "contentType": "HTML",
                "content": body_html,
            },
            "start": {
                "dateTime": start_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": timezone,
            },
            "end": {
                "dateTime": end_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": timezone,
            },
            "attendees": [
                {
                    "emailAddress": {"address": email},
                    "type": "required",
                }
                for email in attendees
            ],
            "isOnlineMeeting": is_online_meeting,
            "onlineMeetingProvider": "teamsForBusiness" if is_online_meeting else None,
        }
        
        if location:
            event["location"] = {"displayName": location}
        
        try:
            response = await client.post(
                f"/users/{organizer_email}/events",
                json=event,
            )
            
            if response.status_code in (200, 201):
                data = response.json()
                
                result = {
                    "id": data.get("id"),
                    "ical_uid": data.get("iCalUId"),
                    "web_link": data.get("webLink"),
                    "subject": data.get("subject"),
                    "start": data.get("start", {}).get("dateTime"),
                    "end": data.get("end", {}).get("dateTime"),
                    "attendees": [
                        a.get("emailAddress", {}).get("address")
                        for a in data.get("attendees", [])
                    ],
                }
                
                # Get Teams join URL
                if is_online_meeting and data.get("onlineMeeting"):
                    result["teams_join_url"] = data["onlineMeeting"].get("joinUrl")
                
                logger.info(
                    "graph_event_created",
                    event_id=result["id"],
                    subject=subject,
                    teams_url=result.get("teams_join_url"),
                )
                
                return result
            else:
                logger.error(
                    "graph_event_failed",
                    status=response.status_code,
                    body=response.text,
                )
                return None
                
        except Exception as e:
            logger.error("graph_event_exception", error=str(e))
            return None
    
    async def update_event(
        self,
        organizer_email: str,
        event_id: str,
        updates: dict,
        send_updates: bool = True,
    ) -> Optional[dict]:
        """Update an existing calendar event."""
        client = await self._get_client()
        
        try:
            response = await client.patch(
                f"/users/{organizer_email}/events/{event_id}",
                json=updates,
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info("graph_event_updated", event_id=event_id)
                return {
                    "id": data.get("id"),
                    "updated": True,
                }
            else:
                logger.error("graph_event_update_failed", status=response.status_code)
                return None
                
        except Exception as e:
            logger.error("graph_event_update_exception", error=str(e))
            return None
    
    async def cancel_event(
        self,
        organizer_email: str,
        event_id: str,
        comment: str = "",
    ) -> bool:
        """Cancel an event and notify attendees."""
        client = await self._get_client()
        
        try:
            response = await client.post(
                f"/users/{organizer_email}/events/{event_id}/cancel",
                json={"comment": comment} if comment else {},
            )
            
            if response.status_code == 202:
                logger.info("graph_event_cancelled", event_id=event_id)
                return True
            else:
                logger.error("graph_event_cancel_failed", status=response.status_code)
                return False
                
        except Exception as e:
            logger.error("graph_event_cancel_exception", error=str(e))
            return False
    
    async def get_event(
        self,
        organizer_email: str,
        event_id: str,
    ) -> Optional[dict]:
        """Get details of a specific event."""
        client = await self._get_client()
        
        try:
            response = await client.get(
                f"/users/{organizer_email}/events/{event_id}",
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "id": data.get("id"),
                    "ical_uid": data.get("iCalUId"),
                    "subject": data.get("subject"),
                    "start": data.get("start", {}).get("dateTime"),
                    "end": data.get("end", {}).get("dateTime"),
                    "is_cancelled": data.get("isCancelled", False),
                    "teams_join_url": data.get("onlineMeeting", {}).get("joinUrl"),
                }
            return None
            
        except Exception as e:
            logger.error("graph_get_event_exception", error=str(e))
            return None
    
    # =========================================================================
    # Graph Subscriptions (Webhooks)
    # =========================================================================
    
    async def create_subscription(
        self,
        resource: str,
        change_types: list[str],
        notification_url: str,
        expiration_minutes: int = 4230,  # Max for mail is ~3 days
        client_state: Optional[str] = None,
    ) -> Optional[dict]:
        """
        Create a Graph subscription for webhooks.
        
        Resources:
        - /users/{id}/mailFolders/inbox/messages
        - /users/{id}/events
        """
        client = await self._get_client()
        
        expiration = datetime.utcnow() + timedelta(minutes=expiration_minutes)
        
        subscription = {
            "changeType": ",".join(change_types),
            "notificationUrl": notification_url,
            "resource": resource,
            "expirationDateTime": expiration.strftime("%Y-%m-%dT%H:%M:%S.0000000Z"),
            "clientState": client_state or str(uuid4()),
        }
        
        try:
            response = await client.post("/subscriptions", json=subscription)
            
            if response.status_code in (200, 201):
                data = response.json()
                logger.info(
                    "graph_subscription_created",
                    subscription_id=data.get("id"),
                    resource=resource,
                    expires=data.get("expirationDateTime"),
                )
                return {
                    "id": data.get("id"),
                    "resource": data.get("resource"),
                    "client_state": data.get("clientState"),
                    "expiration": data.get("expirationDateTime"),
                }
            else:
                logger.error(
                    "graph_subscription_failed",
                    status=response.status_code,
                    body=response.text,
                )
                return None
                
        except Exception as e:
            logger.error("graph_subscription_exception", error=str(e))
            return None
    
    async def renew_subscription(
        self,
        subscription_id: str,
        expiration_minutes: int = 4230,
    ) -> Optional[dict]:
        """Renew a subscription before it expires."""
        client = await self._get_client()
        
        expiration = datetime.utcnow() + timedelta(minutes=expiration_minutes)
        
        try:
            response = await client.patch(
                f"/subscriptions/{subscription_id}",
                json={
                    "expirationDateTime": expiration.strftime("%Y-%m-%dT%H:%M:%S.0000000Z"),
                },
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info(
                    "graph_subscription_renewed",
                    subscription_id=subscription_id,
                    expires=data.get("expirationDateTime"),
                )
                return {
                    "id": data.get("id"),
                    "expiration": data.get("expirationDateTime"),
                }
            else:
                logger.error("graph_subscription_renew_failed", status=response.status_code)
                return None
                
        except Exception as e:
            logger.error("graph_subscription_renew_exception", error=str(e))
            return None
    
    async def delete_subscription(self, subscription_id: str) -> bool:
        """Delete a subscription."""
        client = await self._get_client()
        
        try:
            response = await client.delete(f"/subscriptions/{subscription_id}")
            return response.status_code == 204
        except Exception as e:
            logger.error("graph_subscription_delete_exception", error=str(e))
            return False
    
    # =========================================================================
    # Normalization Helpers
    # =========================================================================
    
    def _normalize_email(self, msg: dict) -> dict:
        """Normalize Graph email to internal format."""
        from_addr = msg.get("from", {}).get("emailAddress", {})
        
        return {
            "id": msg.get("id"),
            "conversation_id": msg.get("conversationId"),
            "internet_message_id": msg.get("internetMessageId"),
            "subject": msg.get("subject"),
            "from_email": from_addr.get("address"),
            "from_name": from_addr.get("name"),
            "received_at": msg.get("receivedDateTime"),
            "body_html": msg.get("body", {}).get("content"),
            "is_read": msg.get("isRead", False),
        }
    
    def _normalize_schedule(self, schedules: list) -> dict:
        """Normalize getSchedule response."""
        result = {}
        
        for schedule in schedules:
            email = schedule.get("scheduleId")
            result[email] = {
                "availability_view": schedule.get("availabilityView", ""),
                "working_hours": schedule.get("workingHours"),
                "schedule_items": [
                    {
                        "status": item.get("status"),
                        "start": item.get("start", {}).get("dateTime"),
                        "end": item.get("end", {}).get("dateTime"),
                        "subject": item.get("subject"),
                    }
                    for item in schedule.get("scheduleItems", [])
                ],
            }
        
        return result
    
    def _is_free_in_slot(
        self,
        availability: dict,
        start: datetime,
        end: datetime,
    ) -> bool:
        """Check if a user is free during a time slot."""
        for item in availability.get("schedule_items", []):
            item_start = datetime.fromisoformat(item["start"].replace("Z", "+00:00")).replace(tzinfo=None)
            item_end = datetime.fromisoformat(item["end"].replace("Z", "+00:00")).replace(tzinfo=None)
            
            # Check for overlap
            if start < item_end and end > item_start:
                if item.get("status") in ("busy", "tentative", "oof"):
                    return False
        
        return True


# Global instance
_msgraph_adapter: Optional[MicrosoftGraphAdapter] = None


def get_msgraph_adapter() -> MicrosoftGraphAdapter:
    """Get the global Microsoft Graph adapter instance."""
    global _msgraph_adapter
    if _msgraph_adapter is None:
        _msgraph_adapter = MicrosoftGraphAdapter()
    return _msgraph_adapter
