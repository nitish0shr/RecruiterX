"""
Authentication Middleware and Utilities
JWT-based authentication for the Recruiting Copilot.
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID
from fastapi import HTTPException, Depends, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import structlog
import hashlib
import hmac
import secrets

from ..core.config import get_settings

logger = structlog.get_logger()

# Security scheme
security = HTTPBearer(auto_error=False)


class User(BaseModel):
    """Authenticated user model."""
    id: UUID
    email: str
    name: str
    role: str  # admin, recruiter, hiring_manager, interviewer
    org_id: Optional[str] = None


class TokenPayload(BaseModel):
    """JWT token payload."""
    sub: str  # user_id
    email: str
    name: str
    role: str
    org_id: Optional[str] = None
    exp: datetime
    iat: datetime


class AuthService:
    """
    Simple JWT-like authentication service.
    
    For production, consider using a proper JWT library like python-jose
    or integrating with an identity provider (Auth0, Clerk, etc.).
    """
    
    def __init__(self):
        settings = get_settings()
        self.secret_key = settings.secret_key or secrets.token_urlsafe(32)
        self.token_expiry_hours = 24
        
        # In-memory user store (replace with database in production)
        self._users: dict[str, dict] = {}
        self._tokens: dict[str, TokenPayload] = {}
        
        # Create default admin user
        self._create_default_users()
    
    def _create_default_users(self):
        """Create default users for development."""
        default_users = [
            {
                "id": "00000000-0000-0000-0000-000000000001",
                "email": "admin@company.com",
                "password": "admin123",  # Hash in production!
                "name": "Admin User",
                "role": "admin",
            },
            {
                "id": "00000000-0000-0000-0000-000000000002",
                "email": "recruiter@company.com",
                "password": "recruiter123",
                "name": "Jane Recruiter",
                "role": "recruiter",
            },
        ]
        
        for user in default_users:
            self._users[user["email"]] = user
    
    def _hash_password(self, password: str) -> str:
        """Hash password with HMAC-SHA256."""
        return hmac.new(
            self.secret_key.encode(),
            password.encode(),
            hashlib.sha256
        ).hexdigest()
    
    def _generate_token(self, payload: TokenPayload) -> str:
        """Generate a simple token (for demo - use JWT in production)."""
        import base64
        import json
        
        token_data = payload.model_dump_json()
        signature = hmac.new(
            self.secret_key.encode(),
            token_data.encode(),
            hashlib.sha256
        ).hexdigest()
        
        token = base64.urlsafe_b64encode(
            f"{token_data}|{signature}".encode()
        ).decode()
        
        # Store token for validation
        self._tokens[token] = payload
        
        return token
    
    def _verify_token(self, token: str) -> Optional[TokenPayload]:
        """Verify and decode a token."""
        import base64
        import json
        
        try:
            decoded = base64.urlsafe_b64decode(token.encode()).decode()
            parts = decoded.rsplit("|", 1)
            if len(parts) != 2:
                return None
            
            token_data, signature = parts
            
            # Verify signature
            expected_sig = hmac.new(
                self.secret_key.encode(),
                token_data.encode(),
                hashlib.sha256
            ).hexdigest()
            
            if not hmac.compare_digest(signature, expected_sig):
                return None
            
            # Parse payload
            payload = TokenPayload.model_validate_json(token_data)
            
            # Check expiration
            if payload.exp < datetime.utcnow():
                return None
            
            return payload
            
        except Exception as e:
            logger.debug("token_verification_failed", error=str(e))
            return None
    
    def authenticate(self, email: str, password: str) -> Optional[str]:
        """
        Authenticate user and return access token.
        
        Returns None if authentication fails.
        """
        user = self._users.get(email)
        if not user:
            logger.warning("auth_failed_user_not_found", email=email)
            return None
        
        # Simple password check (use proper hashing in production)
        if user["password"] != password:
            logger.warning("auth_failed_wrong_password", email=email)
            return None
        
        # Create token payload
        now = datetime.utcnow()
        payload = TokenPayload(
            sub=user["id"],
            email=user["email"],
            name=user["name"],
            role=user["role"],
            org_id=user.get("org_id"),
            iat=now,
            exp=now + timedelta(hours=self.token_expiry_hours),
        )
        
        token = self._generate_token(payload)
        
        logger.info("user_authenticated", email=email, role=user["role"])
        
        return token
    
    def get_current_user(self, token: str) -> Optional[User]:
        """Get user from token."""
        payload = self._verify_token(token)
        if not payload:
            return None
        
        return User(
            id=UUID(payload.sub),
            email=payload.email,
            name=payload.name,
            role=payload.role,
            org_id=payload.org_id,
        )
    
    def create_user(
        self,
        email: str,
        password: str,
        name: str,
        role: str = "recruiter",
    ) -> Optional[User]:
        """Create a new user."""
        if email in self._users:
            return None
        
        user_id = str(UUID(int=len(self._users) + 100))
        
        self._users[email] = {
            "id": user_id,
            "email": email,
            "password": password,  # Hash in production!
            "name": name,
            "role": role,
        }
        
        return User(
            id=UUID(user_id),
            email=email,
            name=name,
            role=role,
        )


# Global auth service
_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    """Get the global auth service instance."""
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service


# FastAPI dependencies
async def get_current_user_optional(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> Optional[User]:
    """Get current user if authenticated, None otherwise."""
    if not credentials:
        return None
    
    auth = get_auth_service()
    return auth.get_current_user(credentials.credentials)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> User:
    """Get current user, raises 401 if not authenticated."""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    auth = get_auth_service()
    user = auth.get_current_user(credentials.credentials)
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return user


async def require_role(required_roles: list[str]):
    """Dependency factory for role-based access control."""
    async def check_role(user: User = Depends(get_current_user)) -> User:
        if user.role not in required_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' not authorized. Required: {required_roles}",
            )
        return user
    return check_role


# Convenience role checkers
async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Require admin role."""
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user


async def require_recruiter_or_admin(user: User = Depends(get_current_user)) -> User:
    """Require recruiter or admin role."""
    if user.role not in ("admin", "recruiter"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiter or admin access required",
        )
    return user
