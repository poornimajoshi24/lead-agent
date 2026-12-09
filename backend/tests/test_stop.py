"""STOP handling: the demo's 'wow' moment."""
from app.actions import propose_action
from app.agent import run_agent
from app.models import ActionLog, Lead
from app.policy import check_policy
from tests.conftest import NOW, google_payload


def wa_payload(phone="919876543210", text="STOP", msg_id="wamid.1"):
    """Real WhatsApp Cloud API webhook shape."""
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA_ID", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550000000", "phone_number_id": "PHONE_ID"},
        "contacts": [{"profile": {"name": "Rahul"}, "wa_id": phone}],
        "messages": [{"from": phone, "id": msg_id, "timestamp": "1765267200", "type": "text", "text": {"body": text}}]}}]}]}


def new_lead(client, lead_id="g-1"):
    return client.post("/webhooks/leads", json=google_payload(lead_id=lead_id)).json()["results"][0]["lead_id"]


def test_stop_unsubscribes_and_cancels_pending_actions(client, db):
    lead_id = new_lead(client)  # agent auto-runs -> 1 pending action
    propose_action(db, lead_id, "email_followup", "Hi", "extra", now=NOW)
    assert db.query(ActionLog).filter_by(lead_id=lead_id, status="pending_approval").count() == 2

    r = client.post("/webhooks/whatsapp-reply", json=wa_payload(text="STOP")).json()["results"][0]
    assert r == {"from": "919876543210", "lead_id": lead_id, "status": "unsubscribed", "cancelled_actions": 2}

    lead = db.get(Lead, lead_id)
    assert lead.stage == "unsubscribed" and lead.preferences.opted_out is True
    assert {a.status for a in lead.actions} == {"cancelled"}
    assert "opted_out" in [e.event_type for e in lead.events]


def test_after_stop_agent_is_blocked_next_time(client, db):
    lead_id = new_lead(client)
    client.post("/webhooks/whatsapp-reply", json=wa_payload())
    run = run_agent(db, lead_id, now=NOW)
    assert run.action.action_type == "no_action"
    for ch in ("whatsapp", "email", "call", "internal"):
        assert check_policy(db, lead_id, ch, now=NOW).outcome == "block"
    # even a forced proposal is stored as blocked
    assert propose_action(db, lead_id, "whatsapp_message", "hi", "forced", now=NOW).status == "blocked"


def test_stop_variants_and_simple_demo_shape(client, db):
    for i, word in enumerate(["stop", "Stop.", "UNSUBSCRIBE", " opt out "]):
        lead_id = new_lead(client, lead_id=f"g-{i}")
        db.get(Lead, lead_id).preferences.opted_out = False
        db.commit()
        r = client.post("/webhooks/whatsapp-reply", json={"from": "+91 98765 43210", "text": word}).json()
        assert r["results"][0]["status"] == "unsubscribed", word


def test_normal_reply_is_engagement_not_stop(client, db):
    lead_id = new_lead(client)
    before = db.get(Lead, lead_id).score
    r = client.post("/webhooks/whatsapp-reply", json=wa_payload(text="Yes, Saturday works. Don't stop now!")).json()
    assert r["results"][0]["status"] == "reply_logged"
    assert r["results"][0]["new_score"] > before
    assert db.get(Lead, lead_id).preferences.opted_out is False


def test_unknown_number_and_duplicate_message(client):
    r = client.post("/webhooks/whatsapp-reply", json=wa_payload(phone="919000000000")).json()
    assert r["results"][0]["status"] == "unknown_sender"
    new_lead(client)
    client.post("/webhooks/whatsapp-reply", json=wa_payload(text="hello", msg_id="wamid.X"))
    again = client.post("/webhooks/whatsapp-reply", json=wa_payload(text="hello", msg_id="wamid.X")).json()
    assert again["results"][0]["status"] == "duplicate_ignored"


def test_new_form_fill_after_stop_does_not_resubscribe(client, db):
    lead_id = new_lead(client, lead_id="g-a")
    client.post("/webhooks/whatsapp-reply", json=wa_payload())
    client.post("/webhooks/leads", json=google_payload(lead_id="g-b"))  # same person fills a form again
    assert db.get(Lead, lead_id).preferences.opted_out is True
