"""
Admin API Routes
Endpoints for system administration, monitoring, and operations.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
import structlog

from ...core.auth import require_admin, User
from ...core.config import get_settings
from ...core.dlq import get_dlq
from ...core.reconciliation import run_reconciliation
from ...core.subscriptions import get_subscription_manager

logger = structlog.get_logger()
router = APIRouter()


# =============================================================================
# Health & Status
# =============================================================================

@router.get("/status")
async def system_status(
    current_user: User = Depends(require_admin),
):
    """Get overall system status and health."""
    settings = get_settings()
    dlq = get_dlq()
    sub_mgr = get_subscription_manager()
    
    return {
        "status": "operational",
        "kill_switches": {
            "global": settings.kill_switch_global,
            "jobs": settings.kill_switch_jobs,
            "candidates": settings.kill_switch_candidates,
        },
        "dlq": dlq.get_stats(),
        "subscriptions": sub_mgr.get_all(),
        "timestamp": datetime.utcnow().isoformat(),
    }


# =============================================================================
# Kill Switches
# =============================================================================

class KillSwitchUpdate(BaseModel):
    global_switch: Optional[bool] = None
    add_jobs: Optional[list[str]] = None
    remove_jobs: Optional[list[str]] = None
    add_candidates: Optional[list[str]] = None
    remove_candidates: Optional[list[str]] = None


@router.post("/kill-switch")
async def update_kill_switches(
    update: KillSwitchUpdate,
    current_user: User = Depends(require_admin),
):
    """
    Update kill switches.
    
    Note: Changes are logged but take effect on next restart.
    For immediate effect, use environment variables.
    """
    settings = get_settings()
    
    changes = []
    
    if update.global_switch is not None:
        old_value = settings.kill_switch_global
        # Note: Pydantic models are immutable by default, so we just log
        changes.append({
            "type": "global",
            "action": "enable" if update.global_switch else "disable",
            "previous": old_value,
        })
    
    if update.add_jobs:
        changes.append({
            "type": "jobs",
            "action": "add",
            "values": update.add_jobs,
        })
    
    if update.remove_jobs:
        changes.append({
            "type": "jobs",
            "action": "remove",
            "values": update.remove_jobs,
        })
    
    if update.add_candidates:
        changes.append({
            "type": "candidates",
            "action": "add",
            "values": update.add_candidates,
        })
    
    if update.remove_candidates:
        changes.append({
            "type": "candidates",
            "action": "remove",
            "values": update.remove_candidates,
        })
    
    logger.info(
        "kill_switch_update_requested",
        user=current_user.email,
        changes=changes,
    )
    
    return {
        "message": "Kill switch update logged. Restart required for full effect.",
        "changes": changes,
        "current_state": {
            "global": settings.kill_switch_global,
            "jobs": settings.kill_switch_jobs,
            "candidates": settings.kill_switch_candidates,
        },
    }


# =============================================================================
# Dead Letter Queue
# =============================================================================

@router.get("/dlq")
async def get_dlq_items(
    status: Optional[str] = None,
    limit: int = 50,
    current_user: User = Depends(require_admin),
):
    """Get DLQ items."""
    dlq = get_dlq()
    
    query = dlq.session.query(dlq.session.query.__self__.registry.mappers[0].class_)
    
    # This is a simplified version - in production, use proper SQLAlchemy queries
    return {
        "stats": dlq.get_stats(),
        "pending_count": len(dlq.get_pending_retries(limit=100)),
    }


@router.post("/dlq/{item_id}/retry")
async def retry_dlq_item(
    item_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_admin),
):
    """Manually retry a DLQ item."""
    dlq = get_dlq()
    
    # Mark as retrying
    dlq.mark_retrying(item_id)
    
    # TODO: Add actual retry logic
    
    logger.info(
        "dlq_manual_retry",
        item_id=item_id,
        user=current_user.email,
    )
    
    return {"status": "retry_queued", "item_id": item_id}


@router.post("/dlq/{item_id}/resolve")
async def resolve_dlq_item(
    item_id: str,
    current_user: User = Depends(require_admin),
):
    """Manually resolve a DLQ item (mark as handled)."""
    dlq = get_dlq()
    dlq.resolve(item_id, resolved_by=current_user.email)
    
    return {"status": "resolved", "item_id": item_id}


# =============================================================================
# Reconciliation
# =============================================================================

@router.post("/reconciliation/run")
async def trigger_reconciliation(
    auto_repair: bool = False,
    background_tasks: BackgroundTasks = None,
    current_user: User = Depends(require_admin),
):
    """
    Trigger a reconciliation run.
    
    Args:
        auto_repair: If true, attempt to auto-fix discrepancies
    """
    logger.info(
        "reconciliation_triggered",
        user=current_user.email,
        auto_repair=auto_repair,
    )
    
    if background_tasks:
        background_tasks.add_task(run_reconciliation, auto_repair)
        return {"status": "started", "auto_repair": auto_repair}
    else:
        # Run synchronously (for testing)
        result = await run_reconciliation(auto_repair)
        return result


# =============================================================================
# Subscriptions
# =============================================================================

@router.get("/subscriptions")
async def list_subscriptions(
    current_user: User = Depends(require_admin),
):
    """List all Graph subscriptions."""
    mgr = get_subscription_manager()
    return {"subscriptions": mgr.get_all()}


class CreateSubscriptionRequest(BaseModel):
    type: str  # "mail" or "calendar"
    notification_url: str


@router.post("/subscriptions")
async def create_subscription(
    request: CreateSubscriptionRequest,
    current_user: User = Depends(require_admin),
):
    """Create a new Graph subscription."""
    mgr = get_subscription_manager()
    
    if request.type == "mail":
        result = await mgr.create_mail_subscription(request.notification_url)
    elif request.type == "calendar":
        result = await mgr.create_calendar_subscription(request.notification_url)
    else:
        raise HTTPException(status_code=400, detail="Type must be 'mail' or 'calendar'")
    
    if result:
        return {"status": "created", "subscription": result}
    else:
        raise HTTPException(status_code=500, detail="Failed to create subscription")


@router.post("/subscriptions/renew")
async def renew_subscriptions(
    current_user: User = Depends(require_admin),
):
    """Manually trigger subscription renewal."""
    mgr = get_subscription_manager()
    results = await mgr.renew_expiring(hours_before=72)  # Renew all expiring in 3 days
    
    return {
        "renewed": len([r for r in results if r.get("renewed")]),
        "failed": len([r for r in results if not r.get("renewed")]),
        "details": results,
    }


@router.delete("/subscriptions/{subscription_id}")
async def delete_subscription(
    subscription_id: str,
    current_user: User = Depends(require_admin),
):
    """Delete a Graph subscription."""
    mgr = get_subscription_manager()
    success = await mgr.delete_subscription(subscription_id)
    
    if success:
        return {"status": "deleted", "subscription_id": subscription_id}
    else:
        raise HTTPException(status_code=500, detail="Failed to delete subscription")
