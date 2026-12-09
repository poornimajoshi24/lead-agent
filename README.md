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
| 1 | pytest suite | ✅ |
| 2 | Agent loop (LLM + 5 tools, max 5 steps, Pydantic output, rule-based fallback) | ✅ |
| 2 | STOP handling (`POST /webhooks/whatsapp-reply`) | ✅ |
| 2 | React dashboard + approve / reject API | ✅ |
| 2 | Eval script (20 hand-labelled leads) | ✅ rules baseline 16/20 |
| 2 | pytest suite (95 tests) | ✅ |
| 3 | Full docker-compose, README diagram, demo video | ⏳ |

---

## Run it

```bash
# Terminal 1: backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                                   # 95 tests
uvicorn app.main:app --reload            # API on http://localhost:8000 (docs at /docs)

# Terminal 2: dashboard
cd frontend
npm install
npm run dev                              # http://localhost:5173

# Terminal 3: from the project root
python3 scripts/generate_fake_leads.py --send http://localhost:8000/webhooks/leads
python3 eval/run_eval.py
```

- **With no `.env`**, it uses a local SQLite file and the rule-based fallback (no LLM).
- **Postgres:** `docker compose up -d db`, then `cp .env.example .env`, then restart uvicorn. Tables are created on startup.
- **LLM:** put `LLM_API_KEY` in `.env`. Any OpenAI-compatible API works (OpenAI, Groq, Gemini, Ollama); set `LLM_BASE_URL` and `LLM_MODEL` to match.

### Demo (2 minutes)
1. Send a new lead and it appears on the dashboard, already scored, with a proposed action.
2. Open it to see the score breakdown, the agent's steps and the proposed WhatsApp message.
3. Click Approve and it's logged as sent (simulated).
4. Send STOP from that number: `curl -X POST localhost:8000/webhooks/whatsapp-reply -H 'content-type: application/json' -d '{"from":"+91XXXXXXXXXX","text":"STOP"}'`. The pending action is cancelled, the lead is unsubscribed, and the agent is blocked next time.
5. `python3 eval/run_eval.py` and `pytest`.

### API
| Method | Path | What |
|---|---|---|
| POST | `/webhooks/leads` | Receive a Meta or Google lead (format auto-detected) |
| GET | `/webhooks/leads` | Meta's one-time verification handshake |
| GET | `/leads` | All leads, highest score first |
| GET | `/leads/{id}` | Lead + score breakdown + events + actions |
| GET | `/leads/{id}/policy-check?channel=whatsapp` | Dry run: allowed right now? why? |
| GET / PATCH | `/policy-rules`, `/policy-rules/{name}` | View / change rules without code |
| POST | `/leads/{id}/run-agent` | Run the agent now; returns its decision + steps |
| POST | `/webhooks/whatsapp-reply` | WhatsApp reply (real Cloud API shape, or `{from, text}`); STOP = unsubscribe |
| GET | `/stats` | Total leads, hot leads, actions pending, blocked by policy |
| POST | `/actions/{id}/approve` / `reject` | Human decision (the draft can be edited when approving) |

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
  agent.py       the LLM loop + its 5 tools
  decision.py    the agent's output (Pydantic)
  fallback.py    rule-based decision when the LLM can't be used
  llm.py         tiny OpenAI-compatible client
  replies.py     WhatsApp replies + STOP
backend/tests/   pytest
frontend/        React dashboard (Vite)
eval/            cases.json (20 hand-labelled leads), run_eval.py, results.md
scripts/generate_fake_leads.py
```

## Design decisions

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

**Agent**
- The LLM gets 5 tools: `get_lead`, `get_history`, `check_policy`, `get_score` and `propose_action`. It stops after 5 LLM calls.
- Its final answer must pass a Pydantic model (`AgentDecision`): action, channel, message draft and reason. A wrong channel, a missing message or broken JSON goes back to the LLM as an error.
- If a proposal is blocked by policy, the LLM is told why and can pick another channel.
- **Fallback:** with no key, an LLM error or timeout, or no answer after 5 steps, simple rules decide, so the system never breaks.
- The LLM can only work on the lead it was given, and it never sends anything: it only proposes.
- Every step is stored in `action_log.details`, so the dashboard shows the reasoning.
- The agent runs in the background after a new lead, so the webhook still answers fast.
- A per-lead lock stops two webhooks for the same person from running it twice (a real race, found in testing). A second form from the same person cancels the agent's untouched pending suggestion and decides again.

**STOP**
- Accepts the real WhatsApp Cloud API webhook shape. STOP, unsubscribe and opt out make the lead unsubscribed, and every pending or scheduled action is cancelled. After that, the policy blocks every channel.
- Any other reply counts as engagement, and the lead is rescored.

**Eval**
- `eval/cases.json` has 20 leads with the correct action written by hand. `eval/run_eval.py` runs them on a fixed clock.
- **The rule-based baseline matches 16/20.** All 4 misses are leads who wrote something in free text ("don't call", "email only", a Hinglish "call mat karo", "commercial office space"). Rules can't read that, and that's exactly why the LLM is there.
- Run it with `LLM_API_KEY` set to get the LLM agent's score next to the baseline.

**Tests**
- The tests use in-memory SQLite (instant, no setup), while the app runs on Postgres. Only portable column types are used.

## Not built (on purpose)
Real Meta/Google API connections, multi-agent, vector DB, login/auth, ML training. I kept it focused on purpose.

## What I'd do next
Alembic migrations; Meta `X-Hub-Signature-256` check; a DB-level lock (instead of the in-process one) when running more than one server; a background worker that sends scheduled actions at 9 am (`run_due_scheduled()` already exists); a real queue (e.g. Celery) for agent runs; more eval cases.
