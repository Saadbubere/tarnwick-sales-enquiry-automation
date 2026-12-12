"""OPTIONAL Claude-assisted classification + extraction.

Disabled unless ANTHROPIC_API_KEY is set (and TARNWICK_USE_LLM != off). The
deterministic engine is always the fallback: any error, refusal or validation
failure returns None and the caller uses the rules result. Routing decisions are
never delegated to the model - they always run in routing.py.

Guardrail: a model-proposed project value is discarded unless its verbatim
evidence appears in the original message (prevents invented values).
"""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .models import Category, Classification, ExtractedEnquiry, InboundMessage, ServiceType, Urgency

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You triage the shared sales inbox of Tarnwick Climate Services, a commercial HVAC contractor in Leeds.
Classify the message and extract details. Rules:
- category: sales_enquiry (new work, including breakdowns from people who are not existing customers),
  existing_customer_service (maintenance/repair for an existing customer), supplier_marketing, tender_alert,
  job_application, spam_irrelevant.
- Only fill a field if the message states it. Use null when unknown. Never guess.
- estimated_value_min/max: ONLY if the sender wrote a monetary figure or budget. Copy the exact words into
  value_evidence. Never estimate a value yourself.
- service_type: air_conditioning, heating, ventilation, heating_ventilation, multi_service (AC plus heating or
  ventilation), or unknown.
- List field names you are unsure about in uncertain_fields."""


class LLMResult(BaseModel):
    category: Category
    confidence: float = Field(ge=0, le=1)
    is_repair_or_breakdown: bool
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
    value_evidence: str | None = None
    timescale: str | None = None
    attachments_available: bool = False
    site_visit_availability: str | None = None
    existing_customer_claimed: bool = False
    urgency: Urgency = Urgency.NORMAL
    uncertain_fields: list[str] = Field(default_factory=list)


def llm_available(settings: Settings | None = None) -> bool:
    return (settings or get_settings()).llm_enabled


def analyse_with_llm(msg: InboundMessage, settings: Settings | None = None) -> tuple[Classification, ExtractedEnquiry] | None:
    settings = settings or get_settings()
    if not settings.llm_enabled:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=60, max_retries=2)
        content = (f"Channel: {msg.channel.value}\nFrom: {msg.sender_name or ''} <{msg.sender_email or ''}>\n"
                   f"Phone: {msg.sender_phone or ''}\nAttachments: {', '.join(msg.attachments) or 'none'}\n"
                   f"Subject: {msg.subject}\n\n{msg.full_text}")
        response = client.messages.parse(
            model=settings.llm_model,
            max_tokens=4000,
            system=SYSTEM_PROMPT,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": content}],
            output_format=LLMResult,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            log.warning("LLM returned no usable output (stop_reason=%s); falling back to rules", response.stop_reason)
            return None
        r: LLMResult = response.parsed_output
    except Exception as exc:  # network, auth, validation: always fall back
        log.warning("LLM analysis failed (%s); falling back to rules", exc)
        return None

    # Anti-hallucination guard for project value.
    vmin, vmax, evidence = r.estimated_value_min, r.estimated_value_max, r.value_evidence
    if (vmin is not None or vmax is not None) and (not evidence or evidence.strip().lower() not in msg.full_text.lower()):
        log.info("Discarding LLM value without verbatim evidence")
        vmin = vmax = evidence = None

    cls = Classification(category=r.category, confidence=r.confidence, method=f"llm:{settings.llm_model}",
                         is_repair_or_breakdown=r.is_repair_or_breakdown)
    ex = ExtractedEnquiry(**r.model_dump(exclude={"category", "confidence", "is_repair_or_breakdown",
                                                  "estimated_value_min", "estimated_value_max", "value_evidence"}),
                          estimated_value_min=vmin, estimated_value_max=vmax, value_evidence=evidence,
                          extraction_method=f"llm:{settings.llm_model}")
    return cls, ex
