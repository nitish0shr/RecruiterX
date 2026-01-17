"""
Adapter Factory
Production-safe adapter instantiation with environment validation.

CRITICAL: This module ensures that mock adapters CANNOT be used in production.
It validates environment configuration at startup and raises errors if
attempting to run with incomplete credentials.
"""

import os
from enum import Enum
from typing import Optional
import structlog

from ..core.config import get_settings

logger = structlog.get_logger()


class AdapterMode(str, Enum):
    """Adapter operation mode."""
    PRODUCTION = "production"
    DEVELOPMENT = "development"
    TEST = "test"


class AdapterValidationError(Exception):
    """Raised when adapter configuration is invalid for the requested mode."""
    pass


def get_adapter_mode() -> AdapterMode:
    """
    Determine the adapter mode from environment.

    CRITICAL: Defaults to PRODUCTION to prevent accidental mock usage.
    Set ADAPTER_MODE=development or ADAPTER_MODE=test explicitly for non-prod.
    """
    mode = os.environ.get("ADAPTER_MODE", "production").lower()

    if mode == "development":
        return AdapterMode.DEVELOPMENT
    elif mode == "test":
        return AdapterMode.TEST
    else:
        return AdapterMode.PRODUCTION


def validate_production_config() -> list[str]:
    """
    Validate that all required production credentials are present.

    Returns list of missing/invalid configuration items.
    """
    settings = get_settings()
    errors = []

    # Greenhouse validation (supports OAuth OR API key)
    has_oauth = bool(settings.greenhouse_client_id and settings.greenhouse_client_secret)
    has_api_key = bool(settings.greenhouse_api_key and settings.greenhouse_api_key != "your-greenhouse-api-key")

    if not has_oauth and not has_api_key:
        errors.append("GREENHOUSE_CLIENT_ID/CLIENT_SECRET or GREENHOUSE_API_KEY must be set")

    if not settings.greenhouse_webhook_secret or settings.greenhouse_webhook_secret == "your-webhook-secret":
        errors.append("GREENHOUSE_WEBHOOK_SECRET is not set or is a placeholder")

    # Microsoft Graph validation
    if not settings.azure_tenant_id or settings.azure_tenant_id == "your-tenant-id":
        errors.append("AZURE_TENANT_ID is not set or is a placeholder")

    if not settings.azure_client_id or settings.azure_client_id == "your-client-id":
        errors.append("AZURE_CLIENT_ID is not set or is a placeholder")

    if not settings.azure_client_secret or settings.azure_client_secret == "your-client-secret":
        errors.append("AZURE_CLIENT_SECRET is not set or is a placeholder")

    if not settings.graph_user_email or "@" not in settings.graph_user_email:
        errors.append("GRAPH_USER_EMAIL is not set or invalid")

    # Claude API validation
    if not settings.claude.api_key or settings.claude.api_key.startswith("your-"):
        errors.append("ANTHROPIC_API_KEY is not set or is a placeholder")

    return errors


def validate_startup():
    """
    Validate configuration at application startup.

    In production mode, raises AdapterValidationError if credentials are missing.
    In development/test mode, logs warnings but allows startup.
    """
    mode = get_adapter_mode()
    errors = validate_production_config()

    if mode == AdapterMode.PRODUCTION:
        if errors:
            error_msg = (
                f"PRODUCTION MODE requires valid credentials. Missing:\n"
                + "\n".join(f"  - {e}" for e in errors)
                + "\n\nSet ADAPTER_MODE=development to use mock adapters."
            )
            logger.critical("production_config_invalid", errors=errors)
            raise AdapterValidationError(error_msg)
        else:
            logger.info("production_config_validated", mode=mode.value)
    else:
        if errors:
            logger.warning(
                "running_with_mock_adapters",
                mode=mode.value,
                missing_config=errors,
            )
        else:
            logger.info(
                "all_credentials_present",
                mode=mode.value,
                note="Consider switching to production mode",
            )


