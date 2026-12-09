"""Lead scoring, 0-100. Plain points, no ML, every point is explained.

  source        up to 30  (Google Search = person was actively searching = highest intent)
  recency       up to 25  (fresh leads convert far better)
  completeness  up to 15  (how much of the form they filled)
  budget        10        (filled the budget question = serious buyer)
  engagement    up to 20  (replies, ad clicks, came from more than one source)
"""
from datetime import datetime
from typing import Optional

from . import config
from .timeutil import utcnow

SOURCE_POINTS = {
    "google_search": (30, "Google Search lead: they were actively searching (high intent)"),
    "google_video_discovery": (20, "Google YouTube/Discovery lead: medium intent"),
    "instagram": (15, "Instagram lead ad: scrolled into it (lower intent)"),
    "facebook": (15, "Facebook lead ad: scrolled into it (lower intent)"),
}

COMPLETENESS_FIELDS = ["email", "phone", "city", "property_type", "buying_timeline"]


def _recency(last_activity: datetime, now: datetime) -> tuple[int, str]:
    hours = (now - last_activity).total_seconds() / 3600
    if hours <= 1:
        return 25, f"came in {int(hours * 60)} min ago"
    if hours <= 24:
        return 20, f"came in {int(hours)} h ago (today)"
    if hours <= 72:
        return 10, f"came in {int(hours // 24)} days ago"
    if hours <= 168:
        return 5, f"came in {int(hours // 24)} days ago (getting cold)"
    return 0, f"came in {int(hours // 24)} days ago (cold)"


def score_lead(lead, events=None, now: Optional[datetime] = None) -> tuple[int, list[dict]]:
    now = now or utcnow()
    events = events if events is not None else list(lead.events)
    answers = lead.form_answers or {}
    breakdown = []

    pts, why = SOURCE_POINTS.get(lead.platform or "", (10, f"source '{lead.platform}' (unknown intent)"))
    breakdown.append({"factor": "source", "points": pts, "reason": why})

    pts, why = _recency(lead.last_activity_at or lead.created_at or now, now)
    breakdown.append({"factor": "recency", "points": pts, "reason": why})

    values = {
        "email": lead.email,
        "phone": lead.phone,
        "city": lead.city,
        "property_type": answers.get("property_type"),
        "buying_timeline": answers.get("buying_timeline"),
    }
    filled = [f for f in COMPLETENESS_FIELDS if values.get(f)]
    breakdown.append({
        "factor": "completeness",
        "points": 3 * len(filled),
        "reason": f"filled {len(filled)}/{len(COMPLETENESS_FIELDS)} key fields",
    })

    has_budget = bool(answers.get("budget"))
    breakdown.append({
        "factor": "budget",
        "points": 10 if has_budget else 0,
        "reason": f"budget filled ({answers['budget']})" if has_budget else "budget not filled",
    })

    replies = sum(1 for e in events if e.event_type == "message_replied")
    clicks = sum(1 for e in events if e.event_type == "ad_clicked")
    extra_sources = max(0, len(lead.sources or []) - 1)
    raw = 10 * replies + 5 * clicks + 5 * extra_sources
    parts = []
    if replies:
        parts.append(f"{replies} replies")
    if clicks:
        parts.append(f"{clicks} ad clicks")
    if extra_sources:
        parts.append(f"came from {extra_sources + 1} sources")
    breakdown.append({
        "factor": "engagement",
        "points": min(raw, 20),
        "reason": ", ".join(parts) + (" (capped at 20)" if raw > 20 else "") if parts else "no engagement yet",
    })

    total = max(0, min(100, sum(b["points"] for b in breakdown)))
    return total, breakdown


def priority_label(score: int) -> str:
    if score >= config.HOT_LEAD_THRESHOLD:
        return "hot"
    if score >= 40:
        return "warm"
    return "cold"


def breakdown_text(breakdown: list[dict]) -> str:
    """'+30 source, +25 recency, +10 budget' style summary."""
    return ", ".join(f"+{b['points']} {b['factor']}" for b in breakdown if b["points"])


def rescore(lead, now: Optional[datetime] = None) -> None:
    lead.score, lead.score_breakdown = score_lead(lead, now=now)
