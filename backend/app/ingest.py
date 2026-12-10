"""Lead intake: parse Meta / Google payloads -> clean -> dedupe/merge -> save -> score."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .guardrails import scan_answers
from .cleaning import normalize_email, normalize_name, normalize_phone, normalize_text, parse_yes_no
from .models import CommunicationPreference, Lead, LeadEvent
from .schemas import GoogleLeadPayload, MetaLead, MetaLeadgenValue, MetaWebhookPayload
from .scoring import rescore
from .timeutil import to_naive_utc, utcnow

# Known Google campaigns. Google's payload only has campaign_id; a real system would
# look the name up once via the Google Ads API and cache it.
GOOGLE_CAMPAIGNS = {
    "21001": "Search - 2BHK Pune",
    "21002": "Search - Luxury Villas",
    "21003": "YouTube - Brand Video",
}

# Map each platform's field names to our own.
META_FIELD_MAP = {
    "full_name": "full_name", "first_name": "first_name", "last_name": "last_name",
    "email": "email", "phone_number": "phone", "city": "city",
}
GOOGLE_COLUMN_MAP = {
    "FULL_NAME": "full_name", "FIRST_NAME": "first_name", "LAST_NAME": "last_name",
    "EMAIL": "email", "PHONE_NUMBER": "phone", "CITY": "city", "POSTAL_CODE": "postal_code",
}


@dataclass
class NormalizedLead:
    source: str  # meta | google
    external_id: str
    submitted_at: datetime
    platform: Optional[str] = None
    campaign: Optional[str] = None
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    city: Optional[str] = None
    whatsapp_consent: Optional[bool] = None
    form_answers: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


@dataclass
class IngestResult:
    status: str  # created | merged | duplicate_ignored | rejected
    external_id: str
    lead_id: Optional[int] = None
    detail: str = ""


class PayloadError(ValueError):
    pass


# ---------------------------------------------------------------- parsing
def detect_format(payload: dict) -> Optional[str]:
    if payload.get("object") == "page" and "entry" in payload:
        return "meta"
    if "lead_id" in payload and "user_column_data" in payload:
        return "google"
    return None


def _build(source, external_id, submitted_at, fields: dict, platform, campaign, raw) -> NormalizedLead:
    """fields = our_name -> raw value. Everything not a core field goes to form_answers."""
    name = fields.pop("full_name", None)
    first, last = fields.pop("first_name", None), fields.pop("last_name", None)
    if not name and (first or last):
        name = f"{first or ''} {last or ''}"
    raw_phone = fields.pop("phone", None)
    raw_email = fields.pop("email", None)
    consent = parse_yes_no(fields.pop("whatsapp_consent", None))

    answers = {k: normalize_text(v) for k, v in fields.items() if normalize_text(v)}
    answers.pop("city", None)
    phone = normalize_phone(raw_phone)
    email = normalize_email(raw_email)
    # keep bad raw values so a human can still see them
    if raw_phone and not phone:
        answers["invalid_phone_raw"] = str(raw_phone)
    if raw_email and not email:
        answers["invalid_email_raw"] = str(raw_email)

    return NormalizedLead(
        source=source,
        external_id=str(external_id),
        submitted_at=submitted_at,
        platform=platform,
        campaign=campaign,
        full_name=normalize_name(name),
        email=email,
        phone=phone,
        city=normalize_name(fields.get("city")),
        whatsapp_consent=consent,
        form_answers=answers,
        raw=raw,
    )


def parse_google(payload: dict) -> NormalizedLead:
    try:
        p = GoogleLeadPayload.model_validate(payload)
    except ValidationError as e:
        raise PayloadError(f"invalid Google lead payload: {e.errors()[0]['msg']}")

    fields = {}
    for col in p.user_column_data:
        key = GOOGLE_COLUMN_MAP.get(col.column_id.upper(), col.column_id.lower())
        fields[key] = col.string_value

    # Google sends no timestamp. "_simulated_submit_time" exists only in our fake data
    # so the demo has leads of different ages. In production: time received.
    submitted_at = utcnow()
    if payload.get("_simulated_submit_time"):
        submitted_at = to_naive_utc(datetime.fromisoformat(payload["_simulated_submit_time"]))

    platform = "google_video_discovery" if p.creative_id else "google_search"
    campaign = GOOGLE_CAMPAIGNS.get(str(p.campaign_id), f"google-campaign-{p.campaign_id}")
    return _build("google", p.lead_id, submitted_at, fields, platform, campaign, payload)


def fetch_meta_lead(value: MetaLeadgenValue) -> MetaLead:
    """Meta's webhook only sends a leadgen_id; the answers come from
    GET https://graph.facebook.com/v25.0/<leadgen_id>.
    We don't connect to the real Graph API (on purpose), so this mock reads the
    Graph response from the payload. Swapping in a real HTTP call changes only this function."""
    if value.lead is None:
        raise PayloadError(f"lead {value.leadgen_id}: no lead data (real Graph API not connected)")
    return value.lead


def _meta_time(lead: MetaLead, value: MetaLeadgenValue) -> datetime:
    if lead.created_time:
        return to_naive_utc(datetime.strptime(lead.created_time, "%Y-%m-%dT%H:%M:%S%z"))
    if value.created_time:
        return datetime.fromtimestamp(value.created_time, tz=timezone.utc).replace(tzinfo=None)
    return utcnow()


def parse_meta(payload: dict) -> tuple[list[NormalizedLead], list[dict]]:
    """One Meta webhook can carry several leads. Returns (leads, skipped)."""
    try:
        p = MetaWebhookPayload.model_validate(payload)
    except ValidationError as e:
        raise PayloadError(f"invalid Meta webhook payload: {e.errors()[0]['msg']}")

    leads, skipped = [], []
    for entry in p.entry:
        for change in entry.changes:
            if change.field != "leadgen":
                continue
            try:
                value = MetaLeadgenValue.model_validate(change.value)
                lead = fetch_meta_lead(value)
            except (ValidationError, PayloadError) as e:
                skipped.append({"leadgen_id": change.value.get("leadgen_id"), "reason": str(e)})
                continue
            fields = {}
            for fd in lead.field_data:
                key = META_FIELD_MAP.get(fd.name, fd.name.lower())
                fields[key] = fd.values[0] if fd.values else None
            platform = {"ig": "instagram", "fb": "facebook"}.get((lead.platform or "").lower(), "facebook")
            raw = {"webhook_value": change.value}
            leads.append(_build("meta", value.leadgen_id, _meta_time(lead, value), fields,
                                platform, lead.campaign_name, raw))
    return leads, skipped


def parse_payload(payload: dict) -> tuple[str, list[NormalizedLead], list[dict]]:
    fmt = detect_format(payload)
    if fmt == "google":
        return fmt, [parse_google(payload)], []
    if fmt == "meta":
        leads, skipped = parse_meta(payload)
        return fmt, leads, skipped
    raise PayloadError("unknown payload: expected Meta Lead Ads or Google Ads lead form format")


# ---------------------------------------------------------------- dedupe + save
def find_existing(db: Session, phone: Optional[str], email: Optional[str]) -> Optional[Lead]:
    """Same person = same phone OR same email. Phone wins if both match different leads."""
    conds = []
    if phone:
        conds.append(Lead.phone == phone)
    if email:
        conds.append(Lead.email == email)
    if not conds:
        return None
    matches = db.scalars(select(Lead).where(or_(*conds)).order_by(Lead.id)).all()
    if not matches:
        return None
    for m in matches:
        if phone and m.phone == phone:
            return m
    return matches[0]


def _merge(lead: Lead, nl: NormalizedLead) -> dict:
    """Fill gaps in the existing lead with the new data. Never overwrite with blanks."""
    filled, conflicts = [], {}
    for attr in ("full_name", "email", "phone", "city"):
        new, old = getattr(nl, attr), getattr(lead, attr)
        if new and not old:
            setattr(lead, attr, new)
            filled.append(attr)
        elif new and old and new != old:
            conflicts[attr] = new  # keep the first value, remember the other one

    answers = dict(lead.form_answers or {})
    for k, v in nl.form_answers.items():
        if not answers.get(k):
            answers[k] = v
            filled.append(k)
    lead.form_answers = answers  # reassign so SQLAlchemy sees the JSON change

    if nl.source not in (lead.sources or []):
        lead.sources = (lead.sources or []) + [nl.source]
    if nl.submitted_at > lead.last_activity_at:
        lead.last_activity_at = nl.submitted_at
    if nl.submitted_at < lead.created_at:
        lead.created_at = nl.submitted_at
    return {"filled_fields": filled, "conflicts": conflicts, "merged_from": nl.source,
            "campaign": nl.campaign, "platform": nl.platform}


def ingest_lead(db: Session, nl: NormalizedLead, now: Optional[datetime] = None) -> IngestResult:
    # 1. Idempotency: Meta and Google both retry webhooks. Same external id = already done.
    seen = db.scalars(select(LeadEvent).where(
        LeadEvent.event_type == "form_submitted",
        LeadEvent.source == nl.source,
        LeadEvent.external_id == nl.external_id,
    )).first()
    if seen:
        return IngestResult("duplicate_ignored", nl.external_id, seen.lead_id, "same webhook received again")

    # 2. Can't contact someone with no valid phone and no valid email.
    if not nl.phone and not nl.email:
        return IngestResult("rejected", nl.external_id, None, "no valid phone or email")

    # 3. Dedupe: same person from another form/source -> merge.
    lead = find_existing(db, nl.phone, nl.email)
    if lead:
        status = "merged"
        merge_info = _merge(lead, nl)
        db.add(LeadEvent(lead=lead, event_type="duplicate_merged", source=nl.source,
                         external_id=nl.external_id, payload=merge_info))
    else:
        status = "created"
        lead = Lead(
            full_name=nl.full_name, email=nl.email, phone=nl.phone, city=nl.city,
            source=nl.source, sources=[nl.source], platform=nl.platform, campaign=nl.campaign,
            form_answers=nl.form_answers, stage="new",
            created_at=nl.submitted_at, last_activity_at=nl.submitted_at,
        )
        lead.preferences = CommunicationPreference(whatsapp_consent=bool(nl.whatsapp_consent))
        db.add(lead)

    # Latest explicit answer to the consent question wins. An opt-out is never undone here.
    if status == "merged" and nl.whatsapp_consent is not None:
        if lead.preferences is None:
            lead.preferences = CommunicationPreference()
        lead.preferences.whatsapp_consent = nl.whatsapp_consent

    db.add(LeadEvent(lead=lead, event_type="form_submitted", source=nl.source,
                     external_id=nl.external_id,
                     payload={"campaign": nl.campaign, "platform": nl.platform,
                              "answers": nl.form_answers, "submitted_at": nl.submitted_at.isoformat()}))
    flags = scan_answers(nl.form_answers)
    if flags:  # lead-written text that tries to instruct the AI
        db.add(LeadEvent(lead=lead, event_type="suspicious_input", source=nl.source,
                         external_id=nl.external_id, payload={"flags": flags}))
    db.flush()
    rescore(lead, now=now)
    db.commit()
    return IngestResult(status, nl.external_id, lead.id,
                        "merged into existing lead" if status == "merged" else "new lead")