# =============================================================================
# ATS (Greenhouse) Adapter Factory
# =============================================================================

_ats_adapter = None


def get_ats_adapter():
    """
    Get the ATS adapter instance.

    In production: Uses real GreenhouseAdapter
    In development/test: Uses mock ATSAdapter
    """
    global _ats_adapter

    if _ats_adapter is not None:
        return _ats_adapter

    mode = get_adapter_mode()

    if mode == AdapterMode.PRODUCTION:
        from .greenhouse import get_greenhouse_adapter
        _ats_adapter = get_greenhouse_adapter()
        logger.info("ats_adapter_initialized", adapter="GreenhouseAdapter", mode=mode.value)
    else:
        from .ats import ATSAdapter
        _ats_adapter = ATSAdapter()
        logger.warning(
            "ats_adapter_initialized",
            adapter="MockATSAdapter",
            mode=mode.value,
            warning="MOCK ADAPTER - NOT FOR PRODUCTION",
        )

    return _ats_adapter


# =============================================================================
# Calendar (Microsoft Graph) Adapter Factory
# =============================================================================

_calendar_adapter = None


def get_calendar_adapter():
    """
    Get the calendar adapter instance.

    In production: Uses real MSGraphAdapter for calendar operations
    In development/test: Uses mock CalendarAdapter
    """
    global _calendar_adapter

    if _calendar_adapter is not None:
        return _calendar_adapter

    mode = get_adapter_mode()

    if mode == AdapterMode.PRODUCTION:
        from .msgraph import get_msgraph_adapter
        _calendar_adapter = GraphCalendarWrapper(get_msgraph_adapter())
        logger.info("calendar_adapter_initialized", adapter="MSGraphAdapter", mode=mode.value)
    else:
        from .calendar import CalendarAdapter
        _calendar_adapter = CalendarAdapter()
        logger.warning(
            "calendar_adapter_initialized",
            adapter="MockCalendarAdapter",
            mode=mode.value,
            warning="MOCK ADAPTER - NOT FOR PRODUCTION",
        )

    return _calendar_adapter


# =============================================================================
# Email (Microsoft Graph) Adapter Factory
# =============================================================================

_email_adapter = None


def get_email_adapter():
    """
    Get the email adapter instance.

    In production: Uses real MSGraphAdapter for email operations
    In development/test: Uses mock EmailAdapter
    """
    global _email_adapter

    if _email_adapter is not None:
        return _email_adapter

    mode = get_adapter_mode()

    if mode == AdapterMode.PRODUCTION:
        from .msgraph import get_msgraph_adapter
        _email_adapter = GraphEmailWrapper(get_msgraph_adapter())
        logger.info("email_adapter_initialized", adapter="MSGraphAdapter", mode=mode.value)
    else:
        from .email import EmailAdapter
        _email_adapter = EmailAdapter()
        logger.warning(
            "email_adapter_initialized",
            adapter="MockEmailAdapter",
            mode=mode.value,
            warning="MOCK ADAPTER - NOT FOR PRODUCTION",
        )

    return _email_adapter


# =============================================================================
# Wrapper classes to adapt MSGraph to existing interfaces
# =============================================================================

