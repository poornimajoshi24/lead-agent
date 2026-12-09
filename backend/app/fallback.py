"""Rule-based fallback. Used when there is no LLM key, the LLM fails / times out,
or it doesn't finish in 5 steps. Simple if/else, so the system never breaks."""
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from .decision import AgentDecision
from .models import Lead
from .policy import allowed_channels, check_policy


def _first_name(lead: Lead) -> str:
    return (lead.full_name or "there").split()[0]


def _interest(lead: Lead) -> str:
    a = lead.form_answers or {}
    what = a.get("property_type") or "a new home"
    return f"{what} in {lead.city}" if lead.city else what


def whatsapp_text(lead: Lead) -> str:
    return (f"Hi {_first_name(lead)}, this is UrbanNest Homes. Thanks for your interest in {_interest(lead)}! "
            f"Would you like to book a free site visit this week? Reply STOP to opt out.")


def email_text(lead: Lead) -> str:
    return (f"Subject: Your enquiry about {_interest(lead)}\n\n"
            f"Hi {_first_name(lead)},\n\nThanks for reaching out to UrbanNest Homes. "
            f"I'd love to share floor plans and prices that match what you're looking for. "
            f"When is a good time for a quick call or a site visit?\n\nRegards,\nUrbanNest Homes")


def call_text(lead: Lead) -> str:
    a = lead.form_answers or {}
    bits = [f"Call {lead.full_name or 'this lead'} within 10 minutes"]
    for label, key in (("wants", "property_type"), ("budget", "budget"), ("timeline", "buying_timeline")):
        if a.get(key):
            bits.append(f"{label}: {a[key]}")
    return ". ".join(bits) + "."


def fallback_decision(db: Session, lead: Lead, now: Optional[datetime] = None) -> AgentDecision:
    prefs = lead.preferences
    if (prefs and prefs.opted_out) or lead.stage == "unsubscribed":
        return AgentDecision(action_type="no_action", channel="none", reason="Lead opted out, so no contact.")

    probe = check_policy(db, lead.id, "email", now=now)
    if any(c.rule == "contact_cooldown" and not c.passed for c in probe.checks):
        return AgentDecision(action_type="no_action", channel="none",
                             reason="Already contacted in the last 24h, so wait before the next touch.")

    allowed = allowed_channels(db, lead)
    timeline = ((lead.form_answers or {}).get("buying_timeline") or "").lower()
    just_looking = "exploring" in timeline or "6+" in timeline

    if not allowed:
        return AgentDecision(action_type="route_to_team", channel="internal",
                             message_draft="No usable contact channel. Needs manual review.",
                             reason="No channel is allowed for this lead, so a human should look at it.")
    if lead.score >= 70 and "call" in allowed and not just_looking:
        return AgentDecision(action_type="call_task", channel="call", message_draft=call_text(lead),
                             reason=f"Hot lead (score {lead.score}), so a fast call converts best.")
    if "whatsapp" in allowed and lead.score >= 40:
        why = (f"Score {lead.score}, but they are only exploring, so a soft WhatsApp instead of a call."
               if just_looking and lead.score >= 70 else f"Score {lead.score} and the lead gave WhatsApp consent.")
        return AgentDecision(action_type="whatsapp_message", channel="whatsapp", message_draft=whatsapp_text(lead),
                             reason=why)
    if "email" in allowed:
        return AgentDecision(action_type="email_followup", channel="email", message_draft=email_text(lead),
                             reason=f"Score {lead.score}: a low-pressure email fits best.")
    return AgentDecision(action_type="call_task", channel="call", message_draft=call_text(lead),
                         reason="Phone is the only allowed channel.")
