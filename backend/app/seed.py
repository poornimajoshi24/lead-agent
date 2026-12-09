"""Default policy rules. They live in the policy_rules table, so ops can change them
(e.g. cooldown 24h -> 48h, or turn quiet hours off) without a code change."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .models import PolicyRule

DEFAULT_RULES = [
    {
        "name": "opt_out_block",
        "description": "Lead opted out (e.g. replied STOP) -> block every action.",
        "params": {},
    },
    {
        "name": "contact_cooldown",
        "description": "Lead already contacted recently -> block another contact.",
        "params": {"hours": 24},
    },
    {
        "name": "whatsapp_consent_required",
        "description": "No WhatsApp consent -> no WhatsApp; use email or a call instead.",
        "params": {},
    },
    {
        "name": "quiet_hours",
        "description": "No customer contact during quiet hours -> schedule for the next allowed time.",
        "params": {"start_hour": 21, "end_hour": 9, "timezone": config.BUSINESS_TIMEZONE},
    },
]


def seed_policy_rules(db: Session) -> int:
    """Insert any missing default rules. Never overwrites edited rules."""
    existing = set(db.scalars(select(PolicyRule.name)).all())
    added = 0
    for rule in DEFAULT_RULES:
        if rule["name"] not in existing:
            db.add(PolicyRule(**rule))
            added += 1
    db.commit()
    return added
