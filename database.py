"""
Recruit-X Database Module
SQLite database for candidate storage and management.
"""

import sqlite3
from datetime import datetime
from typing import Optional
from config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """Get a database connection with row factory."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_database():
    """Initialize the database with the Candidates schema."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            url TEXT UNIQUE,
            raw_text TEXT,
            fit_score INTEGER,
            reasoning TEXT,
            email_draft TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'new'
        )
    """)
    
    # Create index for faster lookups
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_candidates_status 
        ON candidates(status)
    """)
    
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_candidates_score 
        ON candidates(fit_score)
    """)
    
    conn.commit()
    conn.close()
    print(f"✓ Database initialized: {DATABASE_PATH}")


def insert_candidate(name: str, url: str, raw_text: str) -> int:
    """Insert a new candidate from scraped data."""
    conn = get_connection()
    cursor = conn.cursor()
    
    try:
        cursor.execute("""
            INSERT INTO candidates (name, url, raw_text, status)
            VALUES (?, ?, ?, 'new')
        """, (name, url, raw_text))
        conn.commit()
        candidate_id = cursor.lastrowid
        print(f"  → Inserted candidate: {name}")
        return candidate_id
    except sqlite3.IntegrityError:
        print(f"  → Skipped (duplicate): {url}")
        return -1
    finally:
        conn.close()


def update_score(candidate_id: int, score: int, reasoning: str):
    """Update candidate with fit score and reasoning."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        UPDATE candidates 
        SET fit_score = ?, reasoning = ?, status = 'scored'
        WHERE id = ?
    """, (score, reasoning, candidate_id))
    
    conn.commit()
    conn.close()


def update_email_draft(candidate_id: int, email_draft: str):
    """Store the drafted outreach email."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        UPDATE candidates 
        SET email_draft = ?, status = 'emailed'
        WHERE id = ?
    """, (email_draft, candidate_id))
    
    conn.commit()
    conn.close()


def get_unscored_candidates() -> list:
    """Get all candidates that haven't been scored yet."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT id, name, url, raw_text 
        FROM candidates 
        WHERE status = 'new'
    """)
    
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_high_scorers(threshold: int = 85) -> list:
    """Get scored candidates above threshold without email drafts."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT id, name, url, raw_text, fit_score, reasoning
        FROM candidates 
        WHERE fit_score >= ? AND email_draft IS NULL
    """, (threshold,))
    
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_all_candidates() -> list:
    """Get all candidates for reporting."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT * FROM candidates 
        ORDER BY fit_score DESC NULLS LAST
    """)
    
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


if __name__ == "__main__":
    # Run directly to initialize database
    init_database()
