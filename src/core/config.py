"""
Recruiting Copilot Configuration
Central configuration management with environment variable support.
"""

import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load environment variables
load_dotenv()


class ClaudeConfig(BaseModel):
    """Claude API configuration"""
    api_key: str = Field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    model: str = "claude-sonnet-4-20250514"
    max_tokens_default: int = 4096
    temperature: float = 0.7
    
    # Rate limiting
    max_retries: int = 3
    retry_base_delay: float = 1.0


class DatabaseConfig(BaseModel):
    """Database configuration"""
    url: str = Field(default_factory=lambda: os.getenv(
        "DATABASE_URL", 
        f"sqlite:///{Path(__file__).parent.parent.parent / 'recruiting.db'}"
    ))
    echo: bool = False  # SQL logging


class EmailConfig(BaseModel):
    """Email adapter configuration"""
    smtp_host: str = Field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = Field(default_factory=lambda: int(os.getenv("SMTP_PORT", "587")))
    smtp_user: str = Field(default_factory=lambda: os.getenv("SMTP_USER", ""))
    smtp_password: str = Field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    from_address: str = Field(default_factory=lambda: os.getenv("FROM_EMAIL", "recruiting@company.com"))
    
    # Safety: require approval by default
    auto_send_enabled: bool = False
    auto_send_types: list[str] = []  # Empty = none allowed


class SchedulingConfig(BaseModel):
    """Scheduling configuration"""
    default_interview_duration_minutes: int = 45
    buffer_between_interviews_minutes: int = 15
    working_hours_start: int = 9  # 9 AM
    working_hours_end: int = 18   # 6 PM
    timezone: str = "America/Chicago"


class SafetyConfig(BaseModel):
    """Safety and compliance settings"""
    # Hard blocks - these actions are NEVER allowed
    blocked_actions: list[str] = [
        "auto_reject_candidate",
        "auto_advance_candidate",
        "compute_fit_score",
        "rank_candidates",
        "make_hire_decision",
        "infer_protected_attributes",
    ]
    
    # Actions requiring human approval
    approval_required_actions: list[str] = [
        "send_candidate_email",
        "schedule_interview",
        "send_offer",
        "update_candidate_stage",
        "share_candidate_externally",
    ]
    
    # Actions that can proceed without approval
    auto_allowed_actions: list[str] = [
        "generate_draft",
        "summarize_notes",
        "create_interview_kit",
        "create_debrief_packet",
        "lookup_calendar",
        "parse_availability",
    ]


class ScoringConfig(BaseModel):
    """
    NOTE: We do NOT compute fit scores or rankings.
    This config is for interview feedback rubrics only.
    """
    rubric_scale: list[str] = ["strong_no", "no", "mixed", "yes", "strong_yes"]
    require_evidence_for_signal: bool = True


class Settings(BaseModel):
    """Main application settings"""
    app_name: str = "Recruiting Copilot"
    debug: bool = Field(default_factory=lambda: os.getenv("DEBUG", "false").lower() == "true")
    
    # Authentication
    secret_key: str = Field(default_factory=lambda: os.getenv("SECRET_KEY", "change-me-in-production"))
    
    # Greenhouse ATS (supports both Basic Auth and OAuth)
    greenhouse_api_key: str = Field(default_factory=lambda: os.getenv("GREENHOUSE_API_KEY", ""))
    greenhouse_user_id: Optional[str] = Field(default_factory=lambda: os.getenv("GREENHOUSE_USER_ID"))
    # OAuth credentials (Harvest V3)
    greenhouse_client_id: str = Field(default_factory=lambda: os.getenv("GREENHOUSE_CLIENT_ID", ""))
    greenhouse_client_secret: str = Field(default_factory=lambda: os.getenv("GREENHOUSE_CLIENT_SECRET", ""))
    
    # Google Calendar
    google_service_account_file: Optional[str] = Field(default_factory=lambda: os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE"))
    google_client_id: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    google_refresh_token: str = Field(default_factory=lambda: os.getenv("GOOGLE_REFRESH_TOKEN", ""))
    
    # Microsoft Graph (Azure AD)
    azure_tenant_id: str = Field(default_factory=lambda: os.getenv("AZURE_TENANT_ID", ""))
    azure_client_id: str = Field(default_factory=lambda: os.getenv("AZURE_CLIENT_ID", ""))
    azure_client_secret: str = Field(default_factory=lambda: os.getenv("AZURE_CLIENT_SECRET", ""))
    graph_user_email: str = Field(default_factory=lambda: os.getenv("GRAPH_USER_EMAIL", ""))
    
    # Greenhouse Webhook
    greenhouse_webhook_secret: str = Field(default_factory=lambda: os.getenv("GREENHOUSE_WEBHOOK_SECRET", ""))
    
    # Kill Switches
    kill_switch_global: bool = Field(default_factory=lambda: os.getenv("KILL_SWITCH_GLOBAL", "false").lower() == "true")
    kill_switch_jobs: list[str] = Field(default_factory=lambda: os.getenv("KILL_SWITCH_JOBS", "").split(",") if os.getenv("KILL_SWITCH_JOBS") else [])
    kill_switch_candidates: list[str] = Field(default_factory=lambda: os.getenv("KILL_SWITCH_CANDIDATES", "").split(",") if os.getenv("KILL_SWITCH_CANDIDATES") else [])
    
    # Sub-configurations
    claude: ClaudeConfig = Field(default_factory=ClaudeConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    email: EmailConfig = Field(default_factory=EmailConfig)
    scheduling: SchedulingConfig = Field(default_factory=SchedulingConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    scoring: ScoringConfig = Field(default_factory=ScoringConfig)
    
    # Paths
    raw_data_dir: Path = Path("raw_data")
    outbox_dir: Path = Path("outbox")
    templates_dir: Path = Path("templates")
    
    @property
    def database_url(self) -> str:
        """Get database URL for Alembic compatibility."""
        return self.database.url


# Global settings instance
settings = Settings()


def get_settings() -> Settings:
    """Get the global settings instance."""
    return settings
