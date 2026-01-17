"""
Web UI Routes
Serves the recruiter dashboard and tool interfaces.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from ...adapters.factory import get_email_adapter

router = APIRouter()
templates = Jinja2Templates(directory="src/templates")


@router.get("/", response_class=HTMLResponse)
@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Main dashboard page."""
    email_adapter = get_email_adapter()
    pending_emails = await email_adapter.get_pending_emails()
    
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active_page": "dashboard",
        "pending_count": len(pending_emails),
        "pending_emails": [
            {
                "id": e.id,
                "recipient_name": e.recipient_name,
                "subject": e.subject,
                "email_type": e.email_type,
            }
            for e in pending_emails[:3]
        ],
        "stats": {
            "open_reqs": 12,
            "active_candidates": 156,
            "interviews_this_week": 18,
            "pending_approvals": len(pending_emails),
        },
    })


@router.get("/approvals", response_class=HTMLResponse)
async def approvals_page(request: Request):
    """Email approval queue page."""
    email_adapter = get_email_adapter()
    pending_emails = await email_adapter.get_pending_emails()
    
    return templates.TemplateResponse("approvals.html", {
        "request": request,
        "active_page": "approvals",
        "pending_count": len(pending_emails),
        "emails": [
            {
                "id": e.id,
                "recipient_email": e.recipient_email,
                "recipient_name": e.recipient_name,
                "subject": e.subject,
                "body": e.body,
                "email_type": e.email_type,
                "created_at": e.created_at.strftime("%Y-%m-%d %H:%M") if e.created_at else None,
            }
            for e in pending_emails
        ],
    })


@router.get("/tools/jd-generator", response_class=HTMLResponse)
async def jd_generator_page(request: Request):
    """JD Generator tool page."""
    email_adapter = get_email_adapter()
    pending = await email_adapter.get_pending_emails()
    
    return templates.TemplateResponse("jd_generator.html", {
        "request": request,
        "active_page": "jd-generator",
        "pending_count": len(pending),
    })


@router.get("/tools/outreach", response_class=HTMLResponse)
async def outreach_page(request: Request):
    """Outreach builder tool page."""
    email_adapter = get_email_adapter()
    pending = await email_adapter.get_pending_emails()
    
    return templates.TemplateResponse("outreach.html", {
        "request": request,
        "active_page": "outreach",
        "pending_count": len(pending),
    })


# Placeholder pages for navigation
@router.get("/requisitions", response_class=HTMLResponse)
async def requisitions_page(request: Request):
    """Requisitions list page (placeholder)."""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active_page": "requisitions",
        "stats": {},
    })


@router.get("/candidates", response_class=HTMLResponse)
async def candidates_page(request: Request):
    """Candidates list page (placeholder)."""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active_page": "candidates",
        "stats": {},
    })


@router.get("/scheduling", response_class=HTMLResponse)
async def scheduling_page(request: Request):
    """Scheduling page (placeholder)."""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active_page": "scheduling",
        "stats": {},
    })


@router.get("/analytics", response_class=HTMLResponse) 
async def analytics_page(request: Request):
    """Analytics page (placeholder)."""
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active_page": "analytics",
        "stats": {},
    })
