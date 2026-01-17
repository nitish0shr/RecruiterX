"""
Adapter Tests

Unit tests for adapter functionality and factory behavior.
"""

import os
import pytest
from datetime import datetime, timedelta


class TestAdapterFactory:
    """Test the adapter factory behavior."""

    def test_factory_returns_mock_in_test_mode(self):
        """Test that factory returns mock adapters in test mode."""
        os.environ["ADAPTER_MODE"] = "test"

        from src.adapters.factory import reset_adapters, get_adapter_mode, AdapterMode
        reset_adapters()

        mode = get_adapter_mode()
        assert mode == AdapterMode.TEST

    def test_factory_validates_production_config(self):
        """Test that production mode requires valid config."""
        from src.adapters.factory import validate_production_config

        errors = validate_production_config()
        # In test mode with no real creds, should have errors
        assert len(errors) > 0

    def test_development_mode_allows_startup(self):
        """Test that development mode allows startup without real creds."""
        os.environ["ADAPTER_MODE"] = "development"

        from src.adapters.factory import reset_adapters, validate_startup
        reset_adapters()

        # Should not raise
        validate_startup()


class TestIdempotencyManager:
    """Test idempotency key management."""

    def test_duplicate_detection(self):
        """Test that duplicate keys are detected."""
        from src.core.idempotency import IdempotencyManager

        mgr = IdempotencyManager()

        # First time should not be duplicate
        assert not mgr.is_duplicate("test_source", "test_action", "key-123")

        # Record it
        mgr.record("test_source", "test_action", "key-123")

        # Second time should be duplicate
        assert mgr.is_duplicate("test_source", "test_action", "key-123")

    def test_expiration_handling(self):
        """Test that expired keys are cleaned up."""
        from src.core.idempotency import IdempotencyManager

        mgr = IdempotencyManager()

        # Record with very short TTL
        mgr.record("test_source", "test_action", "expiring-key", ttl_hours=-1)

        # Should not be duplicate since it's already expired
        # (cleanup happens on check)
        assert not mgr.is_duplicate("test_source", "test_action", "expiring-key")


class TestWebhookSignatureVerification:
    """Test webhook signature verification."""

    def test_greenhouse_signature_verification(self, valid_webhook_signature, mock_greenhouse_webhook_payload):
        """Test Greenhouse HMAC signature verification."""
        import json
        from src.api.routes.webhooks import verify_greenhouse_signature

        secret = "test-webhook-secret"
        payload = json.dumps(mock_greenhouse_webhook_payload).encode("utf-8")
        signature = valid_webhook_signature(mock_greenhouse_webhook_payload, secret)

        assert verify_greenhouse_signature(payload, signature, secret)

    def test_greenhouse_rejects_invalid_signature(self, mock_greenhouse_webhook_payload):
        """Test that invalid signatures are rejected."""
        import json
        from src.api.routes.webhooks import verify_greenhouse_signature

        secret = "test-webhook-secret"
        payload = json.dumps(mock_greenhouse_webhook_payload).encode("utf-8")

        assert not verify_greenhouse_signature(payload, "sha256=invalid", secret)
        assert not verify_greenhouse_signature(payload, "", secret)
        assert not verify_greenhouse_signature(payload, "sha256=abc123", secret)


class TestSafetyValidation:
    """Test safety validation and blocked actions."""

    def test_ranking_detection(self):
        """Test that fit scores and rankings are detected."""
        from src.core.permissions import validate_no_ranking_or_scoring

        # Should pass - clean content
        assert validate_no_ranking_or_scoring("Jane is a strong candidate with experience in Python.")

        # Should fail - contains forbidden patterns
        assert not validate_no_ranking_or_scoring("Fit score: 85/100")
        assert not validate_no_ranking_or_scoring("Candidate ranking: #1")
        assert not validate_no_ranking_or_scoring("Recommendation: hire this candidate")
        assert not validate_no_ranking_or_scoring("This candidate should not hire")

    def test_blocked_actions(self):
        """Test that blocked actions raise PermissionDenied."""
        from src.core.permissions import check_permission, PermissionDenied
        from src.core.config import get_settings

        settings = get_settings()

        # These actions should be blocked
        blocked_actions = [
            "auto_reject_candidate",
            "auto_advance_candidate",
            "compute_fit_score",
            "make_hire_decision",
        ]

        for action in blocked_actions:
            if action in settings.safety.blocked_actions:
                with pytest.raises(PermissionDenied):
                    check_permission(action)


class TestEmailSafety:
    """Test email safety controls."""

    def test_email_requires_approval_by_default(self):
        """Test that emails are queued for approval by default."""
        from src.core.config import get_settings

        settings = get_settings()

        # Auto-send should be disabled by default
        assert not settings.email.auto_send_enabled or len(settings.email.auto_send_types) == 0
