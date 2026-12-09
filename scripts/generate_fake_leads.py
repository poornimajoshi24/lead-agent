#!/usr/bin/env python3
"""Generate realistic, MESSY fake leads in the real Meta Lead Ads and Google Ads webhook formats.

Business in the demo: "UrbanNest Homes", a (fictional) real-estate developer in India.

What makes it realistic:
  - phones in 7 different formats (+91 98765 43210, 098765-43210, 919876543210 ...)
  - emails with CAPS and spaces, names in lowercase / UPPERCASE / extra spaces
  - some fields missing, a few invalid phones / emails
  - ~15% of people fill a form on BOTH Meta and Google  -> tests dedupe
  - a few exact webhook retries (same lead id sent twice) -> tests idempotency
  - timestamps spread over the last 7 days, more of them recent

Usage (stdlib only, no installs needed):
  python scripts/generate_fake_leads.py                      # writes scripts/fake_leads.json
  python scripts/generate_fake_leads.py --count 100 --seed 7
  python scripts/generate_fake_leads.py --send http://localhost:8000/webhooks/leads
"""
import argparse
import json
import random
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIRST = ["Rahul", "Priya", "Amit", "Sneha", "Vikram", "Ananya", "Rohan", "Neha", "Arjun", "Kavya",
         "Karan", "Pooja", "Aditya", "Ishita", "Siddharth", "Meera", "Harsh", "Riya", "Manish", "Divya",
         "Aman", "Tanvi", "Nikhil", "Shreya", "Varun", "Aisha", "Gaurav", "Simran", "Yash", "Nandini"]
LAST = ["Sharma", "Verma", "Gupta", "Singh", "Patel", "Iyer", "Reddy", "Nair", "Joshi", "Mehta",
        "Kapoor", "Malhotra", "Chopra", "Das", "Kulkarni", "Agarwal", "Bose", "Khan", "Rao", "Jain"]
CITIES = ["Pune", "Mumbai", "Bengaluru", "Hyderabad", "Gurugram", "Noida", "Chennai", "pune", "BANGALORE", "Delhi"]
DOMAINS = ["gmail.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com"]
BUDGETS = ["Under 50 Lakh", "50-75 Lakh", "75 Lakh - 1 Cr", "1-2 Cr", "2 Cr+"]
PROPERTY = ["1BHK", "2BHK", "3BHK", "Villa", "Plot"]
TIMELINE = ["Immediately", "Within 1 month", "Within 3 months", "6+ months", "Just exploring"]

META_CAMPAIGNS = [("IG - Pune Launch", "ig"), ("FB - Weekend Site Visit", "fb"), ("IG - Luxury Reels", "ig")]
GOOGLE_CAMPAIGNS = [("21001", None), ("21002", None), ("21003", "88123")]  # (campaign_id, creative_id)
PAGE_ID = "104508901353867"


def messy_phone(digits: str) -> str:
    return random.choice([
        f"+91 {digits[:5]} {digits[5:]}", f"0{digits[:5]}-{digits[5:]}", f"91{digits}", digits,
        f"+91-{digits}", f"(+91) {digits[:5]} {digits[5:]}", f"0091 {digits}",
    ])


def messy_email(first: str, last: str) -> str:
    email = f"{first}.{last}{random.randint(1, 99)}@{random.choice(DOMAINS)}"
    return random.choice([email, email.upper(), f"  {email.title()} ", email])


def messy_name(name: str) -> str:
    return random.choice([name, name.lower(), name.upper(), f"  {name.replace(' ', '   ')} "])


def make_person(i: int) -> dict:
    first, last = random.choice(FIRST), random.choice(LAST)
    phone = random.choice("6789") + "".join(random.choice("0123456789") for _ in range(9))
    p = {
        "name": f"{first} {last}",
        "phone": phone,
        "email": messy_email(first, last) if random.random() > 0.15 else None,
        "city": random.choice(CITIES) if random.random() > 0.2 else None,
        "budget": random.choice(BUDGETS) if random.random() > 0.35 else None,
        "property_type": random.choice(PROPERTY) if random.random() > 0.2 else None,
        "timeline": random.choice(TIMELINE) if random.random() > 0.25 else None,
        "consent": random.choice(["Yes", "Yes", "No", None]),
    }
    if random.random() < 0.04:
        p["phone"] = "12345"  # invalid on purpose
    return p


def random_time(now: datetime) -> datetime:
    # 40% in the last 2 hours, 30% today, 30% in the last week
    r = random.random()
    if r < 0.4:
        delta = timedelta(minutes=random.randint(1, 120))
    elif r < 0.7:
        delta = timedelta(hours=random.randint(2, 23))
    else:
        delta = timedelta(hours=random.randint(24, 7 * 24))
    return now - delta


