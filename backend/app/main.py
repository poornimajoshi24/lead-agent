"""FastAPI app. Run: uvicorn app.main:app --reload  (from the backend/ folder)."""
import threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import BackgroundTasks, Body, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config
from . import db as dbmod
from .agent import has_open_action, run_agent, supersede_agent_suggestions
from .db import Base, SessionLocal, engine, get_db
from .ingest import PayloadError, detect_format, ingest_lead, parse_payload
from .actions import ActionError, approve_action, reject_action
from .models import ActionLog, Lead, PolicyRule
from .policy import check_policy
from .replies import handle_reply, parse_replies
from .scoring import breakdown_text, priority_label
from .seed import seed_policy_rules


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Simple on purpose: create tables on startup. Next step would be Alembic migrations.
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_policy_rules(db)
    yield


app = FastAPI(title="Lead Agent API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://localhost:3000"],
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"status": "ok"}


# ------------------------------------------------------------------ 1. lead intake
@app.get("/webhooks/leads", response_class=PlainTextResponse)
def meta_verify(mode: str = Query(None, alias="hub.mode"),
                token: str = Query(None, alias="hub.verify_token"),
                challenge: str = Query(None, alias="hub.challenge")):
    """Meta calls this once when you register the webhook; we echo the challenge back."""
    if mode == "subscribe" and token == config.META_VERIFY_TOKEN:
        return challenge or ""
    raise HTTPException(403, "verification failed")


@app.post("/webhooks/leads")
def receive_leads(background: BackgroundTasks, payload: dict = Body(...), db: Session = Depends(get_db)):
    fmt = detect_format(payload)
    if fmt is None:
        raise HTTPException(422, "unknown payload: expected Meta Lead Ads or Google Ads lead form format")

    if fmt == "google" and config.GOOGLE_WEBHOOK_KEY:
        # Google's own docs sample spells it "Google_key" sometimes, so accept both.
        key = payload.get("google_key") or payload.get("Google_key")
        if key != config.GOOGLE_WEBHOOK_KEY:
            raise HTTPException(401, "invalid google_key")

    try:
        fmt, leads, skipped = parse_payload(payload)
    except PayloadError as e:
        raise HTTPException(422, str(e))

    results = [ingest_lead(db, nl).__dict__ for nl in leads]
    if config.AUTO_RUN_AGENT:
        for r in results:
            if r["status"] in ("created", "merged"):
                background.add_task(_agent_in_background, r["lead_id"], r["status"] == "merged")
    return {"format": fmt, "received": len(leads), "results": results, "skipped": skipped}


_lead_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()
_agent_slots = threading.BoundedSemaphore(config.AGENT_MAX_CONCURRENT)


def _agent_in_background(lead_id: int, new_info: bool = False) -> None:
    """Runs after the webhook has answered (Meta/Google expect a fast 200).
    Uses its own DB session because the request's session is already closed.
    A per-lead lock stops two webhooks for the same person (e.g. Meta + Google a second
    apart) from running the agent twice. (Several servers would need a DB lock instead.)"""
    with _locks_guard:
        lock = _lead_locks.setdefault(lead_id, threading.Lock())
    with lock, _agent_slots:  # one run per lead, and at most N runs talking to the LLM at once
        with dbmod.SessionLocal() as db:
            if new_info:  # same person sent more info: redo the agent's suggestion (not human-touched ones)
                supersede_agent_suggestions(db, lead_id)
            if not has_open_action(db, lead_id):
                run_agent(db, lead_id)


# ------------------------------------------------------------------ 8. STOP handling
@app.post("/webhooks/whatsapp-reply")
def whatsapp_reply(payload: dict = Body(...), db: Session = Depends(get_db)):
    """A lead replied on WhatsApp. 'STOP' -> unsubscribed + every pending action cancelled.
    Always answers 200 (WhatsApp retries on errors), with what happened per message."""
    return {"results": [handle_reply(db, r) for r in parse_replies(payload)]}


# ------------------------------------------------------------------ 6. the agent
@app.post("/leads/{lead_id}/run-agent")
def run_agent_now(lead_id: int, db: Session = Depends(get_db)):
    """Run the agent for one lead right now and return its decision + step-by-step trace."""
    if not db.get(Lead, lead_id):
        raise HTTPException(404, "lead not found")
    run = run_agent(db, lead_id)
    a = run.action
    return {"mode": run.mode, "fallback_reason": run.fallback_reason, "steps": run.steps,
            "action": {"id": a.id, "action_type": a.action_type, "channel": a.channel, "status": a.status,
                       "message": a.message, "reason": a.reason, "policy": a.policy_checks}}


