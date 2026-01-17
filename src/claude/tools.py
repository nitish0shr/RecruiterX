"""
Tool Definitions for Claude
These tools allow Claude to interact with external systems (ATS, calendar, email).
All tools are designed with safety in mind - they queue actions for approval rather
than executing immediately.
"""

from typing import Any

# Tool definitions following Claude's tool use schema
RECRUITING_TOOLS = [
    # Candidate lookup
    {
        "name": "lookup_candidate",
        "description": "Retrieve a candidate's profile and current status from the ATS. Returns structured candidate data including resume text, current stage, and interview history.",
        "input_schema": {
            "type": "object",
            "properties": {
                "candidate_id": {
                    "type": "string",
                    "description": "The unique identifier of the candidate"
                },
                "include_resume": {
                    "type": "boolean",
                    "description": "Whether to include the full resume text",
                    "default": True
                },
                "include_interview_history": {
                    "type": "boolean",
                    "description": "Whether to include past interview notes",
                    "default": False
                }
            },
            "required": ["candidate_id"]
        }
    },
    
    # Requisition lookup
    {
        "name": "lookup_requisition",
        "description": "Retrieve details about a job requisition including requirements, interview plan, and current pipeline status.",
        "input_schema": {
            "type": "object",
            "properties": {
                "requisition_id": {
                    "type": "string",
                    "description": "The unique identifier of the requisition"
                },
                "include_pipeline_stats": {
                    "type": "boolean",
                    "description": "Whether to include candidate pipeline statistics",
                    "default": False
                }
            },
            "required": ["requisition_id"]
        }
    },
    
    # Calendar availability
    {
        "name": "check_calendar_availability",
        "description": "Check the availability of one or more interviewers for scheduling. Returns available time slots within the specified date range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "interviewer_emails": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of interviewer email addresses"
                },
                "start_date": {
                    "type": "string",
                    "description": "Start of date range (ISO 8601 format)"
                },
                "end_date": {
                    "type": "string",
                    "description": "End of date range (ISO 8601 format)"
                },
                "duration_minutes": {
                    "type": "integer",
                    "description": "Required meeting duration in minutes",
                    "default": 45
                },
                "timezone": {
                    "type": "string",
                    "description": "Timezone for the slots",
                    "default": "America/Chicago"
                }
            },
            "required": ["interviewer_emails", "start_date", "end_date"]
        }
    },
    
    # Email drafting (queues for approval, does not send)
    {
        "name": "draft_email",
        "description": "Create an email draft to be sent to a candidate. The draft will be queued for human review and approval before sending. NEVER sends automatically.",
        "input_schema": {
            "type": "object",
            "properties": {
                "recipient_email": {
                    "type": "string",
                    "description": "Recipient's email address"
                },
                "recipient_name": {
                    "type": "string",
                    "description": "Recipient's name for personalization"
                },
                "subject": {
                    "type": "string",
                    "description": "Email subject line"
                },
                "body": {
                    "type": "string",
                    "description": "Email body content (plain text or simple HTML)"
                },
                "email_type": {
                    "type": "string",
                    "enum": ["outreach", "follow_up", "scheduling", "rejection", "offer", "logistics"],
                    "description": "Type of email for categorization"
                },
                "candidate_id": {
                    "type": "string",
                    "description": "Associated candidate ID for linking"
                }
            },
            "required": ["recipient_email", "recipient_name", "subject", "body", "email_type"]
        }
    },
    
    # Schedule interview (proposes, does not book)
    {
        "name": "propose_interview_schedule",
        "description": "Create an interview scheduling proposal. This creates a draft schedule that requires human approval before calendar invites are sent.",
        "input_schema": {
            "type": "object",
            "properties": {
                "candidate_id": {
                    "type": "string",
                    "description": "The candidate being interviewed"
                },
                "interview_type": {
                    "type": "string",
                    "enum": ["phone_screen", "technical", "behavioral", "hiring_manager", "team_fit", "final_round"],
                    "description": "Type of interview"
                },
                "proposed_slots": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "start_time": {"type": "string", "description": "ISO 8601 datetime"},
                            "end_time": {"type": "string", "description": "ISO 8601 datetime"},
                            "interviewer_email": {"type": "string"}
                        }
                    },
                    "description": "List of proposed time slots"
                },
                "video_link": {
                    "type": "string",
                    "description": "Video conferencing link (optional)"
                }
            },
            "required": ["candidate_id", "interview_type", "proposed_slots"]
        }
    },
    
    # Get interview notes
    {
        "name": "get_interview_feedback",
        "description": "Retrieve interview feedback/notes from completed interviews for a candidate.",
        "input_schema": {
            "type": "object",
            "properties": {
                "candidate_id": {
                    "type": "string",
                    "description": "The candidate to get feedback for"
                },
                "interview_type": {
                    "type": "string",
                    "description": "Optional filter by interview type"
                }
            },
            "required": ["candidate_id"]
        }
    },
    
    # Search candidates
    {
        "name": "search_candidates",
        "description": "Search for candidates in the ATS by various criteria. Returns a list of matching candidates with basic info.",
        "input_schema": {
            "type": "object",
            "properties": {
                "requisition_id": {
                    "type": "string",
                    "description": "Filter by requisition"
                },
                "stage": {
                    "type": "string",
                    "enum": ["applied", "screening", "phone_screen", "onsite", "offer", "hired", "rejected"],
                    "description": "Filter by pipeline stage"
                },
                "skills": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Filter by skills"
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum results to return",
                    "default": 20
                }
            }
        }
    },
    
    # Template lookup
    {
        "name": "get_template",
        "description": "Retrieve an email or document template by name.",
        "input_schema": {
            "type": "object",
            "properties": {
                "template_name": {
                    "type": "string",
                    "description": "Name of the template"
                },
                "template_type": {
                    "type": "string",
                    "enum": ["email", "jd", "interview_kit", "scorecard"],
                    "description": "Type of template"
                }
            },
            "required": ["template_name", "template_type"]
        }
    },
]


# Tools that are read-only and safe to auto-execute
SAFE_TOOLS = {
    "lookup_candidate",
    "lookup_requisition",
    "check_calendar_availability",
    "get_interview_feedback",
    "search_candidates",
    "get_template",
}

# Tools that modify state and require approval
APPROVAL_REQUIRED_TOOLS = {
    "draft_email",
    "propose_interview_schedule",
}


def get_tool_by_name(name: str) -> dict | None:
    """Get a tool definition by name."""
    for tool in RECRUITING_TOOLS:
        if tool["name"] == name:
            return tool
    return None


def is_safe_tool(name: str) -> bool:
    """Check if a tool is safe to auto-execute."""
    return name in SAFE_TOOLS


def requires_approval(name: str) -> bool:
    """Check if a tool requires human approval."""
    return name in APPROVAL_REQUIRED_TOOLS
