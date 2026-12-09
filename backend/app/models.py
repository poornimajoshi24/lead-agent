"""The 5 tables.

leads                      -> one row per real person (after dedupe)
lead_events                -> everything that happened to a lead (form filled, merged, replied...)
communication_preferences  -> opted out? WhatsApp consent?
policy_rules               -> rules stored as data, editable without code changes
action_log                 -> every action the agent proposed / a human approved, and why
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .timeutil import utcnow


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(200))
    email: Mapped[Optional[str]] = mapped_column(String(254), index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20), index=True)  # always +91XXXXXXXXXX
    city: Mapped[Optional[str]] = mapped_column(String(100))

    source: Mapped[str] = mapped_column(String(20))  # first source: "meta" | "google"
    sources: Mapped[list] = mapped_column(JSON, default=list)  # all sources after merges
    platform: Mapped[Optional[str]] = mapped_column(String(40))  # facebook / instagram / google_search ...
    campaign: Mapped[Optional[str]] = mapped_column(String(200))
    form_answers: Mapped[dict] = mapped_column(JSON, default=dict)

    stage: Mapped[str] = mapped_column(String(30), default="new")
    score: Mapped[int] = mapped_column(Integer, default=0)
    score_breakdown: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    events: Mapped[list["LeadEvent"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", order_by="LeadEvent.created_at"
    )
    preferences: Mapped[Optional["CommunicationPreference"]] = relationship(
        back_populates="lead", uselist=False, cascade="all, delete-orphan"
    )
    actions: Mapped[list["ActionLog"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", order_by="ActionLog.created_at"
    )


class LeadEvent(Base):
    __tablename__ = "lead_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    # form_submitted | duplicate_merged | ad_clicked | message_replied | message_sent | opted_out
    event_type: Mapped[str] = mapped_column(String(40))
    source: Mapped[Optional[str]] = mapped_column(String(20))
    external_id: Mapped[Optional[str]] = mapped_column(String(200), index=True)  # Meta leadgen_id / Google lead_id
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    lead: Mapped[Lead] = relationship(back_populates="events")


class CommunicationPreference(Base):
    __tablename__ = "communication_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), unique=True)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    opted_out_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    whatsapp_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    email_consent: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    lead: Mapped[Lead] = relationship(back_populates="preferences")


class PolicyRule(Base):
    __tablename__ = "policy_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ActionLog(Base):
    __tablename__ = "action_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(40))  # email_followup | whatsapp_message | call_task | route_to_team
    channel: Mapped[str] = mapped_column(String(20))  # email | whatsapp | call | internal
    # pending_approval | scheduled | executed | rejected | blocked | cancelled
    status: Mapped[str] = mapped_column(String(30), index=True)
    message: Mapped[Optional[str]] = mapped_column(Text)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(20), default="agent")  # agent | fallback | human | system
    policy_checks: Mapped[dict] = mapped_column(JSON, default=dict)
    details: Mapped[dict] = mapped_column(JSON, default=dict)  # agent reasoning steps go here (Day 2)
    scheduled_for: Mapped[Optional[datetime]] = mapped_column(DateTime)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    lead: Mapped[Lead] = relationship(back_populates="actions")
