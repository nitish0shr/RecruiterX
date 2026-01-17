"""
Analytics Service
Pipeline analytics and reporting.

FR-16: Reporting & Analytics
"""

from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID
import structlog

from ..claude.client import get_claude_client
from ..core.audit import get_audit_logger

logger = structlog.get_logger()


ANALYTICS_SYSTEM_PROMPT = """You are a data analyst specializing in recruiting metrics.

Your analyses are:
- Data-driven and objective
- Actionable with clear recommendations
- Focused on process improvement
- Mindful of candidate experience

When identifying bottlenecks:
- Look at time-in-stage patterns
- Identify drop-off points
- Suggest specific improvements

Never make conclusions about candidate quality - focus on process efficiency."""


class AnalyticsService:
    """
    Service for pipeline analytics and reporting.
    """
    
    def __init__(self):
        self.claude = get_claude_client()
        self.audit = get_audit_logger()
    
    async def calculate_pipeline_metrics(
        self,
        candidates: list[dict],
        date_range_days: int = 30,
    ) -> dict:
        """
        Calculate pipeline metrics from candidate data.
        
        Returns conversion rates, time-in-stage, and funnel data.
        """
        now = datetime.utcnow()
        cutoff = now - timedelta(days=date_range_days)
        
        # Stage definitions
        stages = [
            "sourced", "applied", "screening", "phone_screen",
            "technical", "onsite", "offer", "hired"
        ]
        
        # Initialize counters
        stage_counts = {s: 0 for s in stages}
        stage_times = {s: [] for s in stages}
        outcomes = {"hired": 0, "rejected": 0, "withdrawn": 0, "active": 0}
        
        for candidate in candidates:
            stage = candidate.get("stage", "applied")
            if stage in stage_counts:
                stage_counts[stage] += 1
            
            # Track outcomes
            if stage == "hired":
                outcomes["hired"] += 1
            elif stage == "rejected":
                outcomes["rejected"] += 1
            elif stage == "withdrawn":
                outcomes["withdrawn"] += 1
            else:
                outcomes["active"] += 1
            
            # Calculate time in current stage (if history available)
            history = candidate.get("stage_history", [])
            if history:
                last_transition = history[-1]
                if "at" in last_transition:
                    try:
                        transition_time = datetime.fromisoformat(last_transition["at"].replace("Z", "+00:00"))
                        days_in_stage = (now - transition_time.replace(tzinfo=None)).days
                        if stage in stage_times:
                            stage_times[stage].append(days_in_stage)
                    except (ValueError, TypeError):
                        pass
        
        # Calculate averages
        avg_time_in_stage = {}
        for stage, times in stage_times.items():
            if times:
                avg_time_in_stage[stage] = sum(times) / len(times)
            else:
                avg_time_in_stage[stage] = None
        
        # Calculate conversion rates
        conversion_rates = {}
        for i, stage in enumerate(stages[:-1]):
            next_stage = stages[i + 1]
            if stage_counts[stage] > 0:
                rate = stage_counts[next_stage] / stage_counts[stage]
                conversion_rates[f"{stage}_to_{next_stage}"] = round(rate * 100, 1)
        
        metrics = {
            "date_range_days": date_range_days,
            "total_candidates": len(candidates),
            "stage_counts": stage_counts,
            "outcomes": outcomes,
            "avg_time_in_stage_days": avg_time_in_stage,
            "conversion_rates_pct": conversion_rates,
            "funnel": [
                {"stage": s, "count": stage_counts[s]}
                for s in stages
            ],
        }
        
        logger.info(
            "pipeline_metrics_calculated",
            total=len(candidates),
            hired=outcomes["hired"],
        )
        
        return metrics
    
    async def identify_bottlenecks(
        self,
        metrics: dict,
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Analyze pipeline metrics to identify bottlenecks.
        
        Uses Claude to provide insights and recommendations.
        """
        prompt = f"""Analyze this recruiting pipeline data and identify bottlenecks.

PIPELINE METRICS:
Total Candidates: {metrics.get('total_candidates', 0)}

Stage Counts:
{self._format_dict(metrics.get('stage_counts', {}))}

Conversion Rates:
{self._format_dict(metrics.get('conversion_rates_pct', {}))}

Average Time in Stage (days):
{self._format_dict(metrics.get('avg_time_in_stage_days', {}))}

Outcomes:
{self._format_dict(metrics.get('outcomes', {}))}

---

Identify:
1. The biggest bottleneck (where candidates are stuck or dropping off)
2. Stages with unusually long time-in-stage
3. Low conversion points
4. Specific recommendations to improve

Output as JSON:
{{
    "primary_bottleneck": {{
        "stage": "...",
        "issue": "...",
        "impact": "..."
    }},
    "secondary_issues": [
        {{"stage": "...", "issue": "..."}}
    ],
    "recommendations": [
        {{"priority": "high/medium/low", "action": "...", "expected_impact": "..."}}
    ],
    "healthy_stages": ["stages performing well"],
    "summary": "One paragraph summary"
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=ANALYTICS_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        import json
        try:
            start = response_text.find("{")
            end = response_text.rfind("}") + 1
            if start >= 0 and end > start:
                analysis = json.loads(response_text[start:end])
            else:
                analysis = {"error": "Could not parse analysis"}
        except json.JSONDecodeError:
            analysis = {"error": "Invalid JSON"}
        
        logger.info("bottlenecks_identified")
        
        return analysis
    
    async def generate_weekly_report(
        self,
        requisitions: list[dict],
        candidates: list[dict],
        activities: list[dict],
        actor_id: Optional[UUID] = None,
    ) -> dict:
        """
        Generate a weekly recruiting report.
        """
        # Calculate basic stats
        new_candidates = len([c for c in candidates if self._is_recent(c.get("created_at"), 7)])
        moved_forward = len([c for c in candidates if self._is_recent(c.get("updated_at"), 7)])
        
        prompt = f"""Generate a weekly recruiting report summary.

THIS WEEK'S ACTIVITY:
- New candidates: {new_candidates}
- Candidates moved forward: {moved_forward}
- Active requisitions: {len([r for r in requisitions if r.get('status') == 'open'])}
- Offers extended: {len([c for c in candidates if c.get('stage') == 'offer'])}
- Hires: {len([c for c in candidates if c.get('stage') == 'hired'])}

ACTIVE REQUISITIONS:
{self._format_requisition_list(requisitions[:10])}

---

Create a report with:
1. Executive summary (2-3 sentences)
2. Key wins this week
3. Areas needing attention
4. Recommended focus for next week

Output as JSON:
{{
    "executive_summary": "...",
    "wins": ["...", "..."],
    "attention_needed": ["...", "..."],
    "next_week_focus": ["...", "..."],
    "metrics_snapshot": {{
        "new_candidates": {new_candidates},
        "pipeline_movement": {moved_forward},
        "offers": ...,
        "hires": ...
    }}
}}"""

        response = self.claude.generate(
            prompt=prompt,
            system=ANALYTICS_SYSTEM_PROMPT,
            actor_id=actor_id,
        )
        
        response_text = ""
        for block in response.content:
            if block.type == "text":
                response_text = block.text
                break
        
        import json
        try:
            start = response_text.find("{")
            end = response_text.rfind("}") + 1
            if start >= 0 and end > start:
                report = json.loads(response_text[start:end])
            else:
                report = {"error": "Could not generate report"}
        except json.JSONDecodeError:
            report = {"error": "Invalid JSON"}
        
        report["generated_at"] = datetime.utcnow().isoformat()
        
        logger.info("weekly_report_generated")
        
        return report
    
    async def track_candidate_experience(
        self,
        candidate: dict,
    ) -> dict:
        """
        Track candidate experience SLAs.
        
        Returns response time metrics and any SLA violations.
        """
        slas = {
            "initial_response_hours": 24,
            "scheduling_response_hours": 48,
            "feedback_after_interview_days": 3,
            "offer_after_final_days": 5,
        }
        
        violations = []
        metrics = {}
        
        # Check response times from stage history
        history = candidate.get("stage_history", [])
        
        if len(history) >= 2:
            # Calculate time from applied to first response
            first_stage = next((h for h in history if h.get("to_stage") == "applied"), None)
            second_stage = history[1] if len(history) > 1 else None
            
            if first_stage and second_stage:
                try:
                    t1 = datetime.fromisoformat(first_stage.get("at", "").replace("Z", "+00:00"))
                    t2 = datetime.fromisoformat(second_stage.get("at", "").replace("Z", "+00:00"))
                    hours = (t2 - t1).total_seconds() / 3600
                    metrics["initial_response_hours"] = round(hours, 1)
                    
                    if hours > slas["initial_response_hours"]:
                        violations.append({
                            "sla": "initial_response",
                            "expected_hours": slas["initial_response_hours"],
                            "actual_hours": round(hours, 1),
                        })
                except (ValueError, TypeError):
                    pass
        
        return {
            "candidate_id": candidate.get("id"),
            "candidate_name": candidate.get("name"),
            "current_stage": candidate.get("stage"),
            "metrics": metrics,
            "sla_violations": violations,
            "overall_status": "healthy" if not violations else "needs_attention",
        }
    
    def _format_dict(self, d: dict) -> str:
        """Format dict for prompt."""
        return "\n".join(f"  {k}: {v}" for k, v in d.items())
    
    def _format_requisition_list(self, reqs: list[dict]) -> str:
        """Format requisition list."""
        if not reqs:
            return "No active requisitions"
        return "\n".join(
            f"- {r.get('title', 'Unknown')} ({r.get('status', 'unknown')})"
            for r in reqs
        )
    
    def _is_recent(self, timestamp: Optional[str], days: int) -> bool:
        """Check if timestamp is within days."""
        if not timestamp:
            return False
        try:
            dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            return (datetime.utcnow() - dt.replace(tzinfo=None)).days <= days
        except (ValueError, TypeError):
            return False


# Global service instance
_analytics_service: Optional[AnalyticsService] = None


def get_analytics_service() -> AnalyticsService:
    """Get the global analytics service instance."""
    global _analytics_service
    if _analytics_service is None:
        _analytics_service = AnalyticsService()
    return _analytics_service
