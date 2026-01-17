"""
Dead Letter Queue (DLQ) for Failed Webhooks
Stores failed webhook events for retry and investigation.
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4
import json
import structlog

from sqlalchemy import Column, String, DateTime, Text, Integer, Boolean
from sqlalchemy.orm import Session

from ..models.database import Base, get_session

logger = structlog.get_logger()


class FailedWebhook(Base):
    """
    Store failed webhook events for retry.
    
    Events are moved here when:
    - Handler raises an exception
    - External API call fails
    - Validation fails after signature check
    """
    __tablename__ = "failed_webhooks"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    source = Column(String(50), nullable=False, index=True)  # greenhouse, graph
    event_type = Column(String(100), nullable=False)
    payload = Column(Text, nullable=False)  # JSON string
    
    error_message = Column(Text, nullable=True)
    error_type = Column(String(100), nullable=True)
    
    # Retry tracking
    retry_count = Column(Integer, default=0)
    max_retries = Column(Integer, default=3)
    next_retry_at = Column(DateTime, nullable=True)
    
    # Status
    status = Column(String(20), default="pending")  # pending, retrying, failed, resolved
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(100), nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DeadLetterQueue:
    """
    Manager for the dead letter queue.
    
    Usage:
        dlq = DeadLetterQueue()
        
        # On failure
        dlq.enqueue("greenhouse", "application_updated", payload, error)
        
        # For retry processing
        for item in dlq.get_pending_retries():
            try:
                process(item)
                dlq.resolve(item.id)
            except Exception as e:
                dlq.mark_retry_failed(item.id, str(e))
    """
    
    def __init__(self, session: Optional[Session] = None):
        self._session = session
    
    @property
    def session(self) -> Session:
        if self._session is None:
            self._session = get_session()
        return self._session
    
    def enqueue(
        self,
        source: str,
        event_type: str,
        payload: dict,
        error: Exception,
        max_retries: int = 3,
    ) -> str:
        """
        Add a failed webhook to the DLQ.
        
        Returns the DLQ entry ID.
        """
        entry = FailedWebhook(
            source=source,
            event_type=event_type,
            payload=json.dumps(payload),
            error_message=str(error),
            error_type=type(error).__name__,
            max_retries=max_retries,
            next_retry_at=datetime.utcnow() + timedelta(minutes=5),  # First retry in 5 min
        )
        
        self.session.add(entry)
        self.session.commit()
        
        logger.warning(
            "dlq_enqueued",
            dlq_id=entry.id,
            source=source,
            event_type=event_type,
            error=str(error),
        )
        
        return entry.id
    
    def get_pending_retries(self, limit: int = 50) -> list[FailedWebhook]:
        """Get items ready for retry."""
        now = datetime.utcnow()
        
        return self.session.query(FailedWebhook).filter(
            FailedWebhook.status.in_(["pending", "retrying"]),
            FailedWebhook.next_retry_at <= now,
            FailedWebhook.retry_count < FailedWebhook.max_retries,
        ).limit(limit).all()
    
    def mark_retrying(self, dlq_id: str) -> None:
        """Mark an item as currently being retried."""
        entry = self.session.query(FailedWebhook).filter(
            FailedWebhook.id == dlq_id
        ).first()
        
        if entry:
            entry.status = "retrying"
            entry.retry_count += 1
            self.session.commit()
    
    def mark_retry_failed(
        self,
        dlq_id: str,
        error: str,
    ) -> None:
        """Mark a retry as failed and schedule next retry."""
        entry = self.session.query(FailedWebhook).filter(
            FailedWebhook.id == dlq_id
        ).first()
        
        if entry:
            entry.error_message = error
            entry.updated_at = datetime.utcnow()
            
            if entry.retry_count >= entry.max_retries:
                entry.status = "failed"
                logger.error(
                    "dlq_max_retries_exceeded",
                    dlq_id=dlq_id,
                    source=entry.source,
                    event_type=entry.event_type,
                )
            else:
                # Exponential backoff: 5min, 15min, 45min
                delay_minutes = 5 * (3 ** entry.retry_count)
                entry.next_retry_at = datetime.utcnow() + timedelta(minutes=delay_minutes)
                entry.status = "pending"
            
            self.session.commit()
    
    def resolve(
        self,
        dlq_id: str,
        resolved_by: str = "system",
    ) -> None:
        """Mark an item as successfully resolved."""
        entry = self.session.query(FailedWebhook).filter(
            FailedWebhook.id == dlq_id
        ).first()
        
        if entry:
            entry.status = "resolved"
            entry.resolved_at = datetime.utcnow()
            entry.resolved_by = resolved_by
            self.session.commit()
            
            logger.info(
                "dlq_resolved",
                dlq_id=dlq_id,
                source=entry.source,
                event_type=entry.event_type,
                retry_count=entry.retry_count,
            )
    
    def get_stats(self) -> dict:
        """Get DLQ statistics for monitoring."""
        from sqlalchemy import func
        
        stats = {}
        
        # Count by status
        status_counts = self.session.query(
            FailedWebhook.status,
            func.count(FailedWebhook.id)
        ).group_by(FailedWebhook.status).all()
        
        stats["by_status"] = dict(status_counts)
        
        # Count by source
        source_counts = self.session.query(
            FailedWebhook.source,
            func.count(FailedWebhook.id)
        ).filter(
            FailedWebhook.status != "resolved"
        ).group_by(FailedWebhook.source).all()
        
        stats["by_source"] = dict(source_counts)
        
        # Oldest pending
        oldest = self.session.query(FailedWebhook).filter(
            FailedWebhook.status == "pending"
        ).order_by(FailedWebhook.created_at).first()
        
        if oldest:
            stats["oldest_pending_age_hours"] = (
                datetime.utcnow() - oldest.created_at
            ).total_seconds() / 3600
        
        return stats
    
    def cleanup_resolved(self, older_than_days: int = 30) -> int:
        """Delete old resolved entries."""
        cutoff = datetime.utcnow() - timedelta(days=older_than_days)
        
        deleted = self.session.query(FailedWebhook).filter(
            FailedWebhook.status == "resolved",
            FailedWebhook.resolved_at < cutoff,
        ).delete()
        
        self.session.commit()
        
        logger.info("dlq_cleanup", deleted=deleted)
        return deleted


# Global instance
_dlq: Optional[DeadLetterQueue] = None


def get_dlq() -> DeadLetterQueue:
    """Get the global DLQ instance."""
    global _dlq
    if _dlq is None:
        _dlq = DeadLetterQueue()
    return _dlq
