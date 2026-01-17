"""
Auth API Routes
Login, logout, and user management endpoints.
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
import structlog

from ...core.auth import (
    get_auth_service,
    get_current_user,
    require_admin,
    User,
)

logger = structlog.get_logger()
router = APIRouter()


class LoginRequest(BaseModel):
    """Login request body."""
    email: str
    password: str


class LoginResponse(BaseModel):
    """Login response."""
    access_token: str
    token_type: str = "bearer"
    user: dict


class CreateUserRequest(BaseModel):
    """Create user request."""
    email: str
    password: str
    name: str
    role: str = "recruiter"


@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest):
    """
    Authenticate user and return access token.
    """
    auth = get_auth_service()
    token = auth.authenticate(request.email, request.password)
    
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )
    
    user = auth.get_current_user(token)
    
    return LoginResponse(
        access_token=token,
        user={
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
            "role": user.role,
        },
    )


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)):
    """
    Get current authenticated user.
    """
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "role": user.role,
    }


@router.post("/users", dependencies=[Depends(require_admin)])
async def create_user(request: CreateUserRequest):
    """
    Create a new user (admin only).
    """
    auth = get_auth_service()
    user = auth.create_user(
        email=request.email,
        password=request.password,
        name=request.name,
        role=request.role,
    )
    
    if not user:
        raise HTTPException(
            status_code=400,
            detail="User with this email already exists",
        )
    
    return {
        "status": "success",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
            "role": user.role,
        },
    }
