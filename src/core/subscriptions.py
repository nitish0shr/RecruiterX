"""
Subscription Manager
Handles Microsoft Graph subscription lifecycle (create, renew, delete).
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4
import asyncio
import structlog

from sqlalchemy import Column, String, DateTime, Text
from sqlalchemy.orm import Session

from ..models.database import Base, get_session
from ..adapters.msgraph import get_msgraph_adapter
from ..core.config import get_settings

logger = structlog.get_logger()


class GraphSubscription(Base):
    """
    Track active Graph subscriptions for auto-renewal.
    """
    __tablename__ = "graph_subscriptions"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    subscription_id = Column(String(255), nullable=False, unique=True, index=True)
    resource = Column(String(255), nullable=False)
    change_types = Column(String(100), nullable=False)
    notification_url = Column(String(500), nullable=False)
    client_state = Column(String(255), nullable=True)
    
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    renewed_at = Column(DateTime, nullable=True)


class SubscriptionManager:
    """
    Manages Microsoft Graph subscriptions with auto-renewal.
    
    Graph subscriptions expire after 3 days (mail) or 3 days (calendar).
    This manager tracks subscriptions and renews them before expiry.
    """
    
    def __init__(self, session: Optional[Session] = None):
        self._session = session
        self.settings = get_settings()
        self.graph = get_msgraph_adapter()
    
    @property
    def session(self) -> Session:
        if self._session is None:
            self._session = get_session()
        return self._session
    
    async def create_mail_subscription(
        self,
        notification_url: str,
    ) -> Optional[dict]:
        """
        Create a subscription for inbox messages.
        """
        user_email = self.settings.graph_user_email
        resource = f"/users/{user_email}/mailFolders/inbox/messages"
        client_state = str(uuid4())
        
        result = await self.graph.create_subscription(
            resource=resource,
            change_types=["created"],
            notification_url=notification_url,
            client_state=client_state,
        )
        
        if result:
            # Store for renewal
            sub = GraphSubscription(
                subscription_id=result["id"],
                resource=resource,
                change_types="created",
                notification_url=notification_url,
                client_state=client_state,
                expires_at=datetime.fromisoformat(
                    result["expiration"].replace("Z", "+00:00")
                ).replace(tzinfo=None),
            )
            self.session.add(sub)
            self.session.commit()
            
            logger.info(
                "mail_subscription_created",
                subscription_id=result["id"],
                expires_at=result["expiration"],
            )
        
        return result
    
    async def create_calendar_subscription(
        self,
        notification_url: str,
    ) -> Optional[dict]:
        """
        Create a subscription for calendar events.
        """
        user_email = self.settings.graph_user_email
        resource = f"/users/{user_email}/events"
        client_state = str(uuid4())
        
        result = await self.graph.create_subscription(
            resource=resource,
            change_types=["created", "updated", "deleted"],
            notification_url=notification_url,
            client_state=client_state,
        )
        
        if result:
            sub = GraphSubscription(
                subscription_id=result["id"],
                resource=resource,
                change_types="created,updated,deleted",
                notification_url=notification_url,
                client_state=client_state,
                expires_at=datetime.fromisoformat(
                    result["expiration"].replace("Z", "+00:00")
                ).replace(tzinfo=None),
            )
            self.session.add(sub)
            self.session.commit()
            
            logger.info(
                "calendar_subscription_created",
                subscription_id=result["id"],
                expires_at=result["expiration"],
            )
        
        return result
    
    async def renew_expiring(self, hours_before: int = 12) -> list[dict]:
        """
        Renew subscriptions that will expire soon.
        
        Should be called periodically (e.g., every 6 hours).
        """
        cutoff = datetime.utcnow() + timedelta(hours=hours_before)
        
        expiring = self.session.query(GraphSubscription).filter(
            GraphSubscription.expires_at <= cutoff,
        ).all()
        
        results = []
        
        for sub in expiring:
            result = await self.graph.renew_subscription(sub.subscription_id)
            
            if result:
                sub.expires_at = datetime.fromisoformat(
                    result["expiration"].replace("Z", "+00:00")
                ).replace(tzinfo=None)
                sub.renewed_at = datetime.utcnow()
                self.session.commit()
                
                results.append({
                    "subscription_id": sub.subscription_id,
                    "resource": sub.resource,
                    "renewed": True,
                    "new_expiration": result["expiration"],
                })
                
                logger.info(
                    "subscription_renewed",
                    subscription_id=sub.subscription_id,
                    new_expiration=result["expiration"],
                )
            else:
                # Renewal failed - subscription may have been deleted
                logger.error(
                    "subscription_renewal_failed",
                    subscription_id=sub.subscription_id,
                )
                
                results.append({
                    "subscription_id": sub.subscription_id,
                    "resource": sub.resource,
                    "renewed": False,
                    "error": "Renewal failed",
                })
                
                # Remove from tracking
                self.session.delete(sub)
                self.session.commit()
        
        return results
    
    async def delete_subscription(self, subscription_id: str) -> bool:
        """Delete a subscription."""
        success = await self.graph.delete_subscription(subscription_id)
        
        if success:
            sub = self.session.query(GraphSubscription).filter(
                GraphSubscription.subscription_id == subscription_id
            ).first()
            
            if sub:
                self.session.delete(sub)
                self.session.commit()
        
        return success
    
    def get_all(self) -> list[dict]:
        """Get all tracked subscriptions."""
        subs = self.session.query(GraphSubscription).all()
        
        return [
            {
                "subscription_id": s.subscription_id,
                "resource": s.resource,
                "expires_at": s.expires_at.isoformat(),
                "hours_until_expiry": (s.expires_at - datetime.utcnow()).total_seconds() / 3600,
            }
            for s in subs
        ]


class SubscriptionRenewalScheduler:
    """
    Runs periodic subscription renewal.
    """
    
    def __init__(self, interval_hours: int = 6):
        self.interval_hours = interval_hours
        self.manager = SubscriptionManager()
        self._running = False
    
    async def start(self):
        """Start the renewal loop."""
        self._running = True
        
        logger.info(
            "subscription_renewal_scheduler_started",
            interval_hours=self.interval_hours,
        )
        
        while self._running:
            try:
                results = await self.manager.renew_expiring()
                if results:
                    logger.info(
                        "subscription_renewal_batch",
                        count=len(results),
                        renewed=sum(1 for r in results if r.get("renewed")),
                    )
            except Exception as e:
                logger.error("subscription_renewal_error", error=str(e))
            
            await asyncio.sleep(self.interval_hours * 3600)
    
    def stop(self):
        """Stop the scheduler."""
        self._running = False
        logger.info("subscription_renewal_scheduler_stopped")


# Global instance
_subscription_manager: Optional[SubscriptionManager] = None


def get_subscription_manager() -> SubscriptionManager:
    """Get the global subscription manager instance."""
    global _subscription_manager
    if _subscription_manager is None:
        _subscription_manager = SubscriptionManager()
    return _subscription_manager
