"""
Pytest Configuration and Fixtures

Sets up test environment with mock adapters by default.
Use RUN_INTEGRATION_TESTS=1 to run against real APIs.
"""

import os
import pytest
from datetime import datetime
from uuid import uuid4

# Force development mode for tests by default
os.environ.setdefault("ADAPTER_MODE", "test")

# Only import after setting environment
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def test_mode():
    """Returns the test mode (unit vs integration)."""
    return "integration" if os.environ.get("RUN_INTEGRATION_TESTS") == "1" else "unit"


@pytest.fixture(scope="session")
def app():
    """Create the FastAPI application for testing."""
    # Reset adapters before creating app
    from src.adapters.factory import reset_adapters
    reset_adapters()

    from src.api.app import create_app
    return create_app()


@pytest.fixture
def client(app):
    """Create a test client for the FastAPI app."""
    return TestClient(app)


@pytest.fixture
def sample_candidate():
    """Sample candidate data for testing."""
    return {
        "id": str(uuid4()),
        "name": "Jane Developer",
        "email": "jane.developer@example.com",
        "resume_text": """
        Senior Software Engineer with 8 years of experience in Python,
        distributed systems, and cloud infrastructure. Previously at
        TechCorp and StartupXYZ. MS in Computer Science from MIT.
        """,
        "current_title": "Senior Engineer",
        "current_company": "TechCorp",
    }


@pytest.fixture
def sample_requisition():
    """Sample job requisition data for testing."""
    return {
        "id": str(uuid4()),
        "title": "Staff Software Engineer",
        "level": "Staff",
        "requirements": [
            "8+ years of software engineering experience",
            "Experience with distributed systems",
            "Strong Python skills",
        ],
        "nice_to_haves": [
            "Experience with ML/AI",
            "Open source contributions",
        ],
    }


@pytest.fixture
def sample_interview_feedback():
    """Sample interview feedback for testing."""
    return [
        {
            "interviewer_name": "Alice Manager",
            "interview_type": "hiring_manager",
            "competencies_assessed": ["leadership", "communication"],
            "signal": "yes",
            "key_evidence": [
                "Clear communication during system design discussion",
                "Demonstrated leadership in past team initiatives",
            ],
            "strengths": ["Strategic thinking", "Clear communicator"],
            "concerns": [],
        },
        {
            "interviewer_name": "Bob Engineer",
            "interview_type": "technical",
            "competencies_assessed": ["coding", "system_design"],
            "signal": "strong_yes",
            "key_evidence": [
                "Excellent problem-solving approach",
                "Deep knowledge of distributed systems",
            ],
            "strengths": ["Technical depth", "Clean code"],
            "concerns": ["Could explain more to non-technical audience"],
        },
    ]


@pytest.fixture
def mock_greenhouse_webhook_payload():
    """Sample Greenhouse webhook payload."""
    return {
        "action": "interview_stage",
        "payload": {
            "application": {
                "id": 12345,
                "candidate": {
                    "id": 67890,
                    "first_name": "Jane",
                    "last_name": "Developer",
                    "email_addresses": [{"value": "jane@example.com"}],
                },
                "job": {
                    "id": 111,
                    "name": "Staff Software Engineer",
                },
                "current_stage": {
                    "id": 222,
                    "name": "Onsite Interview",
                },
            },
        },
    }


@pytest.fixture
def valid_webhook_signature():
    """Generate a valid webhook signature for testing."""
    import hmac
    import hashlib
    import json

    def _make_signature(payload: dict, secret: str = "test-webhook-secret") -> str:
        body = json.dumps(payload).encode("utf-8")
        signature = hmac.new(
            secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
        return f"sha256={signature}"

    return _make_signature


# Integration test fixtures (only used when RUN_INTEGRATION_TESTS=1)

@pytest.fixture
def real_greenhouse_client(test_mode):
    """Real Greenhouse API client for integration tests."""
    if test_mode != "integration":
        pytest.skip("Integration tests not enabled")

    from src.adapters.greenhouse import get_greenhouse_adapter
    return get_greenhouse_adapter()


@pytest.fixture
def real_graph_client(test_mode):
    """Real Microsoft Graph client for integration tests."""
    if test_mode != "integration":
        pytest.skip("Integration tests not enabled")

    from src.adapters.msgraph import get_msgraph_adapter
    return get_msgraph_adapter()
