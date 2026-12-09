from datetime import datetime

from app import config
from tests.conftest import google_payload, meta_payload


def test_google_lead_is_cleaned_and_scored(client):
    r = client.post("/webhooks/leads", json=google_payload(lead_id="g-1"))
    assert r.status_code == 200
    body = r.json()
    assert body["format"] == "google" and body["results"][0]["status"] == "created"

    lead = client.get(f"/leads/{body['results'][0]['lead_id']}").json()
    assert lead["phone"] == "+919876543210"
    assert lead["email"] == "rahul@gmail.com"
    assert lead["platform"] == "google_search"
    assert lead["campaign"] == "Search - 2BHK Pune"
    assert lead["whatsapp_consent"] is True
    assert 0 < lead["score"] <= 100
    assert lead["score_breakdown"][0]["factor"] == "source"


def test_google_video_lead_detected_by_creative_id(client):
    r = client.post("/webhooks/leads", json=google_payload(lead_id="g-2", creative_id="999", campaign_id="21003"))
    lead = client.get(f"/leads/{r.json()['results'][0]['lead_id']}").json()
    assert lead["platform"] == "google_video_discovery"


def test_meta_lead(client):
    r = client.post("/webhooks/leads", json=meta_payload())
    body = r.json()
    assert body["format"] == "meta" and body["received"] == 1
    lead = client.get(f"/leads/{body['results'][0]['lead_id']}").json()
    assert lead["platform"] == "instagram"
    assert lead["created_at"].startswith("2026-12-09T08:00")
    assert lead["whatsapp_consent"] is False


def test_meta_webhook_without_lead_data_is_skipped_not_crashed(client):
    p = meta_payload()
    del p["entry"][0]["changes"][0]["value"]["lead"]
    body = client.post("/webhooks/leads", json=p).json()
    assert body["received"] == 0 and len(body["skipped"]) == 1


def test_same_person_both_sources_via_api(client):
    client.post("/webhooks/leads", json=meta_payload(leadgen_id="m-9"))
    r = client.post("/webhooks/leads", json=google_payload(lead_id="g-9"))
    assert r.json()["results"][0]["status"] == "merged"
    leads = client.get("/leads").json()
    assert len(leads) == 1 and set(leads[0]["sources"]) == {"meta", "google"}


def test_unknown_payload_rejected(client):
    assert client.post("/webhooks/leads", json={"hello": "world"}).status_code == 422


def test_wrong_google_key_rejected(client, monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_WEBHOOK_KEY", "secret")
    assert client.post("/webhooks/leads", json=google_payload()).status_code == 401
    ok = google_payload(lead_id="g-2")
    ok["google_key"] = "secret"
    assert client.post("/webhooks/leads", json=ok).status_code == 200


def test_meta_verification_handshake(client):
    r = client.get("/webhooks/leads", params={"hub.mode": "subscribe", "hub.verify_token": config.META_VERIFY_TOKEN,
                                              "hub.challenge": "12345"})
    assert r.status_code == 200 and r.text == "12345"
    assert client.get("/webhooks/leads", params={"hub.mode": "subscribe", "hub.verify_token": "wrong",
                                                 "hub.challenge": "1"}).status_code == 403


def test_leads_sorted_by_score(client):
    client.post("/webhooks/leads", json=meta_payload(leadgen_id="m-1", phone="9000000001", email="a@x.com",
                                                     created_time="2026-11-01T08:00:00+0000"))
    client.post("/webhooks/leads", json=google_payload(lead_id="g-1", phone="9000000002", email="b@x.com"))
    scores = [l["score"] for l in client.get("/leads").json()]
    assert scores == sorted(scores, reverse=True)


def test_policy_rules_editable_via_api(client):
    r = client.patch("/policy-rules/contact_cooldown", json={"params": {"hours": 48}})
    assert r.json()["params"]["hours"] == 48
    names = [x["name"] for x in client.get("/policy-rules").json()]
    assert names == ["opt_out_block", "contact_cooldown", "whatsapp_consent_required", "quiet_hours"]