def meta_payload(person: dict, when: datetime, leadgen_id: str) -> dict:
    campaign, platform = random.choice(META_CAMPAIGNS)
    fields = [("full_name", messy_name(person["name"])), ("phone_number", messy_phone(person["phone"])),
              ("email", person["email"]), ("city", person["city"]), ("budget", person["budget"]),
              ("property_type", person["property_type"]), ("buying_timeline", person["timeline"]),
              ("whatsapp_consent", person["consent"])]
    ts = int(when.timestamp())
    ad_id, form_id = str(random.randint(10**14, 10**15)), "731245098812345"
    return {
        "object": "page",
        "entry": [{
            "id": PAGE_ID,
            "time": ts,
            "changes": [{
                "field": "leadgen",
                "value": {
                    "leadgen_id": leadgen_id, "page_id": PAGE_ID, "form_id": form_id,
                    "adgroup_id": str(random.randint(10**14, 10**15)), "ad_id": ad_id, "created_time": ts,
                    # Mock of GET graph.facebook.com/<leadgen_id> (see backend/app/ingest.py)
                    "lead": {
                        "id": leadgen_id,
                        "created_time": when.strftime("%Y-%m-%dT%H:%M:%S+0000"),
                        "ad_id": ad_id, "form_id": form_id,
                        "campaign_name": campaign, "platform": platform,
                        "field_data": [{"name": n, "values": [v]} for n, v in fields if v],
                    },
                },
            }],
        }],
    }


def google_payload(person: dict, when: datetime, lead_id: str) -> dict:
    campaign_id, creative_id = random.choice(GOOGLE_CAMPAIGNS)
    cols = [("FULL_NAME", "Full Name", messy_name(person["name"])),
            ("PHONE_NUMBER", "User Phone", messy_phone(person["phone"])),
            ("EMAIL", "User Email", person["email"]),
            ("CITY", "City", person["city"]),
            ("budget", "What is your budget?", person["budget"]),
            ("property_type", "Which property type?", person["property_type"]),
            ("buying_timeline", "When do you plan to buy?", person["timeline"]),
            ("whatsapp_consent", "OK to contact you on WhatsApp?", person["consent"])]
    p = {
        "lead_id": lead_id,
        "user_column_data": [{"column_name": n, "string_value": v, "column_id": c} for c, n, v in cols if v],
        "api_version": "1.0",
        "form_id": 40000 + random.randint(1, 99),
        "campaign_id": int(campaign_id),
        "google_key": "dev-google-key",
        "is_test": True,
        "gcl_id": "Cj0KCQjw" + "".join(random.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456789") for _ in range(40)),
        "adgroup_id": random.randint(10**10, 10**11),
        # NOT a Google field: lets the demo have leads of different ages (Google sends no timestamp)
        "_simulated_submit_time": when.isoformat(),
    }
    if creative_id:
        p["creative_id"] = int(creative_id)
    return p


def generate(count: int, seed: int) -> list[dict]:
    random.seed(seed)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    payloads, n = [], 0
    while len(payloads) < count:
        n += 1
        person = make_person(n)
        when = random_time(now)
        if random.random() < 0.5:
            payloads.append(meta_payload(person, when, f"{random.randint(10**15, 10**16)}"))
        else:
            payloads.append(google_payload(person, when, f"TeSter-{n}-{random.randint(10**8, 10**9)}"))

        # same person ALSO fills the other platform's form a bit later -> dedupe
        if random.random() < 0.15 and len(payloads) < count:
            later = min(now, when + timedelta(minutes=random.randint(5, 600)))
            if "object" in payloads[-1]:
                payloads.append(google_payload(person, later, f"TeSter-{n}b-{random.randint(10**8, 10**9)}"))
            else:
                payloads.append(meta_payload(person, later, f"{random.randint(10**15, 10**16)}"))

        # webhook retry (exact same payload twice) -> idempotency
        if random.random() < 0.04 and len(payloads) < count:
            payloads.append(json.loads(json.dumps(payloads[-1])))
    return payloads


def send(payloads: list[dict], url: str) -> None:
    counts: dict[str, int] = {}
    for p in payloads:
        req = urllib.request.Request(url, data=json.dumps(p).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read())
            for r in body.get("results", []):
                counts[r["status"]] = counts.get(r["status"], 0) + 1
            counts["skipped"] = counts.get("skipped", 0) + len(body.get("skipped", []))
        except urllib.error.HTTPError as e:
            counts[f"http_{e.code}"] = counts.get(f"http_{e.code}", 0) + 1
    print(f"Sent {len(payloads)} webhooks to {url}")
    for k, v in sorted(counts.items()):
        if v:
            print(f"  {k:<18} {v}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=80, help="number of webhooks (default 80)")
    ap.add_argument("--seed", type=int, default=42, help="random seed (same seed = same data)")
    ap.add_argument("--out", default=str(Path(__file__).with_name("fake_leads.json")))
    ap.add_argument("--send", metavar="URL", help="also POST every payload to this webhook URL")
    args = ap.parse_args()

    payloads = generate(args.count, args.seed)
    Path(args.out).write_text(json.dumps(payloads, indent=2))
    meta = sum(1 for p in payloads if "object" in p)
    print(f"Wrote {len(payloads)} payloads ({meta} Meta, {len(payloads) - meta} Google) to {args.out}")
    if args.send:
        send(payloads, args.send)


if __name__ == "__main__":
    main()
