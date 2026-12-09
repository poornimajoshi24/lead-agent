from app.models import ActionLog
from tests.conftest import google_payload, meta_payload


def lead_with_action(client, lead_id="g-1", **kw):
    lid = client.post("/webhooks/leads", json=google_payload(lead_id=lead_id, **kw)).json()["results"][0]["lead_id"]
    return lid, client.get(f"/leads/{lid}").json()["actions"][0]


def test_stats(client):
    lead_with_action(client, "g-1")
    lead_with_action(client, "g-2", phone="9123456789", email="b@x.com")
    s = client.get("/stats").json()
    assert s["total_leads"] == 2 and s["actions_pending"] == 2
    assert s["hot_leads"] >= 1 and s["blocked_by_policy"] == 0


def test_approve_executes_and_is_logged(client):
    client.patch("/policy-rules/quiet_hours", json={"enabled": False})  # real clock here: avoid 9pm-9am
    lid, action = lead_with_action(client)
    r = client.post(f"/actions/{action['id']}/approve").json()
    assert r["status"] == "executed" and r["executed_at"]
    lead = client.get(f"/leads/{lid}").json()
    assert lead["stage"] == "contacted"
    assert "message_sent" in [e["type"] for e in lead["events"]]


def test_human_can_edit_draft_before_approving(client, db):
    _, action = lead_with_action(client)
    client.post(f"/actions/{action['id']}/approve", json={"message": "Edited by Priya"})
    a = db.get(ActionLog, action["id"])
    assert a.message == "Edited by Priya" and a.details["edited_by_human"] is True


def test_reject_and_double_approve(client):
    _, action = lead_with_action(client)
    assert client.post(f"/actions/{action['id']}/reject").json()["status"] == "rejected"
    assert client.post(f"/actions/{action['id']}/approve").status_code == 409
    assert client.post("/actions/999/approve").status_code == 404


def test_lead_list_shows_latest_action(client):
    lead_with_action(client)
    row = client.get("/leads").json()[0]
    assert row["latest_action"]["status"] == "pending_approval"
