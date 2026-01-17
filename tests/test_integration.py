"""
Integration Tests

These tests run against REAL Greenhouse and Microsoft Graph APIs.
Only executed when RUN_INTEGRATION_TESTS=1 is set.

Prerequisites:
- Valid Greenhouse API key
- Valid Azure AD app registration with Graph permissions
- ADAPTER_MODE=production environment

Usage:
    RUN_INTEGRATION_TESTS=1 ADAPTER_MODE=production pytest tests/test_integration.py -v
"""

import os
import pytest
from datetime import datetime, timedelta


# Skip entire module if integration tests not enabled
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION_TESTS") != "1",
    reason="Integration tests not enabled. Set RUN_INTEGRATION_TESTS=1 to run.",
)


class TestGreenhouseIntegration:
    """Integration tests for Greenhouse Harvest API."""

    @pytest.mark.asyncio
    async def test_greenhouse_connection(self, real_greenhouse_client):
        """Test connection to Greenhouse API."""
        await real_greenhouse_client.connect()
        assert real_greenhouse_client._connected

    @pytest.mark.asyncio
    async def test_greenhouse_get_jobs(self, real_greenhouse_client):
        """Test fetching jobs from Greenhouse."""
        await real_greenhouse_client.connect()

        jobs = await real_greenhouse_client.get_jobs(status="open", limit=5)
        assert isinstance(jobs, list)
        # Verify job structure if any exist
        if jobs:
            job = jobs[0]
            assert "id" in job
            assert "name" in job or "title" in job

    @pytest.mark.asyncio
    async def test_greenhouse_create_scheduled_interview(self, real_greenhouse_client):
        """
        Test creating a scheduled interview with external_event_id.

        NOTE: This creates real data - use a test job/application.
        Skip if no test data available.
        """
        pytest.skip("Requires test job/application ID - enable manually for full integration test")

        await real_greenhouse_client.connect()

        # Would need real application_id and interview_type_id
        result = await real_greenhouse_client.create_scheduled_interview(
            application_id="TEST_APP_ID",
            interview_type_id="TEST_INTERVIEW_TYPE_ID",
            start_time=(datetime.utcnow() + timedelta(days=7)).isoformat() + "Z",
            end_time=(datetime.utcnow() + timedelta(days=7, hours=1)).isoformat() + "Z",
            interviewers=[{"email": "interviewer@example.com"}],
            external_event_id="outlook-event-id-123",
            video_conferencing_url="https://teams.microsoft.com/l/meetup-join/...",
        )

        assert result is not None
        assert "id" in result


class TestMicrosoftGraphIntegration:
    """Integration tests for Microsoft Graph API."""

    @pytest.mark.asyncio
    async def test_graph_connection(self, real_graph_client):
        """Test connection to Microsoft Graph."""
        await real_graph_client.connect()
        assert real_graph_client._connected

    @pytest.mark.asyncio
    async def test_graph_get_schedule(self, real_graph_client):
        """Test getSchedule for free/busy data."""
        await real_graph_client.connect()

        # Get free/busy for the service account
        from src.core.config import get_settings
        settings = get_settings()

        result = await real_graph_client.get_schedule(
            emails=[settings.graph_user_email],
            start_time=datetime.utcnow(),
            end_time=datetime.utcnow() + timedelta(days=7),
        )

        assert isinstance(result, dict)
        assert "schedules" in result or "error" not in result

    @pytest.mark.asyncio
    async def test_graph_create_event_with_teams(self, real_graph_client):
        """
        Test creating a calendar event with Teams meeting.

        NOTE: This creates a real calendar event.
        """
        pytest.skip("Creates real calendar event - enable manually for full integration test")

        await real_graph_client.connect()

        from src.core.config import get_settings
        settings = get_settings()

        start_time = datetime.utcnow() + timedelta(days=7, hours=2)
        end_time = start_time + timedelta(hours=1)

        result = await real_graph_client.create_event(
            organizer_email=settings.graph_user_email,
            subject="Integration Test Interview",
            start_time=start_time,
            end_time=end_time,
            attendees=[settings.graph_user_email],
            body_html="<p>This is an integration test event.</p>",
            is_online_meeting=True,
        )

        assert result is not None
        assert "event_id" in result
        assert "teams_join_url" in result

        # Clean up - delete the event
        await real_graph_client.delete_event(
            organizer_email=settings.graph_user_email,
            event_id=result["event_id"],
        )


class TestEndToEndSchedulingFlow:
    """
    End-to-end test of the complete scheduling flow.

    Tests the full path:
    1. Get interviewer availability via Graph getSchedule
    2. Find available slots
    3. Create Outlook event with Teams link
    4. Write back to Greenhouse with external_event_id and video_conferencing_url
    """

    @pytest.mark.asyncio
    async def test_full_scheduling_flow(self, real_greenhouse_client, real_graph_client):
        """
        Test complete scheduling flow with real APIs.

        NOTE: This creates real data in both systems.
        """
        pytest.skip("Full integration test - enable manually with test data")

        from src.core.config import get_settings
        settings = get_settings()

        # Step 1: Get availability
        await real_graph_client.connect()

        interviewers = [settings.graph_user_email]
        start_date = datetime.utcnow()
        end_date = start_date + timedelta(days=14)

        schedule = await real_graph_client.get_schedule(
            emails=interviewers,
            start_time=start_date,
            end_time=end_date,
        )

        assert schedule is not None

        # Step 2: Find available slots
        slots = await real_graph_client.find_available_slots(
            attendee_emails=interviewers,
            start_date=start_date,
            end_date=end_date,
            duration_minutes=45,
        )

        assert len(slots) > 0
        selected_slot = slots[0]

        # Step 3: Create Outlook event with Teams
        event = await real_graph_client.create_event(
            organizer_email=settings.graph_user_email,
            subject="Test Interview - Integration Test",
            start_time=selected_slot["start"],
            end_time=selected_slot["end"],
            attendees=interviewers,
            body_html="<p>Integration test interview</p>",
            is_online_meeting=True,
        )

        assert event is not None
        outlook_event_id = event["event_id"]
        teams_url = event.get("teams_join_url")

        assert outlook_event_id is not None
        assert teams_url is not None

        # Step 4: Write back to Greenhouse (would need real app ID)
        # await real_greenhouse_client.connect()
        # result = await real_greenhouse_client.create_scheduled_interview(
        #     application_id="TEST_APP_ID",
        #     interview_type_id="TEST_TYPE_ID",
        #     start_time=selected_slot["start"].isoformat() + "Z",
        #     end_time=selected_slot["end"].isoformat() + "Z",
        #     interviewers=[{"email": interviewers[0]}],
        #     external_event_id=outlook_event_id,
        #     video_conferencing_url=teams_url,
        # )

        # Clean up
        await real_graph_client.delete_event(
            organizer_email=settings.graph_user_email,
            event_id=outlook_event_id,
        )

        print(f"Successfully tested scheduling flow. Event ID: {outlook_event_id}")
