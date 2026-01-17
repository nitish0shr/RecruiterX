# Recruiting Copilot

Full-cycle recruiting automation platform built with Antigravity IDE and Claude API.

Automates operational recruiting tasks while keeping **all candidate-impacting decisions human-owned**.

## Features

### Phase 1: Ops Copilot MVP ✅
- **JD Generation** - Draft job descriptions from intake forms
- **Interview Plan Creation** - Generate competency-based interview plans
- **Search Strategy Assistant** - Boolean strings, title variations, target companies
- **Outreach Sequence Builder** - Multi-message campaigns with tone options
- **Approval-Gated Communications** - All emails require human approval
- **Scheduling Coordination** - Availability parsing, slot finding, logistics

### Phase 2: Interview Support (Coming Soon)
- Candidate packet builder
- Per-interviewer interview kits
- Debrief packet generator

### Phase 3: Offer & Analytics (Coming Soon)
- Offer workflow support
- Pipeline analytics
- Batch processing

## Safety by Design

| Blocked Actions | Why |
|----------------|-----|
| Auto-reject candidates | Humans decide |
| Auto-advance candidates | Humans decide |
| Compute fit scores | No ranking |
| Make hire/no-hire recommendations | Humans decide |

| Approval Required | Flow |
|------------------|------|
| Send candidate email | Draft → Review → Approve → Send |
| Schedule interview | Propose → Approve → Book |
| Send offer | Draft → Approval chain → Send |

## Quick Start

### 1. Setup Environment

```bash
cd REcruiterX

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure API key
cp .env.example .env
# Edit .env and add your ANTHROPIC_API_KEY
```

### 2. Run the API Server

```bash
uvicorn src.api.app:app --reload --port 8000
```

### 3. Test the API

```bash
# Health check
curl http://localhost:8000/health

# Generate a JD
curl -X POST http://localhost:8000/api/requisitions/ \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Senior Python Engineer",
    "level": "Senior",
    "department": "Engineering",
    "must_haves": ["5+ years Python", "AWS experience"],
    "nice_to_haves": ["FastAPI", "Kubernetes"]
  }'

# Generate outreach sequence
curl -X POST http://localhost:8000/api/candidates/outreach/sequence \
  -H "Content-Type: application/json" \
  -d '{
    "role_info": {"title": "Senior Python Engineer", "company": "TechCo"},
    "candidate_persona": "Senior engineers at FAANG companies",
    "tone": "warm",
    "num_messages": 3
  }'

# View pending email approvals
curl http://localhost:8000/api/approvals/emails
```

## Project Structure

```
REcruiterX/
├── src/
│   ├── core/
│   │   ├── config.py          # Configuration management
│   │   ├── workflow.py        # State machine engine
│   │   ├── audit.py           # Comprehensive logging
│   │   └── permissions.py     # Safety controls
│   │
│   ├── claude/
│   │   ├── client.py          # Claude API wrapper
│   │   ├── tools.py           # Tool definitions
│   │   └── schemas.py         # Pydantic schemas
│   │
│   ├── models/
│   │   ├── database.py        # SQLAlchemy setup
│   │   ├── requisition.py     # Job requisitions
│   │   ├── candidate.py       # Candidates
│   │   └── workflow_state.py  # Workflow persistence
│   │
│   ├── adapters/
│   │   ├── ats.py             # ATS mock adapter
│   │   ├── email.py           # Email with approval
│   │   └── calendar.py        # Calendar mock
│   │
│   ├── services/
│   │   ├── intake.py          # JD/interview plans
│   │   ├── sourcing.py        # Search strategies
│   │   ├── communications.py  # Email drafting
│   │   └── scheduling.py      # Calendar coordination
│   │
│   └── api/
│       ├── app.py             # FastAPI app
│       └── routes/            # API endpoints
│
├── .agent/
│   └── skills/
│       └── sourcing.md        # Browser sourcing skill
│
├── requirements.txt
└── .env.example
```

## API Endpoints

### Requisitions
- `POST /api/requisitions/` - Create requisition with auto-generated JD
- `POST /api/requisitions/generate-jd` - Generate JD only
- `POST /api/requisitions/{id}/scorecards` - Generate scorecards

### Candidates
- `POST /api/candidates/emails/draft` - Draft email (requires approval)
- `POST /api/candidates/emails/classify-intent` - Classify reply intent
- `POST /api/candidates/outreach/sequence` - Generate outreach sequence
- `POST /api/candidates/sourcing/strategy` - Generate search strategy

### Approvals
- `GET /api/approvals/emails` - List pending emails
- `GET /api/approvals/emails/{id}` - Get draft details
- `POST /api/approvals/emails/{id}/approve` - Approve and send
- `POST /api/approvals/emails/{id}/reject` - Reject with reason

### Workflows
- `GET /api/workflows/` - List workflows
- `GET /api/workflows/{id}` - Get workflow details
- `GET /api/workflows/{id}/history` - Get audit history

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    FastAPI Application                       │
├──────────────┬──────────────┬────────────────┬──────────────┤
│ Requisitions │  Candidates  │   Approvals    │  Workflows   │
└──────┬───────┴──────┬───────┴───────┬────────┴──────┬───────┘
       │              │               │               │
┌──────▼──────────────▼───────────────▼───────────────▼───────┐
│                      Services Layer                          │
│  ┌────────┐  ┌──────────┐  ┌───────────────┐  ┌───────────┐ │
│  │ Intake │  │ Sourcing │  │Communications│  │Scheduling │ │
│  └────┬───┘  └────┬─────┘  └──────┬────────┘  └─────┬─────┘ │
└───────┼───────────┼───────────────┼─────────────────┼───────┘
        │           │               │                 │
┌───────▼───────────▼───────────────▼─────────────────▼───────┐
│                    Core Infrastructure                       │
│  ┌──────────┐  ┌───────────┐  ┌───────┐  ┌───────────────┐  │
│  │ Workflow │  │   Audit   │  │Permis-│  │  Claude API   │  │
│  │  Engine  │  │  Logger   │  │sions  │  │    Client     │  │
│  └──────────┘  └───────────┘  └───────┘  └───────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

## Configuration

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | Yes | Claude API key |
| `DATABASE_URL` | No | Database URL (default: SQLite) |
| `SMTP_HOST` | No | Email server host |
| `DEBUG` | No | Enable debug mode |

### Safety Configuration

Edit `src/core/config.py` to customize:
- `SafetyConfig.blocked_actions` - Actions that are never allowed
- `SafetyConfig.approval_required_actions` - Actions requiring human approval
- `EmailConfig.auto_send_enabled` - Whether any auto-send is allowed

## Development

### Running Tests

```bash
pytest tests/ -v
```

### Using Browser Skills

The sourcing skill at `.agent/skills/sourcing.md` can be invoked via the Agent Manager:

```
Run the Source Talent skill for "Senior Python Developers in Austin"
```

## License

Private - All rights reserved.
