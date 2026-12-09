from datetime import datetime, timedelta

from app.models import Lead, LeadEvent
from app.scoring import breakdown_text, priority_label, score_lead

NOW = datetime(2026, 12, 9, 12, 0)


def lead(**kw):
    defaults = dict(
        full_name="Rahul", email="r@x.com", phone="+919876543210", city="Pune",
        platform="google_search", sources=["google"], last_activity_at=NOW - timedelta(minutes=20),
        form_answers={"budget": "50-75 Lakh", "property_type": "2BHK", "buying_timeline": "1 month"},
    )
    defaults.update(kw)
    return Lead(**defaults)


def points(breakdown, factor):
    return next(b["points"] for b in breakdown if b["factor"] == factor)


def test_hot_google_lead_exact_score():
    score, bd = score_lead(lead(), events=[], now=NOW)
    # 30 source + 25 recent + 15 complete + 10 budget + 0 engagement
    assert score == 80
    assert priority_label(score) == "hot"
    assert breakdown_text(bd) == "+30 source, +25 recency, +15 completeness, +10 budget"


def test_breakdown_always_adds_up_to_score():
    for l in [lead(), lead(platform="facebook", form_answers={}), lead(email=None, city=None)]:
        score, bd = score_lead(l, events=[], now=NOW)
        assert score == sum(b["points"] for b in bd)


def test_old_incomplete_meta_lead_is_cold():
    l = lead(platform="facebook", email=None, city=None, form_answers={},
             last_activity_at=NOW - timedelta(days=10))
    score, bd = score_lead(l, events=[], now=NOW)
    # 15 source + 0 recency + 3 (phone only) + 0 budget
    assert score == 18
    assert priority_label(score) == "cold"


def test_recency_steps():
    def rec(delta):
        return points(score_lead(lead(last_activity_at=NOW - delta), events=[], now=NOW)[1], "recency")
    assert rec(timedelta(minutes=30)) == 25
    assert rec(timedelta(hours=5)) == 20
    assert rec(timedelta(days=2)) == 10
    assert rec(timedelta(days=5)) == 5
    assert rec(timedelta(days=9)) == 0


def test_engagement_counts_and_is_capped():
    l = lead(sources=["google", "meta"])
    one_reply = [LeadEvent(event_type="message_replied")]
    assert points(score_lead(l, events=one_reply, now=NOW)[1], "engagement") == 15  # 10 + 5 (2 sources)
    many = [LeadEvent(event_type="message_replied")] * 3 + [LeadEvent(event_type="ad_clicked")]
    score, bd = score_lead(l, events=many, now=NOW)
    assert points(bd, "engagement") == 20
    assert score == 100


def test_score_never_exceeds_100():
    many = [LeadEvent(event_type="message_replied")] * 10
    assert score_lead(lead(sources=["google", "meta"]), events=many, now=NOW)[0] <= 100
