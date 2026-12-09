# Lead Agent

An AI agent that takes leads from **Meta Lead Ads** and **Google Ads lead forms**, cleans and dedupes them, scores them, and proposes the next action. A **policy layer** the LLM can't skip guards every action, and a human approves each one before it goes out.

> **All sends are simulated.** Nothing is really sent by email, WhatsApp or call. "Executed" only means the action was logged in `action_log`.

---

## Progress

| Day | Part | Status |
|---|---|---|
| 1 | Lead intake webhook (Meta + Google real payload shapes) | ✅ |
| 1 | Fake lead generator (messy data, cross-source duplicates, retries) | ✅ |
| 1 | Cleaning + dedupe/merge + idempotency | ✅ |
| 1 | Database: 5 tables | ✅ |
| 1 | Policy layer (rules stored as data) | ✅ |
| 1 | Explainable lead scoring | ✅ |
| 1 | pytest suite (63 tests) | ✅ |
| 2 | Agent loop (LLM + tools, max 5 steps, Pydantic output, fallback) | ⏳ |
| 2 | STOP handling (`POST /webhooks/whatsapp-reply`) | ⏳ (`cancel_open_actions()` already exists) |
| 2 | React dashboard + approve / reject API | ⏳ |
| 2 | Eval script (20 hand-labelled leads) | ⏳ |
| 3 | Full docker-compose, README diagram, demo video | ⏳ |

---

## Run it (Day 1)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1) tests
pytest

# 2) API  (with no .env it uses a local SQLite file; see "Postgres" below)
uvicorn app.main:app --reload
# open http://localhost:8000/docs

# 3) in a 2nd terminal, from the project root: send 80 fake leads
python3 scripts/generate_fake_leads.py --send http://localhost:8000/webhooks/leads
```

**Postgres:** `docker compose up -d db`, then `cp .env.example .env`, then restart uvicorn. Tables are created on startup.

### API so far
| Method | Path | What |
|---|---|---|
| POST | `/webhooks/leads` | Receive a Meta or Google lead (format auto-detected) |
| GET | `/webhooks/leads` | Meta's one-time verification handshake |
| GET | `/leads` | All leads, highest score first |
| GET | `/leads/{id}` | Lead + score breakdown + events + actions |
| GET | `/leads/{id}/policy-check?channel=whatsapp` | Dry run: allowed right now? why? |
| GET / PATCH | `/policy-rules`, `/policy-rules/{name}` | View / change rules without code |

---

## Project layout

```
backend/app/
  main.py        FastAPI routes
  schemas.py     Pydantic models of the real Meta / Google payloads
  ingest.py      parse -> clean -> dedupe/merge -> save -> score
  cleaning.py    phone -> +91XXXXXXXXXX, email lowercase, names
  models.py      the 5 tables
  policy.py      policy checks (run before every action)
  actions.py     propose / approve / reject / cancel (the only way to create an action)
  scoring.py     0-100 score with a breakdown
  seed.py        default policy rules
backend/tests/   pytest
scripts/generate_fake_leads.py
```

## Design decisions (Day 1)

**Intake**
- I use the real payload shapes from the [Meta](https://developers.facebook.com/docs/marketing-api/guides/lead-ads/retrieving) and [Google](https://developers.google.com/google-ads/webhook/docs/implementation) docs, and the format is detected automatically.
- Meta's webhook only sends a `leadgen_id`, and the answers come from the Graph API. I don't connect to the real API, so `fetch_meta_lead()` reads a mock of the Graph response from the payload. Only that one function would change in production.
- Google sends no timestamp. The fake data adds `_simulated_submit_time` (clearly marked as not a Google field) so the demo has leads of different ages.
- The `google_key` is checked. Google's own docs sample sometimes spells it `Google_key`, so both spellings are accepted.
- Unknown extra fields are allowed (`extra="allow"`), because both platforms say they may add fields.

**Cleaning + dedupe**
- Every phone becomes `+91XXXXXXXXXX`, emails are lowercased, and invalid values are kept in `form_answers` so a human can still see them.
- The same phone **or** the same email means the same person, so they are merged into one lead. Merging only fills gaps and never overwrites with blanks. Conflicting values are recorded in a `duplicate_merged` event.
- **Idempotency:** a webhook retry (same `leadgen_id` / `lead_id`) is ignored.
- A lead with no valid phone and no valid email is rejected, because we can't contact it.

**Policy layer**
- The rules live in the `policy_rules` table: opt-out, 24h cooldown, WhatsApp consent and quiet hours (21:00–09:00 IST). Each one can be edited or turned off through the API.
- `propose_action()` is the **only** way to create an action, and it always runs `check_policy()`. The LLM can suggest something, but the policy decides.
- Policy is checked **again on approval**, so if the lead says STOP between the proposal and the approval, the action is still blocked.
- All the checks run (not just until the first failure), so the dashboard can show the full reasoning.
- An opt-out is never undone by a new form fill. That's the safe default.

**Scoring** (no ML, on purpose)
- `source` up to 30 (Google Search = high intent) + `recency` up to 25 + `completeness` up to 15 + `budget` 10 + `engagement` up to 20 = 100.
- The breakdown is stored, e.g. `+30 source, +25 recency, +15 completeness, +10 budget`.
- 70 or more is **hot**, 40–69 is **warm**, and below 40 is **cold**.

**Tests**
- The tests use in-memory SQLite (instant, no setup), while the app runs on Postgres. Only portable column types are used.

## Not built (on purpose)
Real Meta/Google API connections, multi-agent, vector DB, login/auth, ML training. I kept it focused on purpose.

## What I'd do next
Alembic migrations, Meta `X-Hub-Signature-256` check, a DB-level unique constraint plus locking for concurrent duplicate webhooks, and a background worker for scheduled actions (`run_due_scheduled()` already exists).
