"""Incoming WhatsApp replies. 'STOP' -> unsubscribe + cancel everything pending.

Accepts the real WhatsApp Cloud API webhook shape
(https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/components)
and, for quick demos, a simple {"from": "+91...", "text": "STOP"}.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .actions import cancel_open_actions
from .cleaning import normalize_phone
from .models import CommunicationPreference, Lead, LeadEvent
from .scoring import rescore
from .timeutil import utcnow

STOP_WORDS = {"stop", "unsubscribe", "stop all", "opt out", "optout", "opt-out"}


@dataclass
class IncomingReply:
    phone_raw: str
    text: str
    message_id: Optional[str] = None


def parse_replies(payload: dict) -> list[IncomingReply]:
    if "from" in payload and "text" in payload:  # simple demo shape
        return [IncomingReply(str(payload["from"]), str(payload["text"]), payload.get("id"))]
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for msg in (change.get("value") or {}).get("messages", []) or []:
                text = (msg.get("text") or {}).get("body") or (msg.get("button") or {}).get("text") or ""
                out.append(IncomingReply(str(msg.get("from", "")), text, msg.get("id")))
    return out


def is_stop(text: str) -> bool:
    return " ".join(text.lower().split()).strip(".!") in STOP_WORDS


def handle_reply(db: Session, reply: IncomingReply, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    phone = normalize_phone(reply.phone_raw)  # WhatsApp sends "919876543210"
    lead = db.scalars(select(Lead).where(Lead.phone == phone)).first() if phone else None
    if lead is None:
        return {"from": reply.phone_raw, "status": "unknown_sender"}
    if reply.message_id and db.scalars(select(LeadEvent).where(LeadEvent.source == "whatsapp",
                                                               LeadEvent.external_id == reply.message_id)).first():
        return {"from": reply.phone_raw, "lead_id": lead.id, "status": "duplicate_ignored"}

    if is_stop(reply.text):
        if lead.preferences is None:
            lead.preferences = CommunicationPreference()
        lead.preferences.opted_out = True
        lead.preferences.opted_out_at = now
        lead.stage = "unsubscribed"
        db.add(LeadEvent(lead=lead, event_type="opted_out", source="whatsapp",
                         external_id=reply.message_id, payload={"text": reply.text}, created_at=now))
        db.commit()
        cancelled = cancel_open_actions(db, lead.id, f"lead replied '{reply.text.strip()}'")
        return {"from": reply.phone_raw, "lead_id": lead.id, "status": "unsubscribed", "cancelled_actions": cancelled}

    # Any other reply = engagement: log it and rescore (+10 per reply).
    db.add(LeadEvent(lead=lead, event_type="message_replied", source="whatsapp",
                     external_id=reply.message_id, payload={"text": reply.text}, created_at=now))
    lead.last_activity_at = now
    db.flush()
    rescore(lead, now=now)
    db.commit()
    return {"from": reply.phone_raw, "lead_id": lead.id, "status": "reply_logged", "new_score": lead.score}
