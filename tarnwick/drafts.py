"""Outgoing email draft generation. DRAFT-ONLY: nothing in this system sends email.

Drafts are personalised from templates (deterministic, auditable). Every draft
is run through a compliance check that blocks prices, quotations and date
promises, and approval is blocked while unconfirmed placeholders remain.
"""
from __future__ import annotations

import re

from .config import RoutingConfig
from .models import DraftStatus, DraftType, EmailDraft, Enquiry, utcnow


class DraftOnlyViolation(RuntimeError):
    """Raised if any code path attempts to send an email."""


FORBIDDEN_PATTERNS = {
    r"£\s?\d": "contains a monetary amount",
    r"(?<!not a )\bquot(e|es|ation|ations)\b": "mentions a quotation",
    r"\bwe (will|can|shall) (complete|finish|install) (by|within|on)\b": "promises a completion date",
    r"\bguarantee(d)?\b": "contains a guarantee",
    r"\bprice[sd]?\b|\bcost(s|ing)?\b": "mentions price/cost",
}

PLACEHOLDER_RE = re.compile(r"\[\[[^\]]+\]\]")


def compliance_issues(text: str) -> list[str]:
    issues = []
    for pattern, label in FORBIDDEN_PATTERNS.items():
        if re.search(pattern, text, re.IGNORECASE):
            issues.append(f"Draft {label}")
    return issues


def approval_blockers(draft: EmailDraft) -> list[str]:
    blockers = compliance_issues(draft.body)
    if PLACEHOLDER_RE.search(draft.body):
        blockers.append("Draft contains an unconfirmed placeholder (e.g. office phone number)")
    if not draft.to_address:
        blockers.append("No recipient email address - contact customer by phone or add an address")
    return blockers


SERVICE_WORDS = {
    "air_conditioning": "air conditioning", "heating": "heating", "ventilation": "ventilation",
    "heating_ventilation": "heating and ventilation", "multi_service": "heating, ventilation and air conditioning",
    "unknown": "your requirements",
}


def _greeting(name: str | None) -> str:
    if not name:
        return "Hello,"
    parts = name.replace(".", "").split()
    if parts[0].lower() in {"dr", "mr", "mrs", "ms", "miss", "rev", "prof"} and len(parts) > 1:
        return f"Dear {parts[0]} {parts[-1]},"
    return f"Dear {parts[0]},"


def _missing_block(enq: Enquiry) -> str:
    items = enq.extracted.missing_information if enq.extracted else []
    if not items:
        return ""
    lines = "\n".join(f"  - {i}" for i in items)
    return ("To help us prepare for the next step, could you please reply with the following "
            f"where available:\n{lines}\n\n")


SIGNATURE = "Kind regards,\n\n{signer}\n{company}\n"
NO_PROMISE = ("Please note this is an acknowledgement of your enquiry only; it is not a quotation or a commitment "
              "to any timescale.\n\n")
# The phrase "not a quotation" is intentionally allowed by the compliance regex lookbehind.


def build_draft(enq: Enquiry, cfg: RoutingConfig) -> EmailDraft | None:
    r = enq.routing
    if r is None or r.draft_type is None:
        return None
    ex = enq.extracted
    msg = enq.message
    name = (ex.customer_name if ex else None) or msg.sender_name
    to = (ex.email if ex else None) or msg.sender_email
    subj_base = msg.subject or "Your enquiry"
    subject = subj_base if subj_base.lower().startswith("re:") else f"Re: {subj_base}"
    svc = SERVICE_WORDS.get(ex.service_type.value, "your requirements") if ex else "your requirements"
    site = f" at {ex.site_address}" if ex and ex.site_address else ""
    company = cfg.company_name
    warnings: list[str] = []

    if r.draft_type == DraftType.ACKNOWLEDGEMENT:
        if r.confirmed and r.assignee_name:
            who = (f"Your enquiry has been passed to {r.assignee_name}, who will be your point of contact "
                   "and will be in touch to discuss your requirements.")
            signer = r.assignee_name
        else:
            who = ("One of our estimators will review your enquiry and be in touch to discuss your requirements.")
            signer = "The Sales Team"
            if r.suggested_assignee_key:
                warnings.append("Estimator not confirmed - draft does not name an estimator. Approve routing to personalise.")
        body = (
            f"{_greeting(name)}\n\n"
            f"Thank you for contacting {company}. We confirm we have received your enquiry regarding "
            f"{svc}{site}.\n\n{who}\n\n{_missing_block(enq)}{NO_PROMISE}"
            + SIGNATURE.format(signer=signer, company=company)
        )
    elif r.draft_type == DraftType.SERVICE_DESK_HANDOVER:
        body = (
            f"{_greeting(name)}\n\n"
            f"Thank you for your message. We confirm receipt and have passed your request to our "
            f"{cfg.service_desk['name']}, who handle maintenance and repairs for existing customers. "
            "They will contact you to arrange the next steps.\n\n"
            + SIGNATURE.format(signer=cfg.service_desk["name"], company=company)
        )
    elif r.draft_type == DraftType.EMERGENCY_SIGNPOST:
        body = (
            f"{_greeting(name)}\n\n"
            f"Thank you for contacting {company}. We are sorry to hear about the breakdown{site}.\n\n"
            f"For urgent breakdown assistance please telephone our office directly on {cfg.office_phone} "
            "so that the team can advise on availability.\n\n"
            "Please have the make/model of the equipment and the site address to hand when you call.\n\n"
            + SIGNATURE.format(signer="The Sales Team", company=company)
        )
        if not cfg.office_phone_confirmed:
            warnings.append("Office phone number is an unconfirmed placeholder - update config before approval.")
    elif r.draft_type == DraftType.OUT_OF_AREA_DECLINE:
        body = (
            f"{_greeting(name)}\n\n"
            f"Thank you for contacting {company} about your {svc} enquiry{site}.\n\n"
            f"Unfortunately the site is outside the area we cover (approximately {cfg.geography.radius_miles:.0f} "
            "miles of Leeds), so we are not able to help on this occasion. We would recommend contacting a "
            "local specialist.\n\nThank you for thinking of us, and we wish you every success with the project.\n\n"
            + SIGNATURE.format(signer="The Sales Team", company=company)
        )
    else:  # pragma: no cover
        return None

    if not to:
        warnings.append("No email address captured - call back required.")
    draft = EmailDraft(enquiry_id=enq.id, draft_type=r.draft_type, to_address=to, to_name=name,
                       subject=subject, body=body, warnings=warnings)
    issues = compliance_issues(body)
    if issues:  # defensive: templates are tested to be compliant
        draft.warnings.extend(issues)
    return draft


def approve_draft(draft: EmailDraft, user: str) -> EmailDraft:
    blockers = approval_blockers(draft)
    if blockers:
        raise ValueError("Cannot approve draft: " + "; ".join(blockers))
    draft.status = DraftStatus.APPROVED_FOR_MANUAL_SEND
    draft.approved_at = utcnow()
    draft.approved_by = user
    return draft


def send_email(*_args, **_kwargs) -> None:
    """Deliberately not implemented. First-month policy: drafts only."""
    raise DraftOnlyViolation("Automatic sending is disabled. Approved drafts must be sent manually from Outlook.")
