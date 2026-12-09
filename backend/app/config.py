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
