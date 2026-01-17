"""
Webhook Handlers
Endpoints for receiving webhooks from Greenhouse and Microsoft Graph.
"""

import hashlib
import hmac
from datetime import datetime
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response, BackgroundTasks
from pydantic import BaseModel
import structlog

from ...core.config import get_settings
from ...core.audit import get_audit_logger, AuditAction
from ...adapters.factory import get_email_adapter

logger = structlog.get_logger()
router = APIRouter()


# =============================================================================
# Greenhouse Webhook Handler
# =============================================================================

class GreenhouseWebhookPayload(BaseModel):
    """Greenhouse webhook payload structure."""
    action: str
    payload: dict


def verify_greenhouse_signature(
    payload: bytes,
    signature: str,
    secret: str,
) -> bool:
    """
    Verify Greenhouse webhook signature using HMAC-SHA256.
    
    Greenhouse sends signature in header: Signature
    Format: sha256=<hex_digest>
    """
    if not signature or not secret:
        return False
    
    # Extract hex from "sha256=..." format
    if signature.startswith("sha256="):
        signature = signature[7:]
    
    expected = hmac.new(
        secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()
    
    return hmac.compare_digest(signature.lower(), expected.lower())


@router.post("/greenhouse")
async def greenhouse_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    Receive and process Greenhouse webhooks.
    
    Validates HMAC signature before processing.
    Currently handles:
    - application_updated
    - candidate_stage_change
    - interview_scheduled
    - offer_created
    """
    settings = get_settings()
    audit = get_audit_logger()
    
    # Get raw body for signature verification
    body = await request.body()
    signature = request.headers.get("Signature", "")
    
    # Verify signature
    if not verify_greenhouse_signature(
        payload=body,
        signature=signature,
        secret=settings.greenhouse_webhook_secret,
    ):
        logger.warning(
            "greenhouse_webhook_invalid_signature",
            signature=signature[:20] + "..." if signature else "missing",
        )
        raise HTTPException(status_code=401, detail="Invalid signature")
    
    # Parse payload
    try:
        data = await request.json()
    except Exception as e:
        logger.error("greenhouse_webhook_parse_error", error=str(e))
        raise HTTPException(status_code=400, detail="Invalid JSON")
    
    action = data.get("action", "unknown")
    payload = data.get("payload", {})
    
    # Extract key identifiers
    application = payload.get("application", {})
    candidate = payload.get("candidate", {})
    job = payload.get("job", {})
    
    webhook_id = str(uuid4())
    
    # Log receipt
    logger.info(
        "greenhouse_webhook_received",
        webhook_id=webhook_id,
        action=action,
        application_id=application.get("id"),
        candidate_id=candidate.get("id"),
        job_id=job.get("id"),
    )
    
    # Audit log
    await audit.log(
        action=AuditAction.WEBHOOK_RECEIVED,
        actor_id=None,
        actor_type="system",
        target_type="webhook",
        target_id=webhook_id,
        details={
            "source": "greenhouse",
            "action": action,
            "application_id": application.get("id"),
            "candidate_id": candidate.get("id"),
        },
    )
    
    # Check kill switches
    if settings.kill_switch_global:
        logger.warning("greenhouse_webhook_blocked_global_kill_switch")
        return {"status": "blocked", "reason": "global_kill_switch"}
    
    job_id = str(job.get("id", ""))
    if job_id in settings.kill_switch_jobs:
        logger.warning("greenhouse_webhook_blocked_job_kill_switch", job_id=job_id)
        return {"status": "blocked", "reason": "job_kill_switch", "job_id": job_id}
    
    candidate_id = str(candidate.get("id", ""))
    if candidate_id in settings.kill_switch_candidates:
        logger.warning("greenhouse_webhook_blocked_candidate_kill_switch", candidate_id=candidate_id)
        return {"status": "blocked", "reason": "candidate_kill_switch", "candidate_id": candidate_id}
    
    # Route to handler based on action
    handler = GREENHOUSE_HANDLERS.get(action)
    if handler:
        # Process in background to return quickly
        background_tasks.add_task(handler, webhook_id, payload)
        return {"status": "accepted", "webhook_id": webhook_id}
    else:
        logger.info("greenhouse_webhook_unhandled_action", action=action)
        return {"status": "ignored", "reason": f"unhandled action: {action}"}


# =============================================================================
# Greenhouse Event Handlers
# =============================================================================

async def handle_application_updated(webhook_id: str, payload: dict):
    """Handle application update (stage change, etc.)."""
    from ...core.orchestrator import get_orchestrator
    
    application = payload.get("application", {})
    candidate = payload.get("candidate", {})
    job = payload.get("job", {})
    current_stage = application.get("current_stage", {})
    
    logger.info(
        "greenhouse_application_updated",
        webhook_id=webhook_id,
        application_id=application.get("id"),
        stage=current_stage.get("name"),
    )
    
    # Invoke orchestrator
    orchestrator = get_orchestrator()
    try:
        await orchestrator.handle_application_created(
            webhook_id=webhook_id,
            application=application,
            candidate=candidate,
            job=job,
        )
    except Exception as e:
        logger.error("orchestrator_application_error", error=str(e))


async def handle_candidate_stage_change(webhook_id: str, payload: dict):
    """Handle candidate moving to a new stage."""
    from ...core.orchestrator import get_orchestrator
    
    application = payload.get("application", {})
    candidate = payload.get("candidate", {})
    job = payload.get("job", {})
    new_stage = application.get("current_stage", {}).get("name")
    
    logger.info(
        "greenhouse_candidate_stage_change",
        webhook_id=webhook_id,
        candidate_id=candidate.get("id"),
        new_stage=new_stage,
    )
    
    # Invoke orchestrator for stage-based routing
    orchestrator = get_orchestrator()
    try:
        await orchestrator.handle_stage_change(
            webhook_id=webhook_id,
            application=application,
            candidate=candidate,
            job=job,
            new_stage=new_stage or "unknown",
        )
    except Exception as e:
        logger.error("orchestrator_stage_change_error", error=str(e))


async def handle_interview_scheduled(webhook_id: str, payload: dict):
    """Handle interview scheduled event."""
    interview = payload.get("scheduled_interview", {})
    application = payload.get("application", {})
    
    logger.info(
        "greenhouse_interview_scheduled",
        webhook_id=webhook_id,
        interview_id=interview.get("id"),
        application_id=application.get("id"),
        start=interview.get("start"),
    )
    
    # This is typically triggered BY us (when we write back to GH)
    # So we may not need to act on it, just log for reconciliation


async def handle_offer_created(webhook_id: str, payload: dict):
    """Handle offer created in Greenhouse."""
    offer = payload.get("offer", {})
    application = payload.get("application", {})
    
    logger.info(
        "greenhouse_offer_created",
        webhook_id=webhook_id,
        offer_id=offer.get("id"),
        application_id=application.get("id"),
    )
    
    # TODO: Trigger offer email drafting


# Handler mapping
GREENHOUSE_HANDLERS = {
    "application_updated": handle_application_updated,
    "candidate_stage_changed": handle_candidate_stage_change,
    "interview_scheduled": handle_interview_scheduled,
    "offer_created": handle_offer_created,
}


# =============================================================================
# Microsoft Graph Webhook Handler
# =============================================================================

@router.post("/graph")
async def graph_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    Receive Microsoft Graph subscription notifications.
    
    Handles:
    - Validation token (on subscription creation)
    - Change notifications (mail, calendar)
    """
    settings = get_settings()
    
    # Check for validation token (subscription setup)
    validation_token = request.query_params.get("validationToken")
    if validation_token:
        logger.info("graph_webhook_validation")
        return Response(
            content=validation_token,
            media_type="text/plain",
        )
    
    # Parse notification
    try:
        data = await request.json()
    except Exception as e:
        logger.error("graph_webhook_parse_error", error=str(e))
        raise HTTPException(status_code=400, detail="Invalid JSON")
    
    notifications = data.get("value", [])
    
    for notification in notifications:
        # Verify clientState
        client_state = notification.get("clientState")
        # TODO: Validate against stored subscription clientState
        
        change_type = notification.get("changeType")
        resource = notification.get("resource")
        resource_data = notification.get("resourceData", {})
        
        logger.info(
            "graph_webhook_notification",
            change_type=change_type,
            resource=resource,
            resource_id=resource_data.get("id"),
        )
        
        # Route to appropriate handler
        if "/messages" in resource:
            background_tasks.add_task(
                handle_graph_mail_notification,
                change_type,
                resource_data,
            )
        elif "/events" in resource:
            background_tasks.add_task(
                handle_graph_calendar_notification,
                change_type,
                resource_data,
            )
    
    # Must return 202 Accepted quickly
    return Response(status_code=202)


async def handle_graph_mail_notification(change_type: str, resource_data: dict):
    """Handle new mail notification."""
    from ...core.orchestrator import get_orchestrator
    from ...adapters.factory import get_adapter_mode, AdapterMode

    message_id = resource_data.get("id")

    logger.info(
        "graph_mail_notification",
        change_type=change_type,
        message_id=message_id,
    )

    # In production mode, fetch full message from Graph
    mode = get_adapter_mode()
    if mode != AdapterMode.PRODUCTION:
        logger.info("graph_mail_notification_skipped", reason="not_production_mode")
        return

    # Import the real Graph adapter for production
    from ...adapters.msgraph import get_msgraph_adapter
    graph = get_msgraph_adapter()

    try:
        messages = await graph.get_inbox_messages(limit=10)
        message = next((m for m in messages if m.get('id') == message_id), None)

        if message:
            orchestrator = get_orchestrator()
            await orchestrator.handle_inbox_message(message)
    except Exception as e:
        logger.error("graph_mail_handler_error", error=str(e))


async def handle_graph_calendar_notification(change_type: str, resource_data: dict):
    """Handle calendar event change notification."""
    event_id = resource_data.get("id")
    
    logger.info(
        "graph_calendar_notification",
        change_type=change_type,
        event_id=event_id,
    )
    
    # TODO: Detect manual changes to interviews
    # TODO: Trigger reconciliation if needed
