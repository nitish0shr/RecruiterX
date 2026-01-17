"""
Idempotency Key Management
Prevents duplicate actions from webhook retries or system replays.
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4
import structlog

from sqlalchemy import Column, String, DateTime, Text, Boolean
from sqlalchemy.orm import Session

from ..models.database import Base, get_session

logger = structlog.get_logger()


class IdempotencyKey(Base):
    """
    Store processed idempotency keys to prevent duplicate actions.
    
    Keys are composed of:
    - source (e.g., "greenhouse_webhook", "graph_notification")
    - action (e.g., "send_email", "create_event")
    - key (unique identifier, e.g., webhook_id or message_id)
    """
    __tablename__ = "idempotency_keys"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    source = Column(String(50), nullable=False, index=True)
    action = Column(String(100), nullable=False, index=True)
    key = Column(String(255), nullable=False, index=True)
    
    # Result of the action
    processed_at = Column(DateTime, default=datetime.utcnow)
    success = Column(Boolean, default=True)
    result = Column(Text, nullable=True)  # JSON string of result
    
    # Expiration (for cleanup)
    expires_at = Column(DateTime, nullable=True)


class IdempotencyManager:
    """
    Manager for checking and recording idempotency keys.
    
    Usage:
        mgr = IdempotencyManager()
        
        if mgr.is_duplicate("greenhouse_webhook", "schedule_interview", webhook_id):
            return  # Already processed
        
        # Do the work...
        
        mgr.record("greenhouse_webhook", "schedule_interview", webhook_id, success=True)
    """
    
    def __init__(self, session: Optional[Session] = None):
        self._session = session
    
    @property
    def session(self) -> Session:
        if self._session is None:
            self._session = get_session()
        return self._session
    
    def _make_composite_key(self, source: str, action: str, key: str) -> str:
        """Create a composite key for lookups."""
        return f"{source}:{action}:{key}"
    
    def is_duplicate(
        self,
        source: str,
        action: str,
        key: str,
    ) -> bool:
        """
        Check if this action has already been processed.
        
        Returns True if the key exists and hasn't expired.
        """
        existing = self.session.query(IdempotencyKey).filter(
            IdempotencyKey.source == source,
            IdempotencyKey.action == action,
            IdempotencyKey.key == key,
        ).first()
        
        if existing:
            # Check expiration
            if existing.expires_at and existing.expires_at < datetime.utcnow():
                # Expired, delete and allow retry
                self.session.delete(existing)
                self.session.commit()
                return False
            
            logger.info(
                "idempotency_duplicate_detected",
                source=source,
                action=action,
                key=key,
                processed_at=existing.processed_at.isoformat(),
            )
            return True
        
        return False
    
    def record(
        self,
        source: str,
        action: str,
        key: str,
        success: bool = True,
        result: Optional[str] = None,
        ttl_hours: int = 72,  # Keep for 3 days by default
    ) -> None:
        """
        Record that an action was processed.
        
        Args:
            source: Source system (e.g., "greenhouse_webhook")
            action: Action type (e.g., "schedule_interview")
            key: Unique key for this action
            success: Whether the action succeeded
            result: Optional JSON string of result data
            ttl_hours: Hours to keep the key before expiration
        """
        entry = IdempotencyKey(
            source=source,
            action=action,
            key=key,
            success=success,
            result=result,
            expires_at=datetime.utcnow() + timedelta(hours=ttl_hours),
        )
        
        self.session.add(entry)
        self.session.commit()
        
        logger.info(
            "idempotency_key_recorded",
            source=source,
            action=action,
            key=key,
            success=success,
        )
    
    def get_result(
        self,
        source: str,
        action: str,
        key: str,
    ) -> Optional[dict]:
        """
        Get the result of a previously processed action.
        
        Useful for returning cached results on duplicate requests.
        """
        existing = self.session.query(IdempotencyKey).filter(
            IdempotencyKey.source == source,
            IdempotencyKey.action == action,
            IdempotencyKey.key == key,
        ).first()
        
        if existing and existing.result:
            import json
            try:
                return json.loads(existing.result)
            except:
                return None
        
        return None
    
    def cleanup_expired(self) -> int:
        """
        Delete expired idempotency keys.
        
        Should be called periodically (e.g., daily cron).
        Returns number of keys deleted.
        """
        now = datetime.utcnow()
        deleted = self.session.query(IdempotencyKey).filter(
            IdempotencyKey.expires_at < now,
        ).delete()
        
        self.session.commit()
        
        logger.info("idempotency_keys_cleaned", deleted=deleted)
        return deleted


# Global instance
_idempotency_manager: Optional[IdempotencyManager] = None


def get_idempotency_manager() -> IdempotencyManager:
    """Get the global idempotency manager instance."""
    global _idempotency_manager
    if _idempotency_manager is None:
        _idempotency_manager = IdempotencyManager()
    return _idempotency_manager
