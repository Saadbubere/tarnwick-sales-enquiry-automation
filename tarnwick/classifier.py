"""Deterministic (rules-based) message classifier.

Weighted keyword scoring per category. Website forms and reception phone notes
are by construction customer contact, so they are never filtered as marketing/
spam unless they score very strongly as such.
"""
from __future__ import annotations

import logging
import re

from .models import Category, Channel, Classification, InboundMessage

log = logging.getLogger(__name__)

# (pattern, weight). Patterns are matched case-insensitively on subject+body.
RULES: dict[Category, list[tuple[str, float]]] = {
    Category.SPAM: [
        (r"\bcrypto|bitcoin|forex\b", 3), (r"\blottery|you have won|winner\b", 3),
        (r"\bseo\b|rank (your|on) google|first page of google", 3), (r"click here", 1.5),
        (r"\bviagra|casino|dating\b", 4), (r"wire transfer|inheritance|beneficiary", 3),
        (r"\bverify your (account|mailbox)|password (expires|expired)", 3),
        (r"invoice.*overdue.*click|unusual sign-?in", 2), (r"web ?design|website redesign|social media package", 2),
        (r"guest post|backlinks?", 3), (r"limited time offer|act now", 1.5),
    ],
    Category.SUPPLIER_MARKETING: [
        (r"new (product )?range|product launch|now in stock|new to our range", 3),
        (r"price list|trade (price|discount|counter)|catalogue|brochure", 2.5),
        (r"webinar|cpd (session|seminar)|trade show|exhibition|roadshow", 2),
        (r"(we|our company) (suppl(y|ies)|distribut\w*|manufactur\w*)", 2.5), (r"distributor|wholesaler|merchant", 1.5),
        (r"special offer|promotion|% off|discount code", 2), (r"newsletter|unsubscribe", 1.5),
        (r"account manager|book a demo|introduc(e|ing) (our|myself)", 1),
    ],
    Category.TENDER_ALERT: [
        (r"\btender(s)?\b", 2.5), (r"contract notice|invitation to tender|\bitt\b|\bpqq\b", 3),
        (r"procurement|bid deadline|submission deadline|find a tender|contracts finder", 2.5),
        (r"framework agreement|opportunity alert|tender alert", 3),
    ],
    Category.JOB_APPLICATION: [
        (r"\bcv\b|curriculum vitae|r[ée]sum[ée]", 3), (r"apply(ing)? for (the|a|your)? ?(role|position|job|vacancy)", 3),
        (r"vacanc(y|ies)|apprenticeship|job opportunit|looking for (work|employment|a job)", 2.5),
        (r"application for|years'? experience as an? (engineer|fitter|estimator)", 1.5),
        (r"(cover letter|references available)", 2),
    ],
    Category.EXISTING_SERVICE: [
        (r"service visit|annual service|maintenance (contract|visit|agreement)|planned maintenance", 2.5),
        (r"you (installed|fitted|serviced)|your engineers?|(your|our) (job|contract|account) (number|no|ref)", 3),
        (r"existing customer|we are (a|an existing) customer|our service contract", 3),
        (r"\b(job|contract|account) ?(no\.?|number|ref)[: ]*[A-Z0-9-]{3,}", 2),
        (r"follow[- ]?up (on|to) (the|your) (visit|repair)", 2),
    ],
    Category.SALES_ENQUIRY: [
        (r"\bquot(e|ation)s?\b|\bprice for\b|cost (of|to) (install|supply|replace)", 3),
        (r"\binstall(ation|ing|ed)?\b|supply and (fit|install)|fit[- ]?out|refurb", 2),
        (r"\b(new|replacement|upgrade|replace)\b", 1), (r"site (visit|survey)|survey", 1.5),
        (r"enquiry|looking for|interested in|would like", 1.5),
        (r"air ?con(ditioning)?|\ba/?c\b|heating|ventilation|boiler|heat pump|extract|vrf|cassette|ahu", 1.5),
        (r"office|warehouse|restaurant|school|premises|building|unit|shop|clinic|hotel|gym", 0.5),
        (r"budget|timescale|tender for our (own )?project", 0.5),
    ],
}

REPAIR_PATTERNS = [
    r"breakdown|broken down|not working|stopped working|no heat(ing)?|no hot water|no cooling",
    r"\bfault|error code|leak(ing)?|tripp(ing|ed)|repair|failed|won'?t (start|turn on)",
    r"overheating|emergency|urgent(ly)? (help|assistance|attendance)",
]

EMERGENCY_PATTERNS = [
    r"breakdown|broken down|emergency|no heat(ing)?\b|stopped working|not working|overheating|server room",
]


def _score(text: str, rules: list[tuple[str, float]]) -> tuple[float, list[str]]:
    total = 0.0
    hits: list[str] = []
    for pattern, weight in rules:
        if re.search(pattern, text, re.IGNORECASE):
            total += weight
            hits.append(pattern.split("|")[0].strip("\\b()"))
    return total, hits


def is_repair_or_breakdown(text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in REPAIR_PATTERNS)


def is_emergency(text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in EMERGENCY_PATTERNS)


NEGATION_RE = re.compile(r"\b(not|never been) (a|an|yet a) (current |existing )?customer( of yours)?\b|\bnot (a )?current customers?\b", re.I)


def strip_negations(text: str) -> str:
    """Remove phrases like 'not an existing customer' so they don't trigger existing-customer rules."""
    return NEGATION_RE.sub(" [non-customer] ", text)


def classify_rules(msg: InboundMessage) -> Classification:
    text = strip_negations(msg.full_text)
    scores: dict[Category, float] = {}
    reasons: dict[Category, list[str]] = {}
    for cat, rules in RULES.items():
        scores[cat], reasons[cat] = _score(text, rules)

    repair = is_repair_or_breakdown(text)
    if repair:
        # Repairs are either existing-customer service or a non-customer breakdown
        # (handled as a sales/emergency enquiry). The pipeline decides which using
        # the job-management lookup; here we nudge both.
        scores[Category.EXISTING_SERVICE] += 1.0
        scores[Category.SALES_ENQUIRY] += 1.0

    # Web forms and reception notes are customer contact by construction.
    if msg.channel in (Channel.WEB_FORM, Channel.PHONE):
        scores[Category.SALES_ENQUIRY] += 3.0

    best = max(scores, key=lambda c: scores[c])
    best_score = scores[best]
    ranked = sorted(scores.values(), reverse=True)
    runner_up = ranked[1] if len(ranked) > 1 else 0.0

    if best_score < 1.5:
        # Nothing recognisable: treat as irrelevant, low confidence -> visible in filtered list.
        return Classification(
            category=Category.SPAM, confidence=0.4, method="rules",
            is_repair_or_breakdown=repair, reasons=["no business signals detected"],
        )

    margin = best_score - runner_up
    confidence = round(min(0.97, 0.5 + 0.1 * margin + 0.03 * best_score), 2)
    return Classification(
        category=best, confidence=confidence, method="rules",
        is_repair_or_breakdown=repair,
        reasons=[f"score {best_score:.1f} (runner-up {runner_up:.1f})"] + reasons[best][:5],
    )
