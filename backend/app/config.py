"""App settings, read from environment variables (see .env.example)."""
import os
from pathlib import Path


def _load_dotenv() -> None:
    """Tiny .env reader (project root), so we don't need an extra library.
    Real environment variables always win over the file."""
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

# PostgreSQL in docker-compose. Falls back to a local SQLite file so the
# backend also runs with zero setup (handy for quick local testing).
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./leads.db")

# Google Ads sends this key with every lead; we check it matches.
# Empty string = skip the check (local dev).
GOOGLE_WEBHOOK_KEY = os.getenv("GOOGLE_WEBHOOK_KEY", "")

# Token Meta sends once when you register the webhook (GET handshake).
META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "lead-agent-verify")

# Quiet hours etc. are judged in the business's local time.
BUSINESS_TIMEZONE = os.getenv("BUSINESS_TIMEZONE", "Asia/Kolkata")

HOT_LEAD_THRESHOLD = 70

# ---- LLM (any OpenAI-compatible API: OpenAI, Groq, Gemini's OpenAI endpoint, Ollama...)
# No key = the agent uses the rule-based fallback, so the app always works.
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
AGENT_MAX_STEPS = 5
# How many agent runs may call the LLM at the same time. Free tiers allow few tokens per minute
# (Groq: 8K/min), so 80 leads arriving at once must queue instead of all firing together.
AGENT_MAX_CONCURRENT = int(os.getenv("AGENT_MAX_CONCURRENT", "1"))

# Run the agent automatically when a new lead arrives.
AUTO_RUN_AGENT = os.getenv("AUTO_RUN_AGENT", "true").lower() == "true"
