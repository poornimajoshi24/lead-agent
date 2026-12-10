#!/usr/bin/env python3
"""Two commands for the live demo (stdlib only).

  python3 scripts/demo.py lead   # a fresh, hot Google lead (Priya Demo, WhatsApp consent, "don't call")
  python3 scripts/demo.py stop   # Priya replies STOP on WhatsApp (real WhatsApp Cloud API shape)

Use --api to point at another server (default http://localhost:8000).
"""
import argparse
import json
import time
import urllib.request
from datetime import datetime, timezone

PHONE_DIGITS = "9811122233"


def post(api, path, body):
    req = urllib.request.Request(api + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def send_lead(api):
    cols = [("FULL_NAME", "Priya Demo"), ("PHONE_NUMBER", f"+91 {PHONE_DIGITS[:5]} {PHONE_DIGITS[5:]}"),
            ("EMAIL", "Priya.Demo@Gmail.com"), ("CITY", "pune"), ("budget", "75 Lakh - 1 Cr"),
            ("property_type", "3BHK"), ("buying_timeline", "Within 1 month"), ("whatsapp_consent", "Yes"),
            ("comments", "Please don't call, I'm in meetings all day. WhatsApp is fine.")]
    payload = {"lead_id": f"demo-{int(time.time())}", "api_version": "1.0", "form_id": 40001,
               "campaign_id": 21001, "google_key": "dev-google-key", "is_test": True,
               "user_column_data": [{"column_id": c, "string_value": v} for c, v in cols],
               "_simulated_submit_time": datetime.now(timezone.utc).isoformat()}
    r = post(api, "/webhooks/leads", payload)
    print(f"Sent a Google lead: Priya Demo -> {r['results'][0]['status']} (lead {r['results'][0]['lead_id']})")
    print("The agent runs in the background; open the dashboard in a few seconds.")


def send_stop(api):
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages",
               "value": {"messaging_product": "whatsapp", "contacts": [{"wa_id": "91" + PHONE_DIGITS}],
                         "messages": [{"from": "91" + PHONE_DIGITS, "id": f"wamid.demo{int(time.time())}",
                                       "timestamp": str(int(time.time())), "type": "text",
                                       "text": {"body": "STOP"}}]}}]}]}
    r = post(api, "/webhooks/whatsapp-reply", payload)["results"][0]
    print(f"Priya replied STOP -> {r['status']}, cancelled {r.get('cancelled_actions', 0)} pending action(s)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["lead", "stop"])
    ap.add_argument("--api", default="http://localhost:8000")
    a = ap.parse_args()
    send_lead(a.api) if a.what == "lead" else send_stop(a.api)
