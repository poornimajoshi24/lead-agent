"""Pydantic models for the two real webhook payload shapes.

Meta Lead Ads webhook:  https://developers.facebook.com/docs/marketing-api/guides/lead-ads/retrieving
Google Ads lead form:   https://developers.google.com/google-ads/webhook/docs/implementation

extra="allow" everywhere: both platforms say they may add new fields, so we must not reject them.
"""
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow", coerce_numbers_to_str=True)


# ---------- Google Ads ----------
class GoogleUserColumn(_Loose):
    column_id: str
    string_value: Optional[str] = None
    column_name: Optional[str] = None


class GoogleLeadPayload(_Loose):
    lead_id: str
    user_column_data: list[GoogleUserColumn] = Field(default_factory=list)
    api_version: Optional[str] = None
    form_id: Optional[str] = None
    campaign_id: Optional[str] = None
    google_key: Optional[str] = None
    is_test: Optional[bool] = None
    gcl_id: Optional[str] = None
    adgroup_id: Optional[str] = None
    creative_id: Optional[str] = None  # only sent for Video / Discovery ads


# ---------- Meta Lead Ads ----------
class MetaFieldData(_Loose):
    name: str
    values: list[str] = Field(default_factory=list)


class MetaLead(_Loose):
    """Shape returned by GET graph.facebook.com/<leadgen_id>."""
    id: str
    created_time: Optional[str] = None
    ad_id: Optional[str] = None
    form_id: Optional[str] = None
    campaign_name: Optional[str] = None
    platform: Optional[str] = None  # "fb" | "ig"
    field_data: list[MetaFieldData] = Field(default_factory=list)


class MetaLeadgenValue(_Loose):
    leadgen_id: str
    page_id: Optional[str] = None
    form_id: Optional[str] = None
    adgroup_id: Optional[str] = None
    ad_id: Optional[str] = None
    created_time: Optional[int] = None
    # NOT part of Meta's webhook: in production we'd call the Graph API with leadgen_id.
    # Our mock "Graph API" is this embedded object (see ingest.fetch_meta_lead).
    lead: Optional[MetaLead] = None


class MetaChange(_Loose):
    field: str
    value: dict[str, Any]


class MetaEntry(_Loose):
    id: Optional[str] = None
    time: Optional[int] = None
    changes: list[MetaChange] = Field(default_factory=list)


class MetaWebhookPayload(_Loose):
    object: str
    entry: list[MetaEntry] = Field(default_factory=list)
