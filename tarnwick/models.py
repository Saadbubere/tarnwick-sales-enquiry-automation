"""Pydantic domain models shared across the pipeline."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


class Channel(str, Enum):
    EMAIL = "email"
    WEB_FORM = "web_form"
    PHONE = "phone"


class Category(str, Enum):
    SALES_ENQUIRY = "sales_enquiry"
    SUPPLIER_MARKETING = "supplier_marketing"
    EXISTING_SERVICE = "existing_customer_service"
    TENDER_ALERT = "tender_alert"
    JOB_APPLICATION = "job_application"
    SPAM = "spam_irrelevant"


FILTERED_CATEGORIES = {
    Category.SUPPLIER_MARKETING,
    Category.TENDER_ALERT,
    Category.JOB_APPLICATION,
    Category.SPAM,
}


class ServiceType(str, Enum):
    AIR_CONDITIONING = "air_conditioning"
    HEATING = "heating"
    VENTILATION = "ventilation"
    HEATING_VENTILATION = "heating_ventilation"
    MULTI_SERVICE = "multi_service"
    UNKNOWN = "unknown"


class Urgency(str, Enum):
    EMERGENCY = "emergency"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


class EnquiryStatus(str, Enum):
    FILTERED = "filtered"
    AWAITING_REVIEW = "awaiting_review"
    ROUTED = "routed"
    SERVICE_DESK = "forwarded_to_service_desk"
    EMERGENCY_SIGNPOSTED = "emergency_signposted"
    DECLINED_OUT_OF_AREA = "declined_out_of_area"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    CLOSED = "closed"


class Outcome(str, Enum):
    OPEN = "open"
    WON = "won"
    LOST = "lost"
    NO_RESPONSE = "no_response"
    DECLINED = "declined"
    NOT_APPLICABLE = "not_applicable"


class DraftStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED_FOR_MANUAL_SEND = "approved_for_manual_send"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class DraftType(str, Enum):
    ACKNOWLEDGEMENT = "acknowledgement"
    SERVICE_DESK_HANDOVER = "service_desk_handover"
    EMERGENCY_SIGNPOST = "emergency_signpost"
    OUT_OF_AREA_DECLINE = "out_of_area_decline"


class LocationStatus(str, Enum):
    WITHIN_AREA = "within_area"
    OUTSIDE_AREA = "outside_area"
    BORDERLINE = "borderline_manual_review"
    UNKNOWN = "unknown_manual_review"
    MANUALLY_CONFIRMED_IN = "manually_confirmed_within"
    MANUALLY_CONFIRMED_OUT = "manually_confirmed_outside"


class MatchStatus(str, Enum):
    MATCHED = "matched_existing"
    POSSIBLE = "possible_match_review"
    NEW = "new_customer"


# ------------------------------------------------------------------ intake
class InboundMessage(BaseModel):
    """A normalised message from any channel. All channels share this shape."""

    id: str = Field(default_factory=lambda: new_id("MSG"))
    channel: Channel
    received_at: datetime = Field(default_factory=utcnow)
    sender_name: str | None = None
    sender_email: str | None = None
    sender_phone: str | None = None
    subject: str = ""
    body: str
    attachments: list[str] = Field(default_factory=list)
    form_fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("sender_email")
    @classmethod
    def _lower_email(cls, v: str | None) -> str | None:
        return v.strip().lower() if v else v

    @property
    def full_text(self) -> str:
        parts = [self.subject, self.body]
        parts += [f"{k}: {v}" for k, v in self.form_fields.items()]
        return "\n".join(p for p in parts if p)


# ------------------------------------------------------------------ AI outputs
class Classification(BaseModel):
    category: Category
    confidence: float = Field(ge=0, le=1)
    method: str = "rules"
    is_repair_or_breakdown: bool = False
    reasons: list[str] = Field(default_factory=list)


class ExtractedEnquiry(BaseModel):
    customer_name: str | None = None
    company_name: str | None = None
    email: str | None = None
    telephone: str | None = None
    site_address: str | None = None
    site_postcode: str | None = None
    premises_type: str | None = None
    existing_equipment: str | None = None
    required_service: str | None = None
    service_type: ServiceType = ServiceType.UNKNOWN
    project_description: str | None = None
    estimated_value_min: float | None = None
    estimated_value_max: float | None = None
    value_evidence: str | None = Field(
        default=None, description="Verbatim text the value was taken from. Required if a value is set."
    )
    timescale: str | None = None
    attachments_available: bool = False
    attachment_notes: str | None = None
    site_visit_availability: str | None = None
    existing_customer_claimed: bool = False
    urgency: Urgency = Urgency.NORMAL
    missing_information: list[str] = Field(default_factory=list)
    uncertain_fields: list[str] = Field(default_factory=list)
    extraction_method: str = "rules"

    @property
    def has_value(self) -> bool:
        return self.estimated_value_min is not None or self.estimated_value_max is not None


class LocationCheck(BaseModel):
    status: LocationStatus
    distance_miles: float | None = None
    matched_on: str | None = None
    method: str = "offline postcode-area/town lookup (approximate)"
    note: str = ""


class CustomerMatch(BaseModel):
    status: MatchStatus
    customer_id: str | None = None
    site_id: str | None = None
    score: float = 0.0
    matched_on: list[str] = Field(default_factory=list)
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    note: str = ""


class RoutingDecision(BaseModel):
    assignee_key: str | None = None
    assignee_name: str | None = None
    suggested_assignee_key: str | None = None
    confirmed: bool = False
    rule_applied: str
    status: EnquiryStatus
    draft_type: DraftType | None = None
    needs_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)


class HistoryEntry(BaseModel):
    ts: datetime = Field(default_factory=utcnow)
    actor: str = "system"
    action: str
    detail: str = ""


class Enquiry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ENQ"))
    message: InboundMessage
    classification: Classification
    extracted: ExtractedEnquiry | None = None
    location: LocationCheck | None = None
    customer_match: CustomerMatch | None = None
    routing: RoutingDecision | None = None
    status: EnquiryStatus = EnquiryStatus.AWAITING_REVIEW
    outcome: Outcome = Outcome.OPEN
    lead_ref: str | None = None
    duplicate_of: str | None = None
    manual_flags: list[str] = Field(default_factory=list)
    processed_at: datetime = Field(default_factory=utcnow)
    acknowledged_at: datetime | None = None
    history: list[HistoryEntry] = Field(default_factory=list)

    def log(self, action: str, detail: str = "", actor: str = "system", ts: datetime | None = None) -> None:
        self.history.append(HistoryEntry(action=action, detail=detail, actor=actor, ts=ts or utcnow()))

    @property
    def needs_review(self) -> bool:
        return bool(self.routing and self.routing.needs_review) or self.status == EnquiryStatus.AWAITING_REVIEW


class EmailDraft(BaseModel):
    id: str = Field(default_factory=lambda: new_id("DRF"))
    enquiry_id: str
    draft_type: DraftType
    to_address: str | None
    to_name: str | None = None
    subject: str
    body: str
    status: DraftStatus = DraftStatus.PENDING_APPROVAL
    created_at: datetime = Field(default_factory=utcnow)
    approved_at: datetime | None = None
    approved_by: str | None = None
    warnings: list[str] = Field(default_factory=list)

    @property
    def approval_blockers(self) -> list[str]:
        from .drafts import approval_blockers  # local import avoids cycle

        return approval_blockers(self)
