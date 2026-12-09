"""Cleaning helpers. Real ad data is messy: '+91 98765 43210', '098765-43210', ' Rahul@GMAIL.com '."""
import re
from typing import Optional

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")
_YES = {"yes", "y", "true", "1", "haan", "ha", "agree", "i agree", "ok", "sure"}
_NO = {"no", "n", "false", "0", "nahi", "na", "disagree"}


def normalize_phone(raw) -> Optional[str]:
    """Return an Indian mobile as +91XXXXXXXXXX, or None if it isn't a valid one."""
    if raw is None:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if digits.startswith("0091"):
        digits = digits[4:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    return None


def normalize_email(raw) -> Optional[str]:
    if raw is None:
        return None
    email = str(raw).strip().lower()
    return email if _EMAIL_RE.match(email) else None


def normalize_name(raw) -> Optional[str]:
    if raw is None:
        return None
    name = " ".join(str(raw).split())
    return name.title() if name else None


def normalize_text(raw) -> Optional[str]:
    if raw is None:
        return None
    text = " ".join(str(raw).split())
    return text or None


def parse_yes_no(raw) -> Optional[bool]:
    """'Yes' / 'haan' / 'true' -> True, 'No' -> False, anything else -> None (unknown)."""
    if raw is None:
        return None
    value = str(raw).strip().lower()
    if value in _YES:
        return True
    if value in _NO:
        return False
    return None
