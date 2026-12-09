from sqlalchemy import func, select

from app.ingest import ingest_lead, parse_payload
from app.models import Lead, LeadEvent
from tests.conftest import google_payload, meta_payload


def ingest(db, payload):
    _, leads, _ = parse_payload(payload)
    return [ingest_lead(db, nl) for nl in leads]


def count_leads(db):
    return db.scalar(select(func.count()).select_from(Lead))


def test_same_person_from_two_sources_is_one_lead(db):
    # Same phone written two different ways, from Meta and from Google.
    r1 = ingest(db, meta_payload(leadgen_id="m-1", phone="098765-43210", email=None, budget=None))
    r2 = ingest(db, google_payload(lead_id="g-1", phone="+91 98765 43210", email="Rahul@Gmail.com"))

    assert r1[0].status == "created"
    assert r2[0].status == "merged"
    assert r1[0].lead_id == r2[0].lead_id
    assert count_leads(db) == 1

    lead = db.get(Lead, r1[0].lead_id)
    assert lead.sources == ["meta", "google"]
    assert lead.phone == "+919876543210"
    assert lead.email == "rahul@gmail.com"          # filled in from the 2nd source
    assert lead.form_answers["budget"] == "50-75 Lakh"
    types = [e.event_type for e in lead.events]
    assert types.count("form_submitted") == 2 and "duplicate_merged" in types


def test_match_on_email_only(db):
    ingest(db, meta_payload(leadgen_id="m-1", phone=None, email="Priya@Mail.com"))
    r = ingest(db, google_payload(lead_id="g-1", phone="9123456789", email="priya@mail.com "))
    assert r[0].status == "merged"
    assert count_leads(db) == 1
    assert db.scalars(select(Lead)).one().phone == "+919123456789"


def test_webhook_retry_is_ignored(db):
    ingest(db, google_payload(lead_id="g-1"))
    r = ingest(db, google_payload(lead_id="g-1"))
    assert r[0].status == "duplicate_ignored"
    assert count_leads(db) == 1
    assert db.scalar(select(func.count()).select_from(LeadEvent)) == 1


def test_different_people_stay_separate(db):
    ingest(db, google_payload(lead_id="g-1", phone="9876543210", email="a@x.com"))
    ingest(db, google_payload(lead_id="g-2", phone="9123456789", email="b@x.com"))
    assert count_leads(db) == 2


def test_lead_without_any_contact_is_rejected(db):
    r = ingest(db, google_payload(lead_id="g-1", phone="12345", email="not-an-email"))
    assert r[0].status == "rejected"
    assert count_leads(db) == 0


def test_merge_never_overwrites_with_blanks_and_keeps_conflicts(db):
    ingest(db, google_payload(lead_id="g-1", name="Rahul Sharma", city="Pune"))
    ingest(db, meta_payload(leadgen_id="m-1", name="R. Sharma", city=None))
    lead = db.scalars(select(Lead)).one()
    assert lead.full_name == "Rahul Sharma" and lead.city == "Pune"
    merge_event = [e for e in lead.events if e.event_type == "duplicate_merged"][0]
    assert merge_event.payload["conflicts"]["full_name"] == "R. Sharma"