# ------------------------------------------------------------------ read APIs (dashboard uses these)
def lead_summary(lead: Lead) -> dict:
    prefs = lead.preferences
    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "phone": lead.phone,
        "email": lead.email,
        "city": lead.city,
        "source": lead.source,
        "sources": lead.sources,
        "platform": lead.platform,
        "campaign": lead.campaign,
        "stage": lead.stage,
        "score": lead.score,
        "priority": priority_label(lead.score),
        "score_summary": breakdown_text(lead.score_breakdown or []),
        "latest_action": _latest_action(lead),
        "suspicious_input": any(e.event_type == "suspicious_input" for e in lead.events),
        "opted_out": bool(prefs and prefs.opted_out),
        "whatsapp_consent": bool(prefs and prefs.whatsapp_consent),
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "last_activity_at": lead.last_activity_at.isoformat() if lead.last_activity_at else None,
    }


def _latest_action(lead: Lead):
    if not lead.actions:
        return None
    a = max(lead.actions, key=lambda x: (x.created_at, x.id))
    return {"id": a.id, "action_type": a.action_type, "status": a.status}


@app.get("/leads")
def list_leads(db: Session = Depends(get_db)):
    leads = db.scalars(select(Lead).order_by(Lead.score.desc(), Lead.last_activity_at.desc())).all()
    return [lead_summary(l) for l in leads]


@app.get("/leads/{lead_id}")
def get_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404, "lead not found")
    return {
        **lead_summary(lead),
        "form_answers": lead.form_answers,
        "score_breakdown": lead.score_breakdown,
        "events": [{"id": e.id, "type": e.event_type, "source": e.source, "external_id": e.external_id,
                    "payload": e.payload, "created_at": e.created_at.isoformat()} for e in lead.events],
        "actions": [action_dict(a) for a in lead.actions],
    }


@app.get("/leads/{lead_id}/policy-check")
def policy_check(lead_id: int, channel: str, db: Session = Depends(get_db)):
    """Dry run: would this channel be allowed right now, and why?"""
    return check_policy(db, lead_id, channel).to_dict()


# ------------------------------------------------------------------ 9. dashboard: numbers + approve / reject
@app.get("/stats")
def stats(db: Session = Depends(get_db)):
    count = lambda q: db.scalar(select(func.count()).select_from(q.subquery()))
    return {
        "total_leads": count(select(Lead.id)),
        "hot_leads": count(select(Lead.id).where(Lead.score >= config.HOT_LEAD_THRESHOLD)),
        "actions_pending": count(select(ActionLog.id).where(ActionLog.status == "pending_approval")),
        "blocked_by_policy": count(select(ActionLog.id).where(ActionLog.status == "blocked")),
    }


class ApproveBody(BaseModel):
    message: Optional[str] = None  # the human may edit the draft before approving


def action_dict(a: ActionLog) -> dict:
    return {"id": a.id, "lead_id": a.lead_id, "action_type": a.action_type, "channel": a.channel,
            "status": a.status, "message": a.message, "reason": a.reason, "decided_by": a.decided_by,
            "policy_checks": a.policy_checks, "details": a.details,
            "scheduled_for": a.scheduled_for.isoformat() if a.scheduled_for else None,
            "executed_at": a.executed_at.isoformat() if a.executed_at else None,
            "created_at": a.created_at.isoformat()}


@app.post("/actions/{action_id}/approve")
def approve(action_id: int, body: Optional[ApproveBody] = None, db: Session = Depends(get_db)):
    """Human approves. Policy is checked again; the send is SIMULATED (only logged)."""
    a = db.get(ActionLog, action_id)
    if a is None:
        raise HTTPException(404, "action not found")
    if body and body.message and a.status == "pending_approval":
        a.message = body.message
        a.details = {**(a.details or {}), "edited_by_human": True}
    try:
        return action_dict(approve_action(db, action_id))
    except ActionError as e:
        db.rollback()  # don't keep a human edit that broke a guardrail
        raise HTTPException(409, str(e))


@app.post("/actions/{action_id}/reject")
def reject(action_id: int, db: Session = Depends(get_db)):
    if db.get(ActionLog, action_id) is None:
        raise HTTPException(404, "action not found")
    try:
        return action_dict(reject_action(db, action_id))
    except ActionError as e:
        raise HTTPException(409, str(e))


# ------------------------------------------------------------------ policy rules (stored as data)
class RuleUpdate(BaseModel):
    enabled: Optional[bool] = None
    params: Optional[dict] = None


def rule_dict(r: PolicyRule) -> dict:
    return {"name": r.name, "description": r.description, "params": r.params, "enabled": r.enabled}


@app.get("/policy-rules")
def list_rules(db: Session = Depends(get_db)):
    return [rule_dict(r) for r in db.scalars(select(PolicyRule).order_by(PolicyRule.id)).all()]


@app.patch("/policy-rules/{name}")
def update_rule(name: str, update: RuleUpdate, db: Session = Depends(get_db)):
    """Change a rule without touching code, e.g. {"params": {"hours": 48}}."""
    rule = db.scalars(select(PolicyRule).where(PolicyRule.name == name)).first()
    if not rule:
        raise HTTPException(404, "rule not found")
    if update.enabled is not None:
        rule.enabled = update.enabled
    if update.params is not None:
        rule.params = {**rule.params, **update.params}
    db.commit()
    return rule_dict(rule)
