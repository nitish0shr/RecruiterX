# Skill: Source Talent

- **Description**: Navigate to a URL, identify candidate profiles, and extract text.
- **Tools**: Browser, Vision
- **Limit**: 50 profiles per run

## Instructions

1. Open Browser to [Target URL] (LinkedIn search, GitHub, etc.)
2. Wait for DOM load (2-3 seconds)
3. For every profile card (max 50 profiles):
   a. Click on the profile link or 'About' section
   b. Extract the following text sections ONLY (to minimize token cost):
      - Name
      - Headline/Title
      - About section
      - Experience section (#experience-section)
      - Skills section
   c. Save to `raw_data/` as JSON with structure:
      ```json
      {
        "name": "Candidate Name",
        "url": "https://linkedin.com/in/...",
        "raw_text": "Combined text from all sections",
        "scraped_at": "2026-01-17T10:30:00"
      }
      ```
   d. Navigate back to search results
   e. Scroll to next profile

## Stopping Conditions

- Stop after 50 profiles OR
- Stop when reaching end of search results
- Stop if login wall appears

## Error Handling

- If rate limited: Wait 30 seconds, then continue
- If profile unavailable: Skip and log to console
- If cookie popup: Dismiss and continue

## Example Usage

```
Run the Source Talent skill for "Senior Python Developers in Austin"
```
