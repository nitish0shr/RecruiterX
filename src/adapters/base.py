"""
Base Adapter Interface
Abstract base class for all external system adapters.
"""

from abc import ABC, abstractmethod
from typing import Any, Optional
import structlog

logger = structlog.get_logger()


class BaseAdapter(ABC):
    """
    Abstract base class for external system adapters.
    
    All adapters follow a consistent pattern:
    - Connection management
    - Error handling with retries
    - Audit logging integration
    """
    
    def __init__(self, config: Optional[dict] = None):
        self.config = config or {}
        self._connected = False
    
    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection to the external system."""
        pass
    
    @abstractmethod
    async def disconnect(self) -> None:
        """Close connection to the external system."""
        pass
    
    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the connection is healthy."""
        pass
    
    @property
    def is_connected(self) -> bool:
        return self._connected
    
    async def __aenter__(self):
        await self.connect()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.disconnect()


class MockAdapter(BaseAdapter):
    """
    Base class for mock adapters used in development/testing.
    
    Mock adapters simulate external systems without actual connections.
    """
    
    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        self._data_store: dict[str, Any] = {}
    
    async def connect(self) -> bool:
        self._connected = True
        logger.info(f"{self.__class__.__name__} connected (mock)")
        return True
    
    async def disconnect(self) -> None:
        self._connected = False
        logger.info(f"{self.__class__.__name__} disconnected (mock)")
    
    async def health_check(self) -> bool:
        return self._connected
