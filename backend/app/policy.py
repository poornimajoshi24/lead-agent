"""Policy layer: plain Python checks that run before EVERY action.

The LLM never decides whether an action is allowed. It can only *propose* an action;
actions.propose_action() always runs check_policy() and stores whatever it says.

Outcomes:
  allow       -> action can go to a human for approval
  reschedule  -> allowed, but only after quiet hours end (scheduled_for is set)
  block       -> not allowed; the reason is stored in action_log
"""
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ActionLog, Lead, PolicyRule
from .timeutil import local_to_utc, utc_to_local, utcnow

CONTACT_CHANNELS = {"email", "whatsapp", "call"}  # channels that reach the customer
ALL_CHANNELS = CONTACT_CHANNELS | {"internal"}  # internal = route to a sales team


@dataclass
class PolicyCheck:
    rule: str
    passed: bool
    detail: str
    effect: str = "block"  # what happens if it fails: block | reschedule


@dataclass
class PolicyDecision:
    lead_id: int
    channel: str
    outcome: str  # allow | reschedule | block
    checks: list[PolicyCheck] = field(default_factory=list)
    scheduled_for: Optional[datetime] = None
    suggested_channels: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.outcome != "block"

    @property
    def reasons(self) -> list[str]:
        return [c.detail for c in self.checks if not c.passed]

    def to_dict(self) -> dict:
        return {
            "lead_id": self.lead_id,
            "channel": self.channel,
            "outcome": self.outcome,
            "reasons": self.reasons,
            "scheduled_for": self.scheduled_for.isoformat() if self.scheduled_for else None,
            "suggested_channels": self.suggested_channels,
            "checks": [asdict(c) for c in self.checks],
        }


def load_rules(db: Session) -> dict[str, PolicyRule]:
    return {r.name: r for r in db.scalars(select(PolicyRule)).all()}


def _rule_on(rules: dict, name: str) -> Optional[PolicyRule]:
    rule = rules.get(name)
    return rule if rule and rule.enabled else None


# ------------------------------------------------------------------ individual checks
def _check_opt_out(lead: Lead, rules) -> PolicyCheck:
    if not _rule_on(rules, "opt_out_block"):
        return PolicyCheck("opt_out_block", True, "rule disabled")
    prefs = lead.preferences
    if (prefs and prefs.opted_out) or lead.stage == "unsubscribed":
        return PolicyCheck("opt_out_block", False, "lead has opted out: every action is blocked")
    return PolicyCheck("opt_out_block", True, "lead has not opted out")


def _check_contact_detail(lead: Lead, channel: str) -> PolicyCheck:
    """Built-in check (not a configurable rule): we need an address to use the channel."""
    if channel == "email" and not lead.email:
        return PolicyCheck("has_contact_detail", False, "no valid email address on file")
    if channel in ("whatsapp", "call") and not lead.phone:
        return PolicyCheck("has_contact_detail", False, "no valid phone number on file")
    return PolicyCheck("has_contact_detail", True, f"contact detail present for {channel}")


def _check_whatsapp_consent(lead: Lead, channel: str, rules) -> PolicyCheck:
    if channel != "whatsapp":
        return PolicyCheck("whatsapp_consent_required", True, "not a WhatsApp action")
    if not _rule_on(rules, "whatsapp_consent_required"):
        return PolicyCheck("whatsapp_consent_required", True, "rule disabled")
    if lead.preferences and lead.preferences.whatsapp_consent:
        return PolicyCheck("whatsapp_consent_required", True, "lead gave WhatsApp consent")
    return PolicyCheck("whatsapp_consent_required", False,
                       "no WhatsApp consent: use email or a call instead")