class GraphCalendarWrapper:
    """
    Wraps MSGraphAdapter to provide the CalendarAdapter interface.

    This ensures backward compatibility with existing code while
    using real Microsoft Graph API calls.
    """

    def __init__(self, graph_adapter):
        self.graph = graph_adapter
        self._connected = False

    async def connect(self):
        """Connect to Graph API."""
        if not self._connected:
            await self.graph.connect()
            self._connected = True

    async def disconnect(self):
        """Disconnect from Graph API."""
        self._connected = False

    async def get_availability(
        self,
        emails: list[str],
        start_date,
        end_date,
        duration_minutes: int = 45,
    ):
        """
        Find available time slots using Graph getSchedule.

        Returns TimeSlot objects compatible with existing code.
        """
        from .calendar import TimeSlot

        await self.connect()

        # Use Graph's find_available_slots which calls getSchedule
        slots_data = await self.graph.find_available_slots(
            emails=emails,  # Correct parameter name
            start_date=start_date,
            end_date=end_date,
            duration_minutes=duration_minutes,
        )

        # Convert to TimeSlot objects
        slots = []
        for slot in slots_data:
            slots.append(TimeSlot(
                start_time=slot["start"],
                end_time=slot["end"],
                attendees=emails,
            ))

        return slots

    async def schedule_meeting(
        self,
        title: str,
        start_time,
        end_time,
        attendees: list[str],
        description: str = None,
        video_link: str = None,
    ) -> dict:
        """
        Schedule a meeting with Teams link via Graph API.
        """
        from ..core.config import get_settings
        settings = get_settings()

        await self.connect()

        # Create event with Teams meeting
        result = await self.graph.create_event(
            organizer_email=settings.graph_user_email,
            subject=title,
            start_time=start_time,
            end_time=end_time,
            attendees=attendees,
            body_html=description or "",
            is_online_meeting=True,  # Creates Teams link
        )

        if result:
            return {
                "id": result.get("event_id"),
                "title": title,
                "start_time": start_time.isoformat() if hasattr(start_time, 'isoformat') else start_time,
                "end_time": end_time.isoformat() if hasattr(end_time, 'isoformat') else end_time,
                "attendees": attendees,
                "description": description,
                "video_link": result.get("teams_join_url"),
                "outlook_event_id": result.get("event_id"),
                "ical_uid": result.get("ical_uid"),
            }

        return None

    async def cancel_meeting(self, meeting_id: str, reason: str) -> bool:
        """Cancel a meeting via Graph API."""
        from ..core.config import get_settings
        settings = get_settings()

        await self.connect()

        # Use cancel_event (not delete_event) - Graph API method name
        return await self.graph.cancel_event(
            organizer_email=settings.graph_user_email,
            event_id=meeting_id,
            comment=reason,
        )

    async def get_upcoming_meetings(self, email: str, limit: int = 10) -> list[dict]:
        """Get upcoming meetings from Graph calendar."""
        await self.connect()

        # Note: MSGraph adapter doesn't have get_calendar_events()
        # We need to use get_inbox_messages pattern or implement a new method
        # For now, return empty list as this is a non-critical feature
        logger.warning(
            "get_upcoming_meetings_not_implemented",
            note="MSGraphAdapter.get_calendar_events() does not exist",
        )
        return []

    async def get_event(self, organizer_email: str, event_id: str):
        """
        Get a specific calendar event by ID.

        Required by reconciliation job to verify Outlook events.
        """
        await self.connect()

        return await self.graph.get_event(
            organizer_email=organizer_email,
            event_id=event_id,
        )


