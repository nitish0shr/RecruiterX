"""
Recruit-X Configuration
Central configuration for job descriptions, thresholds, and settings.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# API Configuration
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
CLAUDE_MODEL = "claude-sonnet-4-20250514"

# Scoring Configuration
SCORE_THRESHOLD = 85  # Minimum score to trigger email draft
MAX_PROFILES_PER_RUN = 50  # Limit for browser sourcing

# Paths
RAW_DATA_DIR = "raw_data"
OUTBOX_DIR = "outbox"
DATABASE_PATH = "candidates.db"

# Default Job Description (customize per search)
DEFAULT_JOB_DESCRIPTION = """
We are looking for a Senior Python Developer with:
- 5+ years of Python experience
- Strong background in web frameworks (FastAPI, Flask, Django)
- Experience with cloud platforms (AWS, GCP, Azure)
- Familiarity with databases (PostgreSQL, Redis)
- Excellent communication skills

Location: Austin, TX (Remote OK)
"""

# Prompts
SCORING_PROMPT = """You are an expert technical recruiter. Compare this candidate's profile to the job description.

Job Description:
{job_description}

Candidate Profile:
{candidate_text}

Evaluate the candidate's fit and respond with ONLY valid JSON (no markdown, no explanation):
{{"score": <0-100>, "reasoning": "<2-3 sentence explanation>"}}
"""

EMAIL_PROMPT = """You are a friendly recruiter reaching out to a promising candidate.

Candidate Name: {name}
Their Background: {background}
Why They're a Fit: {reasoning}
Role: Senior Python Developer

Write a brief, personalized outreach email (3-4 paragraphs max). Be genuine, not salesy.
Include a clear call-to-action to schedule a call.
"""