def _check_cooldown(db: Session, lead: Lead, channel: str, rules, now: datetime) -> PolicyCheck:
    rule = _rule_on(rules, "contact_cooldown")
    if channel not in CONTACT_CHANNELS:
        return PolicyCheck("contact_cooldown", True, "internal action, not a customer contact")
    if not rule:
        return PolicyCheck("contact_cooldown", True, "rule disabled")
    hours = rule.params.get("hours", 24)
    since = now - timedelta(hours=hours)
    last = db.scalars(
        select(ActionLog)
        .where(ActionLog.lead_id == lead.id,
               ActionLog.status == "executed",
               ActionLog.channel.in_(CONTACT_CHANNELS),
               ActionLog.executed_at >= since)
        .order_by(ActionLog.executed_at.desc())
    ).first()
    if last:
        ago = (now - last.executed_at).total_seconds() / 3600
        return PolicyCheck("contact_cooldown", False,
                           f"already contacted via {last.channel} {ago:.1f}h ago (limit: 1 per {hours}h)")
    return PolicyCheck("contact_cooldown", True, f"not contacted in the last {hours}h")


def _check_quiet_hours(channel: str, rules, now: datetime) -> tuple[PolicyCheck, Optional[datetime]]:
    rule = _rule_on(rules, "quiet_hours")
    if channel not in CONTACT_CHANNELS:
        return PolicyCheck("quiet_hours", True, "internal action, quiet hours don't apply", "reschedule"), None
    if not rule:
        return PolicyCheck("quiet_hours", True, "rule disabled", "reschedule"), None
    start, end = rule.params.get("start_hour", 21), rule.params.get("end_hour", 9)
    tz = rule.params.get("timezone", "Asia/Kolkata")
    local = utc_to_local(now, tz)
    h = local.hour
    quiet = (h >= start or h < end) if start > end else (start <= h < end)
    if not quiet:
        return PolicyCheck("quiet_hours", True, f"{local:%H:%M} local time is outside quiet hours",
                           "reschedule"), None
    next_ok = local.replace(hour=end, minute=0, second=0, microsecond=0)
    if next_ok <= local:
        next_ok += timedelta(days=1)
    return (PolicyCheck("quiet_hours", False,
                        f"{local:%H:%M} is inside quiet hours ({start}:00-{end}:00): "
                        f"scheduled for {next_ok:%d %b %H:%M}", "reschedule"),
            local_to_utc(next_ok))


# ------------------------------------------------------------------ main entry point
def check_policy(db: Session, lead_id: int, channel: str, now: Optional[datetime] = None) -> PolicyDecision:
    now = now or utcnow()
    if channel not in ALL_CHANNELS:
        return PolicyDecision(lead_id, channel, "block",
                              [PolicyCheck("valid_channel", False, f"unknown channel '{channel}'")])
    lead = db.get(Lead, lead_id)
    if lead is None:
        return PolicyDecision(lead_id, channel, "block",
                              [PolicyCheck("lead_exists", False, "lead not found")])

    rules = load_rules(db)
    # Run ALL checks (not just until the first failure) so the dashboard can show the full picture.
    checks = [
        _check_opt_out(lead, rules),
        _check_contact_detail(lead, channel) if channel in CONTACT_CHANNELS
        else PolicyCheck("has_contact_detail", True, "internal action"),
        _check_whatsapp_consent(lead, channel, rules),
        _check_cooldown(db, lead, channel, rules, now),
    ]
    quiet_check, scheduled_for = _check_quiet_hours(channel, rules, now)
    checks.append(quiet_check)

    if any(not c.passed and c.effect == "block" for c in checks):
        outcome, scheduled_for = "block", None
    elif not quiet_check.passed:
        outcome = "reschedule"
    else:
        outcome = "allow"

    return PolicyDecision(lead_id, channel, outcome, checks, scheduled_for,
                          suggested_channels=allowed_channels(db, lead, rules))


def allowed_channels(db: Session, lead: Lead, rules=None) -> list[str]:
    """Contact channels that are not permanently ruled out for this lead
    (ignores timing rules). Given to the agent so it picks a legal channel."""
    rules = rules if rules is not None else load_rules(db)
    if not _check_opt_out(lead, rules).passed:
        return []
    out = []
    for ch in ("whatsapp", "call", "email"):
        if _check_contact_detail(lead, ch).passed and _check_whatsapp_consent(lead, ch, rules).passed:
            out.append(ch)
    return out
