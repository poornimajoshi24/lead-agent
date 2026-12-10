"""Actions. Every action goes through propose_action(), which ALWAYS runs the policy
layer first. There is no other way to create an action, so the agent cannot skip it.

Sends are simulated: "executed" means it was logged, nothing is really sent.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .guardrails import check_message
from .models import ActionLog, Lead, LeadEvent
from .policy import check_policy
from .timeutil import utcnow

ACTION_CHANNEL = {
    "email_followup": "email",
    "whatsapp_message": "whatsapp",
    "call_task": "call",  # "call within 10 mins" task for a sales rep
    "route_to_team": "internal",
}

OPEN_STATUSES = ("pending_approval", "scheduled")


class ActionError(ValueError):
    pass


def propose_action(db: Session, lead_id: int, action_type: str, message: Optional[str], reason: str,
                   decided_by: str = "agent", details: Optional[dict] = None,
                   now: Optional[datetime] = None) -> ActionLog:
    if action_type not in ACTION_CHANNEL:
        raise ActionError(f"unknown action_type '{action_type}'")
    channel = ACTION_CHANNEL[action_type]
    decision = check_policy(db, lead_id, channel, now=now)
    problems = check_message(channel, message)  # message guardrails, whoever wrote the draft

    # Allowed actions wait for a human (human-in-the-loop); blocked ones are logged with the reason.
    status = "blocked" if decision.outcome == "block" or problems else "pending_approval"
    checks = decision.to_dict()
    if problems:
        checks["guardrail_problems"] = problems
        checks["reasons"] = checks["reasons"] + [f"message guardrail: {p}" for p in problems]
    log = ActionLog(
        lead_id=lead_id, action_type=action_type, channel=channel, status=status,
        message=message, reason=reason, decided_by=decided_by,
        policy_checks=checks, details=details or {},
        scheduled_for=decision.scheduled_for,
        created_at=now or utcnow(),
    )
    db.add(log)
    db.commit()
    return log


def approve_action(db: Session, action_id: int, now: Optional[datetime] = None) -> ActionLog:
    """Human approved. Policy is checked AGAIN, because things may have changed since the
    proposal (e.g. the lead replied STOP in between)."""
    now = now or utcnow()
    log = db.get(ActionLog, action_id)
    if log is None:
        raise ActionError("action not found")
    if log.status != "pending_approval":
        raise ActionError(f"action is '{log.status}', only pending actions can be approved")

    decision = check_policy(db, log.lead_id, log.channel, now=now)
    problems = check_message(log.channel, log.message)
    log.policy_checks = {**decision.to_dict(), **({"guardrail_problems": problems} if problems else {})}
    if problems:
        raise ActionError("message breaks a guardrail: " + "; ".join(problems))
    if decision.outcome == "block":
        log.status = "blocked"
    elif decision.outcome == "reschedule":
        log.status = "scheduled"
        log.scheduled_for = decision.scheduled_for
    else:
        _execute(db, log, now)
    db.commit()
    return log


def _execute(db: Session, log: ActionLog, now: datetime) -> None:
    """SIMULATED send: we only record it. No real email/WhatsApp/call happens."""
    log.status = "executed"
    log.executed_at = now
    lead = db.get(Lead, log.lead_id)
    db.add(LeadEvent(lead=lead, event_type="message_sent", source="system",
                     payload={"action_id": log.id, "channel": log.channel, "simulated": True},
                     created_at=now))
    if lead and lead.stage == "new" and log.channel != "internal":
        lead.stage = "contacted"


def run_due_scheduled(db: Session, now: Optional[datetime] = None) -> int:
    """Send scheduled actions whose time has come (policy re-checked). Returns how many ran."""
    now = now or utcnow()
    due = db.scalars(select(ActionLog).where(ActionLog.status == "scheduled",
                                             ActionLog.scheduled_for <= now)).all()
    ran = 0
    for log in due:
        decision = check_policy(db, log.lead_id, log.channel, now=now)
        log.policy_checks = decision.to_dict()
        if decision.outcome == "allow":
            _execute(db, log, now)
            ran += 1
        elif decision.outcome == "block":
            log.status = "blocked"
    db.commit()
    return ran


def reject_action(db: Session, action_id: int) -> ActionLog:
    log = db.get(ActionLog, action_id)
    if log is None:
        raise ActionError("action not found")
    if log.status not in OPEN_STATUSES:
        raise ActionError(f"action is '{log.status}', can't reject it")
    log.status = "rejected"
    db.commit()
    return log


def cancel_open_actions(db: Session, lead_id: int, reason: str) -> int:
    """Used by STOP handling: cancel everything still waiting for this lead."""
    open_actions = db.scalars(select(ActionLog).where(ActionLog.lead_id == lead_id,
                                                      ActionLog.status.in_(OPEN_STATUSES))).all()
    for log in open_actions:
        log.status = "cancelled"
        log.details = {**(log.details or {}), "cancel_reason": reason}
    db.commit()
    return len(open_actions)
