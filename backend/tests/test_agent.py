"""Agent tests with a scripted fake LLM (no network, no API key)."""
import json
from datetime import datetime

from app.agent import TOOLS, run_agent
from app.ingest import ingest_lead, parse_payload
from app.llm import LLMError
from app.models import Lead
from tests.conftest import NOW, google_payload


class FakeLLM:
    """Replays a fixed list of replies. A reply can also be an Exception to raise."""
    enabled = True

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        assert tools == TOOLS
        r = self.replies.pop(0) if self.replies else tool("get_lead", lead_id=1)
        if isinstance(r, Exception):
            raise r
        return r


def tool(name, **args):
    return {"content": f"calling {name}", "tool_calls": [
        {"id": f"c_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def make_lead(db, **kw):
    _, leads, _ = parse_payload(google_payload(**kw))
    return db.get(Lead, ingest_lead(db, leads[0], now=NOW).lead_id)


WA = dict(action_type="whatsapp_message", channel="whatsapp",
          message_draft="Hi Rahul! Want a site visit? Reply STOP to opt out.", reason="warm lead with consent")


def test_llm_happy_path_saves_pending_action_with_trace(db):
    lead = make_lead(db, consent="Yes")
    llm = FakeLLM([tool("get_lead", lead_id=lead.id), tool("get_score", lead_id=lead.id),
                   tool("check_policy", lead_id=lead.id, channel="whatsapp"),
                   tool("propose_action", lead_id=lead.id, **WA)])
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    assert run.mode == "llm" and llm.calls == 4
    assert run.action.status == "pending_approval" and run.action.action_type == "whatsapp_message"
    assert [s["tool"] for s in run.action.details["steps"]] == ["get_lead", "get_score", "check_policy", "propose_action"]
    assert run.action.decided_by == "llm"


def test_blocked_proposal_is_returned_to_llm_which_picks_another_channel(db):
    lead = make_lead(db, consent="No")
    llm = FakeLLM([tool("propose_action", lead_id=lead.id, **WA),
                   tool("propose_action", lead_id=lead.id, action_type="email_followup", channel="email",
                        message_draft="Hi Rahul, here are the floor plans.", reason="no WhatsApp consent")])
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    first = run.steps[0]["result"]
    assert first["accepted"] is False and "no WhatsApp consent" in first["blocked_by_policy"][0]
    assert run.action.action_type == "email_followup" and run.mode == "llm"


def test_max_5_steps_then_fallback(db):
    lead = make_lead(db)
    llm = FakeLLM([tool("get_lead", lead_id=lead.id)] * 10)  # never proposes
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    assert llm.calls == 5
    assert run.mode == "fallback" and "5-step limit" in run.fallback_reason
    assert run.action.status == "pending_approval"


def test_llm_error_or_timeout_falls_back(db):
    lead = make_lead(db)
    run = run_agent(db, lead.id, llm=FakeLLM([LLMError("timed out after 20s")]), now=NOW)
    assert run.mode == "fallback" and "timed out" in run.fallback_reason
    assert run.action.details["mode"] == "fallback"


def test_invalid_output_is_rejected_by_pydantic(db):
    lead = make_lead(db, consent="Yes")
    bad = dict(WA, channel="email")  # whatsapp action on the email channel
    no_msg = dict(WA, message_draft="")
    llm = FakeLLM([tool("propose_action", lead_id=lead.id, **bad),
                   tool("propose_action", lead_id=lead.id, **no_msg),
                   {"content": "hmm", "tool_calls": [{"id": "x", "function": {"name": "get_lead", "arguments": "{not json"}}]},
                   tool("propose_action", lead_id=lead.id, **WA)])
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    assert "channel must be 'whatsapp'" in run.steps[0]["result"]["error"]
    assert "needs a message_draft" in run.steps[1]["result"]["error"]
    assert "not valid JSON" in run.steps[2]["result"]["error"]
    assert run.mode == "llm" and run.action.action_type == "whatsapp_message"


def test_llm_cannot_touch_another_lead(db):
    lead = make_lead(db)
    llm = FakeLLM([tool("get_lead", lead_id=999), tool("propose_action", lead_id=lead.id, **WA)])
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    assert "only work on lead" in run.steps[0]["result"]["error"]


def test_llm_proposal_for_opted_out_lead_is_blocked_then_fallback_says_no_action(db):
    lead = make_lead(db, consent="Yes")
    lead.preferences.opted_out = True
    db.commit()
    llm = FakeLLM([tool("propose_action", lead_id=lead.id, **WA)] * 5)
    run = run_agent(db, lead.id, llm=llm, now=NOW)
    assert all(s["result"]["accepted"] is False for s in run.steps if s["tool"] == "propose_action")
    assert run.action.action_type == "no_action" and run.action.status == "no_action"


# ------------------------------------------------------------------ fallback rules
def test_no_key_uses_fallback(db):
    lead = make_lead(db)
    run = run_agent(db, lead.id, now=NOW)  # conftest blanks the key
    assert run.mode == "fallback" and run.fallback_reason == "no LLM API key configured"


def test_fallback_hot_lead_gets_call_task(db):
    lead = make_lead(db, submitted_at=NOW)
    assert lead.score >= 70
    run = run_agent(db, lead.id, now=NOW)
    assert run.action.action_type == "call_task" and "within 10 minutes" in run.action.message


def test_fallback_hot_but_just_exploring_is_not_called(db):
    lead = make_lead(db, submitted_at=NOW, timeline="Just exploring", consent="Yes")
    run = run_agent(db, lead.id, now=NOW)
    assert run.action.action_type == "whatsapp_message"
    assert run.action.message.endswith("Reply STOP to opt out.")


def test_fallback_no_consent_warm_lead_gets_email(db):
    lead = make_lead(db, consent="No", campaign_id="21003", creative_id="1", budget=None,
                     submitted_at=datetime(2026, 12, 7, 8, 0))
    assert lead.score < 70
    assert run_agent(db, lead.id, now=NOW).action.action_type == "email_followup"


def test_agent_runs_automatically_on_new_lead(client):
    body = client.post("/webhooks/leads", json=google_payload(lead_id="auto-1")).json()
    detail = client.get(f"/leads/{body['results'][0]['lead_id']}").json()
    assert len(detail["actions"]) == 1
    assert detail["actions"][0]["details"]["mode"] == "fallback"


def test_run_agent_endpoint(client):
    lead_id = client.post("/webhooks/leads", json=google_payload(lead_id="ep-1")).json()["results"][0]["lead_id"]
    r = client.post(f"/leads/{lead_id}/run-agent").json()
    assert r["mode"] == "fallback" and r["steps"][-1]["tool"] == "fallback"
    assert client.post("/leads/999/run-agent").status_code == 404


def test_parallel_background_runs_make_only_one_action(client, db):
    """Two webhooks for the same person at the same moment -> still one pending action."""
    import threading as th
    from app.main import _agent_in_background
    _, leads, _ = parse_payload(google_payload(lead_id="race-1"))
    lead_id = ingest_lead(db, leads[0], now=NOW).lead_id
    threads = [th.Thread(target=_agent_in_background, args=(lead_id,)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    db.expire_all()
    assert len(db.get(Lead, lead_id).actions) == 1


def test_second_form_from_same_person_redoes_the_suggestion(client, db):
    from tests.conftest import meta_payload
    lid = client.post("/webhooks/leads", json=meta_payload(leadgen_id="m-1")).json()["results"][0]["lead_id"]
    client.post("/webhooks/leads", json=google_payload(lead_id="g-1"))  # same person, more info
    statuses = sorted(a.status for a in db.get(Lead, lid).actions)
    assert statuses == ["cancelled", "pending_approval"]
    newest = max(db.get(Lead, lid).actions, key=lambda a: a.id)
    assert f"score {db.get(Lead, lid).score}" in newest.reason or newest.action_type != "call_task"


def test_agent_runs_queue_so_the_llm_is_never_hit_in_parallel(client, db, monkeypatch):
    """80 leads at once must not all call the LLM together (free tiers: 8K tokens/min)."""
    import threading as th
    import time
    from app import main as app_main

    state = {"now": 0, "max": 0}
    guard = th.Lock()

    class SlowLLM:
        enabled = True

        def chat(self, messages, tools):
            with guard:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.02)
            with guard:
                state["now"] -= 1
            lead_id = int(messages[1]["content"].split()[-1].rstrip("."))
            return tool("propose_action", lead_id=lead_id, action_type="email_followup", channel="email",
                        message_draft="Hi, here are the details.", reason="test lead")

    monkeypatch.setattr(app_main, "run_agent", lambda d, lid: run_agent(d, lid, llm=SlowLLM(), now=NOW))
    ids = []
    for i in range(8):
        _, leads, _ = parse_payload(google_payload(lead_id=f"q-{i}", phone=f"90000000{i:02d}", email=f"q{i}@x.com"))
        ids.append(ingest_lead(db, leads[0], now=NOW).lead_id)
    threads = [th.Thread(target=app_main._agent_in_background, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert state["max"] == 1
    db.expire_all()
    assert all(len(db.get(Lead, i).actions) == 1 for i in ids)
