from datetime import datetime, timedelta

from sqlalchemy import select

from app.actions import approve_action, cancel_open_actions, propose_action
from app.ingest import ingest_lead, parse_payload
from app.models import ActionLog, Lead, PolicyRule
from app.policy import check_policy
from app.timeutil import utcnow
from tests.conftest import NOW, google_payload


def make_lead(db, consent="Yes", **kw):
    _, leads, _ = parse_payload(google_payload(consent=consent, **kw))
    return db.get(Lead, ingest_lead(db, leads[0], now=NOW).lead_id)


def opt_out(db, lead):
    lead.preferences.opted_out = True
    lead.stage = "unsubscribed"
    db.commit()


# --------------------------------------------------------------- opt-out
def test_opted_out_blocks_every_channel(db):
    lead = make_lead(db)
    opt_out(db, lead)
    for ch in ("email", "whatsapp", "call", "internal"):
        d = check_policy(db, lead.id, ch, now=NOW)
        assert d.outcome == "block", ch
        assert any("opted out" in r for r in d.reasons)
    assert check_policy(db, lead.id, "email", now=NOW).suggested_channels == []


def test_agent_cannot_skip_policy_blocked_action_is_stored_as_blocked(db):
    lead = make_lead(db)
    opt_out(db, lead)
    log = propose_action(db, lead.id, "whatsapp_message", "Hi!", "LLM says send it", now=NOW)
    assert log.status == "blocked"
    assert log.policy_checks["outcome"] == "block"


def test_stop_after_proposal_blocks_on_approval(db):
    lead = make_lead(db)
    log = propose_action(db, lead.id, "whatsapp_message", "Hi! Reply STOP to opt out.", "follow up", now=NOW)
    assert log.status == "pending_approval"
    opt_out(db, lead)  # lead replies STOP before a human approves
    assert approve_action(db, log.id, now=NOW).status == "blocked"


def test_cancel_open_actions(db):
    lead = make_lead(db)
    propose_action(db, lead.id, "email_followup", "Hi", "x", now=NOW)
    propose_action(db, lead.id, "call_task", None, "x", now=NOW)
    assert cancel_open_actions(db, lead.id, "lead replied STOP") == 2
    assert {a.status for a in db.scalars(select(ActionLog)).all()} == {"cancelled"}


# --------------------------------------------------------------- 24h cooldown
def test_contacted_in_last_24h_is_blocked(db):
    lead = make_lead(db)
    first = propose_action(db, lead.id, "email_followup", "Hi", "first touch", now=NOW)
    approve_action(db, first.id, now=NOW)
    assert first.status == "executed"

    d = check_policy(db, lead.id, "call", now=NOW + timedelta(hours=2))
    assert d.outcome == "block"
    assert any("already contacted" in r for r in d.reasons)


def test_cooldown_ends_after_24h(db):
    lead = make_lead(db)
    first = propose_action(db, lead.id, "email_followup", "Hi", "first touch", now=NOW)
    approve_action(db, first.id, now=NOW)
    assert check_policy(db, lead.id, "call", now=NOW + timedelta(hours=25)).outcome == "allow"


def test_internal_routing_is_not_a_contact(db):
    lead = make_lead(db)
    first = propose_action(db, lead.id, "email_followup", "Hi", "x", now=NOW)
    approve_action(db, first.id, now=NOW)
    assert check_policy(db, lead.id, "internal", now=NOW + timedelta(hours=1)).outcome == "allow"


# --------------------------------------------------------------- WhatsApp consent
def test_no_whatsapp_consent_blocks_whatsapp_only(db):
    lead = make_lead(db, consent="No")
    d = check_policy(db, lead.id, "whatsapp", now=NOW)
    assert d.outcome == "block"
    assert "whatsapp" not in d.suggested_channels
    assert set(d.suggested_channels) == {"call", "email"}
    assert check_policy(db, lead.id, "email", now=NOW).outcome == "allow"
    assert check_policy(db, lead.id, "call", now=NOW).outcome == "allow"


def test_whatsapp_allowed_with_consent(db):
    lead = make_lead(db, consent="Yes")
    assert check_policy(db, lead.id, "whatsapp", now=NOW).outcome == "allow"


# --------------------------------------------------------------- quiet hours
def test_quiet_hours_reschedules_to_9am_ist(db):
    lead = make_lead(db)
    late_night = datetime(2026, 12, 9, 17, 0)  # 22:30 IST
    d = check_policy(db, lead.id, "whatsapp", now=late_night)
    assert d.outcome == "reschedule"
    assert d.scheduled_for == datetime(2026, 12, 10, 3, 30)  # 09:00 IST next day, in UTC


def test_early_morning_reschedules_same_day(db):
    lead = make_lead(db)
    d = check_policy(db, lead.id, "email", now=datetime(2026, 12, 9, 0, 30))  # 06:00 IST
    assert d.outcome == "reschedule"
    assert d.scheduled_for == datetime(2026, 12, 9, 3, 30)


def test_quiet_hours_never_beat_a_block(db):
    lead = make_lead(db, consent="No")
    d = check_policy(db, lead.id, "whatsapp", now=datetime(2026, 12, 9, 17, 0))
    assert d.outcome == "block" and d.scheduled_for is None


# --------------------------------------------------------------- rules are data
def test_rules_can_change_without_code(db):
    lead = make_lead(db)
    late_night = datetime(2026, 12, 9, 17, 0)
    assert check_policy(db, lead.id, "email", now=late_night).outcome == "reschedule"

    rule = db.scalars(select(PolicyRule).where(PolicyRule.name == "quiet_hours")).one()
    rule.enabled = False
    db.commit()
    assert check_policy(db, lead.id, "email", now=late_night).outcome == "allow"


def test_cooldown_hours_come_from_db(db):
    lead = make_lead(db)
    first = propose_action(db, lead.id, "email_followup", "Hi", "x", now=NOW)
    approve_action(db, first.id, now=NOW)
    rule = db.scalars(select(PolicyRule).where(PolicyRule.name == "contact_cooldown")).one()
    rule.params = {"hours": 48}
    db.commit()
    assert check_policy(db, lead.id, "call", now=NOW + timedelta(hours=30)).outcome == "block"


def test_unknown_lead_and_channel_are_blocked(db):
    assert check_policy(db, 999, "email", now=NOW).outcome == "block"
    lead = make_lead(db)
    assert check_policy(db, lead.id, "sms", now=NOW).outcome == "block"
