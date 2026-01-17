"""
Recruit-X Screener Service (The Brain)
Reads candidate data, scores with Claude, and drafts outreach emails.
"""

import json
import os
from datetime import datetime
from pathlib import Path

import anthropic

from config import (
    ANTHROPIC_API_KEY,
    CLAUDE_MODEL,
    DEFAULT_JOB_DESCRIPTION,
    EMAIL_PROMPT,
    OUTBOX_DIR,
    RAW_DATA_DIR,
    SCORE_THRESHOLD,
    SCORING_PROMPT,
)
from database import (
    get_high_scorers,
    get_unscored_candidates,
    init_database,
    insert_candidate,
    update_email_draft,
    update_score,
)


# Initialize Anthropic client
client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def ingest_candidates():
    """
    Phase 3 Step 1: Ingest
    Read JSON files from raw_data/ and insert into database.
    """
    print("\n📥 INGESTING CANDIDATES")
    print("=" * 40)
    
    raw_data_path = Path(RAW_DATA_DIR)
    if not raw_data_path.exists():
        print(f"  ⚠ No raw_data/ directory found. Run sourcing skill first.")
        return 0
    
    json_files = list(raw_data_path.glob("*.json"))
    if not json_files:
        print(f"  ⚠ No JSON files found in raw_data/")
        return 0
    
    print(f"  Found {len(json_files)} file(s)")
    
    ingested = 0
    for json_file in json_files:
        try:
            with open(json_file, "r") as f:
                data = json.load(f)
            
            # Handle both single candidate and list formats
            candidates = data if isinstance(data, list) else [data]
            
            for candidate in candidates:
                name = candidate.get("name", "Unknown")
                url = candidate.get("url", json_file.stem)
                raw_text = candidate.get("raw_text", "")
                
                if insert_candidate(name, url, raw_text) > 0:
                    ingested += 1
                    
        except json.JSONDecodeError as e:
            print(f"  ✗ Error parsing {json_file.name}: {e}")
        except Exception as e:
            print(f"  ✗ Error processing {json_file.name}: {e}")
    
    print(f"\n  ✓ Ingested {ingested} new candidate(s)")
    return ingested


def score_candidate(raw_text: str, job_description: str = None) -> dict:
    """
    Phase 3 Step 2: Reason
    Send candidate text to Claude for scoring.
    """
    if not job_description:
        job_description = DEFAULT_JOB_DESCRIPTION
    
    prompt = SCORING_PROMPT.format(
        job_description=job_description,
        candidate_text=raw_text[:4000]  # Limit to avoid token overflow
    )
    
    try:
        response = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}]
        )
        
        result_text = response.content[0].text.strip()
        
        # Parse JSON response
        result = json.loads(result_text)
        return {
            "score": int(result.get("score", 0)),
            "reasoning": result.get("reasoning", "No reasoning provided")
        }
        
    except json.JSONDecodeError:
        print(f"    ⚠ Failed to parse Claude response as JSON")
        return {"score": 0, "reasoning": "Error: Could not parse response"}
    except Exception as e:
        print(f"    ✗ API Error: {e}")
        return {"score": 0, "reasoning": f"Error: {str(e)}"}


def draft_outreach_email(name: str, background: str, reasoning: str) -> str:
    """
    Phase 3 Step 3: Outreach
    Generate personalized email for high-scoring candidates.
    """
    prompt = EMAIL_PROMPT.format(
        name=name,
        background=background[:2000],
        reasoning=reasoning
    )
    
    try:
        response = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}]
        )
        
        return response.content[0].text.strip()
        
    except Exception as e:
        print(f"    ✗ Email Draft Error: {e}")
        return f"Error generating email: {str(e)}"


def run_scoring_pipeline(job_description: str = None):
    """
    Score all unscored candidates.
    """
    print("\n🧠 SCORING CANDIDATES")
    print("=" * 40)
    
    candidates = get_unscored_candidates()
    if not candidates:
        print("  No unscored candidates found.")
        return
    
    print(f"  Scoring {len(candidates)} candidate(s)...\n")
    
    for candidate in candidates:
        print(f"  → {candidate['name']}")
        
        result = score_candidate(candidate['raw_text'], job_description)
        update_score(candidate['id'], result['score'], result['reasoning'])
        
        print(f"    Score: {result['score']}/100")
        print(f"    Reason: {result['reasoning'][:80]}...")
        print()


def run_outreach_pipeline():
    """
    Draft emails for high-scoring candidates.
    """
    print("\n✉️  DRAFTING OUTREACH EMAILS")
    print("=" * 40)
    
    # Ensure outbox directory exists
    outbox_path = Path(OUTBOX_DIR)
    outbox_path.mkdir(exist_ok=True)
    
    candidates = get_high_scorers(SCORE_THRESHOLD)
    if not candidates:
        print(f"  No candidates above {SCORE_THRESHOLD} threshold needing emails.")
        return
    
    print(f"  Drafting emails for {len(candidates)} candidate(s)...\n")
    
    for candidate in candidates:
        print(f"  → {candidate['name']} (Score: {candidate['fit_score']})")
        
        email = draft_outreach_email(
            candidate['name'],
            candidate['raw_text'],
            candidate['reasoning']
        )
        
        # Save to database
        update_email_draft(candidate['id'], email)
        
        # Save to outbox file
        filename = f"{candidate['name'].replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        filepath = outbox_path / filename
        
        with open(filepath, "w") as f:
            f.write(f"TO: {candidate['name']}\n")
            f.write(f"URL: {candidate['url']}\n")
            f.write(f"SCORE: {candidate['fit_score']}/100\n")
            f.write("-" * 40 + "\n\n")
            f.write(email)
        
        print(f"    ✓ Saved to outbox/{filename}")
        print()


def print_summary():
    """Print a summary of all candidates."""
    from database import get_all_candidates
    
    print("\n📊 CANDIDATE SUMMARY")
    print("=" * 40)
    
    candidates = get_all_candidates()
    if not candidates:
        print("  No candidates in database.")
        return
    
    print(f"  Total: {len(candidates)} candidates\n")
    print(f"  {'Name':<25} {'Score':<8} {'Status':<10}")
    print(f"  {'-'*25} {'-'*8} {'-'*10}")
    
    for c in candidates:
        score = c['fit_score'] if c['fit_score'] else '-'
        print(f"  {c['name'][:25]:<25} {str(score):<8} {c['status']:<10}")


def main():
    """Run the complete intelligence loop."""
    print("\n" + "=" * 50)
    print("  RECRUIT-X SCREENER v1.0")
    print("  The Brain - Intelligence Loop")
    print("=" * 50)
    
    # Initialize database
    init_database()
    
    # Create directories
    Path(RAW_DATA_DIR).mkdir(exist_ok=True)
    Path(OUTBOX_DIR).mkdir(exist_ok=True)
    
    # Run the pipeline
    ingest_candidates()
    run_scoring_pipeline()
    run_outreach_pipeline()
    print_summary()
    
    print("\n✅ Pipeline complete!")
    print(f"   → Check {OUTBOX_DIR}/ for draft emails")


if __name__ == "__main__":
    main()