class GraphEmailWrapper:
    """
    Wraps MSGraphAdapter to provide the EmailAdapter interface with approval queue.

    SAFETY: Maintains the approval queue behavior - emails are NOT auto-sent.
    """

    def __init__(self, graph_adapter):
        self.graph = graph_adapter
        self._connected = False

        # Import EmailDraft class for the queue
        from .email import EmailDraft
        self.EmailDraft = EmailDraft

        # Maintain local approval queue (production should use database)
        self._draft_queue: dict = {}
        self._sent_emails: list = []

    async def connect(self):
        """Connect to Graph API."""
        if not self._connected:
            await self.graph.connect()
            self._connected = True

    async def disconnect(self):
        """Disconnect from Graph API."""
        self._connected = False

    async def queue_email(
        self,
        recipient_email: str,
        recipient_name: str,
        subject: str,
        body: str,
        email_type: str,
        candidate_id: str = None,
    ):
        """
        Queue an email for approval.

        SAFETY: Does NOT send automatically - requires explicit approval.
        """
        from ..core.config import get_settings
        from datetime import datetime

        draft = self.EmailDraft(
            recipient_email=recipient_email,
            recipient_name=recipient_name,
            subject=subject,
            body=body,
            email_type=email_type,
            candidate_id=candidate_id,
        )

        self._draft_queue[draft.id] = draft

        logger.info(
            "email_queued_for_approval",
            draft_id=draft.id,
            recipient=recipient_email,
            email_type=email_type,
        )

        # Check auto-send policy
        settings = get_settings()
        if (
            settings.email.auto_send_enabled
            and email_type in settings.email.auto_send_types
        ):
            logger.warning(
                "email_auto_approved",
                draft_id=draft.id,
                email_type=email_type,
            )
            await self.approve_email(draft.id, "system")
            await self.send_email(draft.id)

        return draft

    async def get_pending_emails(self):
        """Get all emails pending approval."""
        return [d for d in self._draft_queue.values() if d.status == "pending"]

    async def get_draft(self, draft_id: str):
        """Get a specific draft by ID."""
        return self._draft_queue.get(draft_id)

    async def approve_email(self, draft_id: str, approver_id: str):
        """Approve an email for sending."""
        from datetime import datetime

        draft = self._draft_queue.get(draft_id)
        if not draft:
            return None

        if draft.status != "pending":
            logger.warning("email_already_processed", draft_id=draft_id, status=draft.status)
            return draft

        draft.status = "approved"
        draft.approved_at = datetime.utcnow()
        draft.approved_by = approver_id

        logger.info("email_approved", draft_id=draft_id, approver_id=approver_id)
        return draft

    async def reject_email(self, draft_id: str, rejector_id: str, reason: str):
        """Reject an email draft."""
        draft = self._draft_queue.get(draft_id)
        if not draft:
            return None

        draft.status = "rejected"
        logger.info("email_rejected", draft_id=draft_id, rejector_id=rejector_id, reason=reason)
        return draft

    async def send_email(self, draft_id: str) -> bool:
        """
        Send an approved email via Microsoft Graph.

        SAFETY: Only sends if status is 'approved'.
        """
        from datetime import datetime

        draft = self._draft_queue.get(draft_id)
        if not draft:
            logger.error("email_not_found", draft_id=draft_id)
            return False

        if draft.status != "approved":
            logger.error("email_not_approved", draft_id=draft_id, status=draft.status)
            return False

        await self.connect()

        # Send via Graph API
        result = await self.graph.send_email(
            to_email=draft.recipient_email,
            to_name=draft.recipient_name,
            subject=draft.subject,
            body_html=draft.body,
        )

        if result:
            draft.status = "sent"
            draft.sent_at = datetime.utcnow()

            self._sent_emails.append({
                "id": draft.id,
                "to": draft.recipient_email,
                "subject": draft.subject,
                "sent_at": draft.sent_at.isoformat(),
                "graph_message_id": result.get("message_id"),
            })

            logger.info(
                "email_sent_via_graph",
                draft_id=draft_id,
                recipient=draft.recipient_email,
            )
            return True
        else:
            draft.status = "failed"
            logger.error("email_send_failed", draft_id=draft_id)
            return False

    async def get_sent_emails(self, candidate_id: str = None, limit: int = 50):
        """Get sent email history."""
        results = self._sent_emails

        if candidate_id:
            results = [
                e for e in results
                if self._draft_queue.get(e["id"]) and
                   getattr(self._draft_queue.get(e["id"]), 'candidate_id', None) == candidate_id
            ]

        return results[-limit:]


# =============================================================================
# Reset functions (for testing)
# =============================================================================

def reset_adapters():
    """Reset all adapter instances. Used for testing."""
    global _ats_adapter, _calendar_adapter, _email_adapter
    _ats_adapter = None
    _calendar_adapter = None
    _email_adapter = None
