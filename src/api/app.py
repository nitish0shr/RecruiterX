"""
FastAPI Application
Main entry point for the Recruiting Copilot API.

PRODUCTION SAFETY:
- Validates all required credentials at startup
- Refuses to start in production mode with mock adapters
- Set ADAPTER_MODE=development for local development with mocks
"""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import structlog

from ..core.config import get_settings
from ..models.database import init_db
from ..adapters.factory import validate_startup, get_adapter_mode, AdapterMode
from .routes import requisitions, candidates, workflows, approvals, interviews, offers, ui, auth, webhooks, admin

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle management."""
    # Startup
    logger.info("starting_recruiting_copilot")

    # CRITICAL: Validate production configuration
    # This will raise an error if running in production mode without real credentials
    mode = get_adapter_mode()
    logger.info("adapter_mode_detected", mode=mode.value)
    validate_startup()

    init_db()
    logger.info("database_initialized")

    # Log adapter status
    if mode == AdapterMode.PRODUCTION:
        logger.info(
            "production_mode_active",
            integrations=["Greenhouse", "Microsoft Graph", "Claude API"],
            warning="All operations are LIVE",
        )
    else:
        logger.warning(
            "development_mode_active",
            warning="Using MOCK adapters - NOT for production use",
        )

    yield
    # Shutdown
    logger.info("shutting_down_recruiting_copilot")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    
    app = FastAPI(
        title="Recruiting Copilot",
        description="""
        Full-cycle recruiting automation platform.
        
        Automates operational recruiting tasks while keeping all 
        candidate-impacting decisions human-owned.
        
        ## Key Features
        - JD and interview plan generation
        - Outreach sequence building
        - Approval-gated communications
        - Scheduling coordination
        - Interview kit and debrief packet generation
        
        ## Safety
        - No auto-reject or auto-advance
        - All emails require approval
        - Complete audit logging
        """,
        version="0.1.0",
        lifespan=lifespan,
    )
    
    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # Configure for production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # Static files
    app.mount("/static", StaticFiles(directory="src/static"), name="static")
    
    # API routers
    app.include_router(requisitions.router, prefix="/api/requisitions", tags=["Requisitions"])
    app.include_router(candidates.router, prefix="/api/candidates", tags=["Candidates"])
    app.include_router(workflows.router, prefix="/api/workflows", tags=["Workflows"])
    app.include_router(approvals.router, prefix="/api/approvals", tags=["Approvals"])
    app.include_router(interviews.router, prefix="/api/interviews", tags=["Interview Support"])
    app.include_router(offers.router, prefix="/api/offers", tags=["Offers & Analytics"])
    app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
    app.include_router(webhooks.router, prefix="/webhooks", tags=["Webhooks"])
    app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])
    
    # Web UI routes
    app.include_router(ui.router, tags=["Web UI"])
    
    @app.get("/health")
    async def health():
        """
        Health check endpoint.

        Returns adapter mode and integration status.
        """
        mode = get_adapter_mode()
        return {
            "status": "healthy",
            "adapter_mode": mode.value,
            "production_ready": mode == AdapterMode.PRODUCTION,
            "integrations": {
                "ats": "Greenhouse" if mode == AdapterMode.PRODUCTION else "Mock",
                "calendar": "Microsoft Graph" if mode == AdapterMode.PRODUCTION else "Mock",
                "email": "Microsoft Graph" if mode == AdapterMode.PRODUCTION else "Mock",
                "llm": "Claude API",
            },
        }

    @app.get("/health/deep")
    async def health_deep():
        """
        Deep health check - tests actual connectivity to integrations.

        Use this for monitoring/alerting.
        """
        from datetime import datetime

        mode = get_adapter_mode()
        checks = {
            "timestamp": datetime.utcnow().isoformat(),
            "adapter_mode": mode.value,
            "checks": {},
        }

        # Only test real connections in production mode
        if mode == AdapterMode.PRODUCTION:
            # Test Greenhouse
            try:
                from ..adapters.factory import get_ats_adapter
                ats = get_ats_adapter()
                await ats.connect()
                checks["checks"]["greenhouse"] = {"status": "ok"}
            except Exception as e:
                checks["checks"]["greenhouse"] = {"status": "error", "message": str(e)}

            # Test Microsoft Graph
            try:
                from ..adapters.factory import get_calendar_adapter
                cal = get_calendar_adapter()
                await cal.connect()
                checks["checks"]["msgraph"] = {"status": "ok"}
            except Exception as e:
                checks["checks"]["msgraph"] = {"status": "error", "message": str(e)}
        else:
            checks["checks"]["note"] = "Deep checks skipped in development mode"

        # Overall status
        all_ok = all(
            c.get("status") == "ok"
            for c in checks["checks"].values()
            if isinstance(c, dict) and "status" in c
        )
        checks["status"] = "healthy" if all_ok else "degraded"

        return checks

    return app


app = create_app()

