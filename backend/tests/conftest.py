"""Tests use an in-memory SQLite DB so they run in a second with no setup.
(The app itself runs on PostgreSQL via docker-compose; we only use portable column types.)"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.seed import seed_policy_rules


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Tests never call a real LLM, even if a key is set in .env."""
    monkeypatch.setattr("app.config.LLM_API_KEY", "")


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    seed_policy_rules(session)
    yield session
    session.close()


@pytest.fixture
def client(db, monkeypatch):
    app.dependency_overrides[get_db] = lambda: db
    # background agent runs open their own session -> point them at the test DB too
    monkeypatch.setattr("app.db.SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False))
    yield TestClient(app)  # not used as a context manager -> startup hook (real DB) is skipped
    app.dependency_overrides.clear()


# ------------------------------------------------------------------ payload builders
def google_payload(lead_id="g-1", name="Rahul Sharma", phone="+91 98765 43210", email="Rahul@Gmail.com",
                   city="pune", budget="50-75 Lakh", property_type="2BHK", timeline="Within 3 months",
                   consent="Yes", campaign_id="21001", creative_id=None, submitted_at=None):
    cols = [("FULL_NAME", name), ("PHONE_NUMBER", phone), ("EMAIL", email), ("CITY", city),
            ("budget", budget), ("property_type", property_type), ("buying_timeline", timeline),
            ("whatsapp_consent", consent)]
    p = {
        "lead_id": lead_id,
        "user_column_data": [{"column_id": c, "string_value": v} for c, v in cols if v is not None],
        "api_version": "1.0", "form_id": 1234, "campaign_id": int(campaign_id),
        "google_key": "test-key", "is_test": True, "gcl_id": "gclid-abc",
    }
    if creative_id:
        p["creative_id"] = creative_id
    if submitted_at:
        p["_simulated_submit_time"] = submitted_at.isoformat() + "+00:00"
    return p


def meta_payload(leadgen_id="m-1", name="Rahul Sharma", phone="098765-43210", email=" rahul@gmail.com ",
                 city="Pune", budget=None, consent="No", platform="ig",
                 created_time="2026-12-09T08:00:00+0000"):
    fields = [("full_name", name), ("phone_number", phone), ("email", email), ("city", city),
              ("budget", budget), ("whatsapp_consent", consent)]
    lead = {
        "id": leadgen_id, "created_time": created_time, "ad_id": "ad1", "form_id": "form1",
        "campaign_name": "IG - Pune Launch", "platform": platform,
        "field_data": [{"name": n, "values": [v]} for n, v in fields if v is not None],
    }
    return {"object": "page", "entry": [{"id": "page1", "time": 1765267200, "changes": [
        {"field": "leadgen", "value": {"leadgen_id": leadgen_id, "page_id": "page1", "form_id": "form1",
                                       "ad_id": "ad1", "created_time": 1765267200, "lead": lead}}]}]}


NOW = datetime(2026, 12, 9, 8, 30)  # 14:00 IST (outside quiet hours)
