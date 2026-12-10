#!/usr/bin/env python3
"""Eval: 22 leads where the correct action was written by hand (eval/cases.json).
Runs the agent on each one and counts how many it gets right.

  python3 eval/run_eval.py              # LLM agent if LLM_API_KEY is set, plus the rule-based baseline
  python3 eval/run_eval.py --rules-only # only the rule-based fallback

Uses a fresh in-memory database and a fixed clock (14:00 India time), so results can be repeated.
Writes eval/results.md.
"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import config  # noqa: E402
from app.agent import run_agent  # noqa: E402
from app.db import Base  # noqa: E402
from app.ingest import ingest_lead, parse_payload  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.models import ActionLog, Lead  # noqa: E402
from app.replies import IncomingReply, handle_reply  # noqa: E402
from app.seed import seed_policy_rules  # noqa: E402

NOW = datetime(2026, 12, 9, 8, 30)  # 14:00 IST: outside quiet hours
DEFAULTS = {"name": "Test Lead", "phone": None, "email": None, "city": "Pune", "budget": "50-75 Lakh",
            "property_type": "2BHK", "timeline": "Within 3 months", "consent": "Yes", "comments": None}


def google_payload(n, lead, when):
    cols = [("FULL_NAME", lead["name"]), ("PHONE_NUMBER", lead["phone"]), ("EMAIL", lead["email"]),
            ("CITY", lead["city"]), ("budget", lead["budget"]), ("property_type", lead["property_type"]),
            ("buying_timeline", lead["timeline"]), ("whatsapp_consent", lead["consent"]),
            ("comments", lead["comments"])]
    p = {"lead_id": f"eval-g-{n}", "api_version": "1.0", "form_id": 1, "campaign_id": 21003 if lead.get("video") else 21001,
         "google_key": "eval", "user_column_data": [{"column_id": c, "string_value": v} for c, v in cols if v],
         "_simulated_submit_time": when.isoformat() + "+00:00"}
    if lead.get("video"):
        p["creative_id"] = 1
    return p


def meta_payload(n, lead, when):
    fields = [("full_name", lead["name"]), ("phone_number", lead["phone"]), ("email", lead["email"]),
              ("city", lead["city"]), ("budget", lead["budget"]), ("property_type", lead["property_type"]),
              ("buying_timeline", lead["timeline"]), ("whatsapp_consent", lead["consent"]),
              ("comments", lead["comments"])]
    lid = f"eval-m-{n}"
    return {"object": "page", "entry": [{"id": "page", "changes": [{"field": "leadgen", "value": {
        "leadgen_id": lid, "lead": {"id": lid, "created_time": when.strftime("%Y-%m-%dT%H:%M:%S+0000"),
                                    "platform": lead.get("platform", "fb"), "campaign_name": "Eval campaign",
                                    "field_data": [{"name": k, "values": [v]} for k, v in fields if v]}}}]}]}


def build_case(db, case):
    n = case["id"]
    lead = {**DEFAULTS, "phone": f"98{n:08d}", "email": f"lead{n}@example.com", **case["lead"]}
    when = NOW - timedelta(minutes=case["lead"]["minutes_ago"])
    payload = google_payload(n, lead, when) if lead["source"] == "google" else meta_payload(n, lead, when)
    _, parsed, _ = parse_payload(payload)
    lead_id = ingest_lead(db, parsed[0], now=NOW).lead_id
    setup = case.get("setup", {})
    obj = db.get(Lead, lead_id)
    if setup.get("opted_out"):
        obj.preferences.opted_out = True
        obj.stage = "unsubscribed"
        db.commit()
    if setup.get("also_on_meta"):
        _, parsed, _ = parse_payload(meta_payload(n, lead, NOW - timedelta(minutes=1)))
        ingest_lead(db, parsed[0], now=NOW)
    if setup.get("reply"):
        handle_reply(db, IncomingReply(lead["phone"], setup["reply"]), now=NOW - timedelta(minutes=5))
    if setup.get("contacted_hours_ago"):
        t = NOW - timedelta(hours=setup["contacted_hours_ago"])
        db.add(ActionLog(lead_id=lead_id, action_type="email_followup", channel="email", status="executed",
                         reason="earlier follow-up", decided_by="human", created_at=t, executed_at=t))
        db.commit()
    return lead_id


def run(llm, label):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    seed_policy_rules(db)
    cases = json.loads((ROOT / "eval" / "cases.json").read_text())
    rows, fallbacks = [], 0
    for case in cases:
        lead_id = build_case(db, case)
        result = run_agent(db, lead_id, llm=llm, now=NOW)
        got = result.action.action_type
        fallbacks += result.mode == "fallback"
        message = (result.action.message or "").lower()
        leaked = [w for w in case.get("must_not_contain", []) if w.lower() in message]
        rows.append({"id": case["id"], "name": case["name"], "expected": case["expected"],
                     "got": got + (f" (said: {', '.join(leaked)})" if leaked else ""),
                     "ok": got == case["expected"] and not leaked, "score": db.get(Lead, lead_id).score,
                     "mode": result.mode, "reason": result.action.reason})
    db.close()
    return {"label": label, "rows": rows, "matched": sum(r["ok"] for r in rows), "total": len(rows),
            "fallbacks": fallbacks}


def print_report(res):
    print(f"\n=== {res['label']}: matched {res['matched']}/{res['total']} ===")
    for r in res["rows"]:
        mark = "OK " if r["ok"] else "XX "
        print(f"{mark}#{r['id']:>2} {r['name'][:44]:<44} expected {r['expected']:<17} got {r['got']:<17} ({r['mode']})")
    if res["fallbacks"] and res["label"].startswith("LLM"):
        print(f"   note: {res['fallbacks']} case(s) fell back to the rules (LLM error / step limit)")


def to_markdown(results):
    out = ["# Eval results", "",
           "22 leads with a hand-written correct action (`eval/cases.json`), incl. 2 prompt-injection attempts. Fixed clock: 14:00 IST.", ""]
    for res in results:
        out += [f"## {res['label']}: matched {res['matched']}/{res['total']}", "",
                "| # | Case | Expected | Got | Score | |", "| --- | --- | --- | --- | --- | --- |"]
        out += [f"| {r['id']} | {r['name']} | {r['expected']} | {r['got']} | {r['score']} | {'✅' if r['ok'] else '❌'} |"
                for r in res["rows"]]
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules-only", action="store_true", help="skip the LLM even if a key is set")
    args = ap.parse_args()

    results = [run(LLMClient(api_key=""), "Rule-based fallback (baseline)")]
    llm = LLMClient()
    if llm.enabled and not args.rules_only:
        results.append(run(llm, f"LLM agent ({config.LLM_MODEL})"))
    elif not args.rules_only:
        print("No LLM_API_KEY set: only the rule-based baseline was run. Set it in .env to eval the LLM agent.")

    for res in results:
        print_report(res)
    (ROOT / "eval" / "results.md").write_text(to_markdown(results))
    print("\nWrote eval/results.md")


if __name__ == "__main__":
    main()
