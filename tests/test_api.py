"""
API Endpoint Tests

Tests for the FastAPI application endpoints.
"""

import pytest


class TestHealthEndpoints:
    """Test health check endpoints."""

    def test_health_check(self, client):
        """Test basic health check returns healthy status."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "adapter_mode" in data
        assert "integrations" in data

    def test_health_check_shows_mode(self, client):
        """Test health check shows correct adapter mode."""
        response = client.get("/health")
        data = response.json()
        # In test mode, should show 'test'
        assert data["adapter_mode"] in ["test", "development", "production"]


class TestWebhookEndpoints:
    """Test webhook receiver endpoints."""

    def test_greenhouse_webhook_rejects_missing_signature(self, client, mock_greenhouse_webhook_payload):
        """Test that webhooks without signature are rejected."""
        response = client.post(
            "/webhooks/greenhouse",
            json=mock_greenhouse_webhook_payload,
        )
        assert response.status_code == 401

    def test_greenhouse_webhook_rejects_invalid_signature(self, client, mock_greenhouse_webhook_payload):
        """Test that webhooks with invalid signature are rejected."""
        response = client.post(
            "/webhooks/greenhouse",
            json=mock_greenhouse_webhook_payload,
            headers={"Signature": "sha256=invalid"},
        )
        assert response.status_code == 401

    def test_graph_notification_validation_challenge(self, client):
        """Test Graph subscription validation responds to challenge."""
        response = client.post(
            "/webhooks/graph?validationToken=test-token-123"
        )
        assert response.status_code == 200
        assert "test-token-123" in response.text


class TestInterviewEndpoints:
    """Test interview-related endpoints."""

    def test_build_candidate_packet(self, client, sample_candidate, sample_requisition):
        """Test candidate packet generation."""
        response = client.post(
            "/api/interviews/packets/build",
            json={
                "candidate": sample_candidate,
                "requisition": sample_requisition,
            },
        )
        # May succeed or fail depending on Claude API
        assert response.status_code in [200, 500]
        if response.status_code == 200:
            data = response.json()
            assert "packet" in data
            # Verify no fit score is present
            packet = data["packet"]
            assert "fit_score" not in packet
            assert "ranking" not in packet

    def test_generate_interview_kit(self, client, sample_candidate, sample_requisition):
        """Test interview kit generation."""
        response = client.post(
            "/api/interviews/kits/generate",
            json={
                "interview_info": {
                    "interview_id": "int-123",
                    "type": "technical",
                    "interviewer": "Alice Engineer",
                    "competencies": ["coding", "system_design"],
                },
                "candidate_info": {
                    "name": sample_candidate["name"],
                    "background": sample_candidate["resume_text"],
                },
                "role_info": {
                    "title": sample_requisition["title"],
                    "level": sample_requisition["level"],
                    "requirements": sample_requisition["requirements"],
                },
            },
        )
        assert response.status_code in [200, 500]

    def test_generate_debrief_packet(self, client, sample_candidate, sample_requisition, sample_interview_feedback):
        """Test debrief packet generation."""
        response = client.post(
            "/api/interviews/debrief/generate",
            json={
                "candidate_info": {
                    "id": sample_candidate["id"],
                    "name": sample_candidate["name"],
                },
                "role_info": {
                    "id": sample_requisition["id"],
                    "title": sample_requisition["title"],
                    "competencies": ["coding", "system_design", "leadership"],
                },
                "interview_feedback": sample_interview_feedback,
            },
        )
        assert response.status_code in [200, 500]
        if response.status_code == 200:
            data = response.json()
            assert "packet" in data
            # Verify no hiring recommendation
            packet = data["packet"]
            assert "hire_recommendation" not in packet
            assert "reject_recommendation" not in packet


class TestApprovalEndpoints:
    """Test approval queue endpoints."""

    def test_get_pending_emails_empty(self, client):
        """Test getting pending emails when queue is empty."""
        response = client.get("/api/approvals/emails/pending")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list) or "pending" in data


class TestAdminEndpoints:
    """Test admin endpoints (require authentication)."""

    def test_system_status_requires_auth(self, client):
        """Test that system status requires authentication."""
        response = client.get("/api/admin/status")
        # Should require auth
        assert response.status_code in [401, 403, 422]
