"""Deterministic information extraction from enquiries.

Key safety rule: an estimated value is ONLY set when the customer has written a
monetary figure / budget band; the verbatim evidence is stored alongside it.
"""
from __future__ import annotations

import re

from .classifier import is_emergency, strip_negations
from .models import ExtractedEnquiry, InboundMessage, ServiceType, Urgency

POSTCODE_RE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?:\+44\s?\(?0?\)?\s?|\b0)\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4}\b")
MONEY_RE = re.compile(r"£\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k|m)?\b", re.IGNORECASE)
COMPANY_RE = re.compile(
    r"\b((?:[A-Z][\w&'.-]*[ \t]){0,4}[A-Z][\w&'.-]*[ \t](?:Ltd|Limited|LLP|plc|PLC|Group|Trust|Partnership|Academy|School|Practice|Council|Co(?=\s*$)))\b\.?",
    re.MULTILINE,
)

SERVICE_KEYWORDS = {
    ServiceType.AIR_CONDITIONING: [
        r"air ?con(ditioning)?", r"\ba/?c\b", r"cooling", r"split (system|unit)", r"cassette", r"\bvrf\b|\bvrv\b",
        r"comfort cooling", r"chiller", r"server room",
    ],
    ServiceType.HEATING: [
        r"heating", r"boiler", r"radiators?", r"underfloor", r"heat pump", r"\bltw?hw\b", r"warm air heater",
        r"hot water",
    ],
    ServiceType.VENTILATION: [
        r"ventilation", r"extract(ion)?( fan| system| canopy)?", r"\bahu\b|air handling", r"\bmvhr\b",
        r"fresh air", r"ductwork", r"kitchen canopy",
    ],
}

PREMISES = [
    "office", "warehouse", "restaurant", "school", "academy", "retail unit", "shop", "care home", "hotel", "gym",
    "factory", "dental practice", "surgery", "clinic", "church", "pub", "bar", "café", "cafe", "server room",
    "laboratory", "industrial unit", "showroom", "nursery", "community centre", "salon", "workshop", "data centre",
    "studio", "taproom", "pharmacy", "practice", "unit",
]

EQUIPMENT_RE = re.compile(
    r"((?:existing|current(?:ly)?|old|the|our|three|two|four)\s[^.\n]{0,40}?"
    r"(?:boilers?|split systems?|split units?|cassettes?(?: units?)?|vrf system|ahu|air handling units?|radiators|"
    r"heat pumps?|chillers?|extract fans?|extraction system|warm air heaters|air conditioning units?|"
    r"heating controls)\b[^.\n,]{0,25})",
    re.IGNORECASE,
)

TIMESCALE_RE = re.compile(
    r"([^.\n]*\b(?:asap|as soon as possible|urgent(?:ly)?|within \d+ (?:days|weeks|months)|by (?:the )?(?:end of )?"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|autumn|"
    r"winter|christmas|easter|next (?:week|month|year))|next (?:week|month|year)|this (?:summer|winter|spring|autumn|"
    r"year)|in the new year|q[1-4]|(?:during|over) the (?:summer|easter|christmas|half[- ]term) (?:holidays?|break|shutdown)|before [^.\n]{3,30}|timescale[^.\n]*|no rush|flexible on timing)\b[^.\n]*)",  # noqa: E501
    re.IGNORECASE,
)

VISIT_RE = re.compile(
    r"([^.\n]*\b(?:site visit|survey|come (?:and|to) (?:have a look|see|look)|available (?:on|for|any|most|mon|tue|wed|"
    r"thu|fri|weekday|morning|afternoon)|access (?:is|on|any)|any ?(?:day|weekday|morning|afternoon)s?|weekdays|(?:weekday|most|any) (?:mornings?|afternoons?)|closed on \w+days)\b[^.\n]*)",  # noqa: E501
    re.IGNORECASE,
)

SIGNOFF_RE = re.compile(
    r"(?:regards|thanks|thank you|cheers|best wishes|many thanks|kind regards|best),?\s*\n+\s*([A-Z][a-z]+(?:\s[A-Z][a-z'-]+){0,2})",
    re.IGNORECASE,
)

BUDGET_BANDS = {
    "under £5k": (None, 5000.0), "under £5,000": (None, 5000.0),
    "£5k–£25k": (5000.0, 25000.0), "£5k-£25k": (5000.0, 25000.0),
    "£25k–£100k": (25000.0, 100000.0), "£25k-£100k": (25000.0, 100000.0),
    "over £100k": (100000.0, None),
}

REQUIRED_FIELDS = {
    "customer_name": "Your name",
    "telephone": "A contact telephone number",
    "site_address": "The full site address including postcode",
    "premises_type": "The type of premises (e.g. office, warehouse, restaurant)",
    "required_service": "A short description of the work required",
    "timescale": "Your preferred timescale",
    "site_visit_availability": "Your availability for a site visit",
}


def _amount(num: str, suffix: str | None) -> float:
    value = float(num.replace(",", ""))
    if suffix and suffix.lower() == "k":
        value *= 1000
    elif suffix and suffix.lower() == "m":
        value *= 1_000_000
    return value


EXISTING_CONTEXT_RE = re.compile(
    r"[^.\n,]*\b(existing|currently (has|have|heated)|current|only (the|has)|already (has|have)|is heated by)\b[^.\n,]*",
    re.IGNORECASE)


def detect_service_type(text: str) -> tuple[ServiceType, list[str]]:
    """Detect REQUIRED services. Mentions of existing equipment ("only the existing radiators")
    are ignored if other service signals remain."""
    reduced = EXISTING_CONTEXT_RE.sub(" ", text)
    st, unc = _detect(reduced)
    if st != ServiceType.UNKNOWN:
        return st, unc
    return _detect(text)


def _detect(text: str) -> tuple[ServiceType, list[str]]:
    found = []
    for svc, patterns in SERVICE_KEYWORDS.items():
        if any(re.search(p, text, re.IGNORECASE) for p in patterns):
            found.append(svc)
    # "heat pump" alone is heating; "air conditioning" + "heat pump" is AC (reverse-cycle) - flag uncertain.
    uncertain = []
    if ServiceType.AIR_CONDITIONING in found and ServiceType.HEATING in found:
        if re.search(r"heat pump", text, re.I) and not re.search(r"boiler|radiator|underfloor|heating system", text, re.I):
            found.remove(ServiceType.HEATING)
            uncertain.append("service_type")
    if ServiceType.HEATING in found and re.search(r"hot water", text, re.I) and len(found) == 1:
        pass
    has_ac = ServiceType.AIR_CONDITIONING in found
    has_hv = [s for s in found if s in (ServiceType.HEATING, ServiceType.VENTILATION)]
    if has_ac and has_hv:
        return ServiceType.MULTI_SERVICE, uncertain
    if len(has_hv) == 2:
        return ServiceType.HEATING_VENTILATION, uncertain
    if found:
        return found[0], uncertain
    return ServiceType.UNKNOWN, ["service_type"]


def extract_value(text: str, form_fields: dict[str, str]) -> tuple[float | None, float | None, str | None]:
    """Return (min, max, evidence). Never infers a value that is not written."""
    band = (form_fields.get("budget") or "").strip()
    if band:
        key = band.lower().replace(" ", " ")
        for label, (lo, hi) in BUDGET_BANDS.items():
            if key == label.lower():
                return lo, hi, f"Web form budget: {band}"
    # Look for sentences mentioning money.
    for sentence in re.split(r"(?<=[.!?\n])\s*", text):
        matches = list(MONEY_RE.finditer(sentence))
        if not matches:
            continue
        values = [_amount(m.group(1), m.group(2)) for m in matches]
        s = sentence.lower()
        if len(values) >= 2 and re.search(r"\d\s*(k|m)?\s*(-|–|to|and)\s*£", s):
            return min(values[:2]), max(values[:2]), sentence.strip()
        v = values[0]
        if re.search(r"under|below|less than|no more than|up to|max(imum)?|not exceed", s):
            return None, v, sentence.strip()
        if re.search(r"over|above|more than|in excess of|at least|upwards of", s):
            return v, None, sentence.strip()
        return v, v, sentence.strip()
    return None, None, None


def _first(regex: re.Pattern[str], text: str, maxlen: int = 140) -> str | None:
    m = regex.search(text)
    if not m:
        return None
    return m.group(1).strip(" ,;:-\n")[:maxlen]


def extract_rules(msg: InboundMessage) -> ExtractedEnquiry:
    ff = {k.lower(): v for k, v in msg.form_fields.items() if v}
    text = msg.full_text
    body = msg.body

    # --- contact details
    name = ff.get("name") or msg.sender_name
    if not name:
        m = SIGNOFF_RE.search(body)
        name = m.group(1).strip() if m else None
    email = ff.get("email") or msg.sender_email
    if not email:
        m = EMAIL_RE.search(text)
        email = m.group(0).lower() if m else None
    phone = ff.get("phone") or msg.sender_phone
    if not phone:
        m = PHONE_RE.search(text)
        phone = re.sub(r"\s+", " ", m.group(0)).strip() if m else None
    company = ff.get("company")
    if not company:
        m = COMPANY_RE.search(text)
        company = m.group(1).strip() if m else None

    # --- site
    postcode = None
    site_address = ff.get("site address") or ff.get("address")
    pc_source = site_address or text
    m = POSTCODE_RE.search(pc_source) or POSTCODE_RE.search(text)
    if m:
        postcode = f"{m.group(1).upper()} {m.group(2).upper()}"
    if not site_address:
        site_line = re.search(
            r"(?:site|premises|building|property|located|address)(?: is| will be)?(?: at| in|:)\s+([^\n]{5,120})",
            text, re.IGNORECASE,
        )
        if site_line:
            site_address = site_line.group(1).strip(" .")
        elif m:
            line = next((ln for ln in text.splitlines() if m.group(0) in ln), None)
            site_address = line.strip() if line else None
    if ff.get("postcode") and not postcode:
        pm = POSTCODE_RE.search(ff["postcode"])
        postcode = f"{pm.group(1).upper()} {pm.group(2).upper()}" if pm else ff["postcode"].upper()
    if site_address:
        # Trim anything after the postcode ("... York YO10 4HJ is planning summer works.")
        pm2 = POSTCODE_RE.search(site_address)
        if pm2:
            site_address = site_address[: pm2.end()]
        # Drop a lead-in sentence: "Our warehouse at Unit 9, ..." -> "Unit 9, ..."
        lead = re.match(r"^.*\b(?:at|is)\s+(?=[A-Z0-9])", site_address)
        if lead and not ff:
            site_address = site_address[lead.end():]
        site_address = site_address.strip(" .,")
    if site_address and postcode and postcode.replace(" ", "") not in site_address.upper().replace(" ", ""):
        site_address = f"{site_address}, {postcode}"
    if not site_address and postcode:
        site_address = postcode  # partial

    # --- premises / equipment / service
    premises = None
    low = strip_negations(text).lower()
    # Prefer the description (not the address, e.g. "Church Lane") when looking for premises type.
    for source in ((ff.get("message") or "") + " " + msg.subject + " " + (body if not ff else ""), low):
        for p in PREMISES:
            if re.search(rf"\b{re.escape(p)}s?\b", source.lower()):
                premises = p
                break
        if premises:
            break
    equipment = _first(EQUIPMENT_RE, body)
    if equipment:
        # Prefer the tightest phrase: start at the last "existing/current/old/the/our" before the equipment noun.
        starts = [m.start() for m in re.finditer(r"\b(existing|current(ly)?|old|the|our)\s", equipment, re.I)]
        tight = equipment[starts[-1]:] if starts else equipment
        if EQUIPMENT_RE.search(tight):
            equipment = tight
    svc_text = " ".join([text, ff.get("service", "")])
    service_type, uncertain = detect_service_type(svc_text)

    req = ff.get("service")
    verb = re.search(r"\b(install(?:ation)?|replace(?:ment)?|upgrade|repair|service|design|supply and fit|survey|"
                     r"fit[- ]?out|maintenance)\b", low)
    if not req:
        if service_type != ServiceType.UNKNOWN:
            req = f"{(verb.group(1).capitalize() + ' - ') if verb else ''}{service_type.value.replace('_', ' ')}"
        elif verb:
            req = verb.group(1).capitalize()

    description = re.sub(r"\s+", " ", ff.get("message") or body).strip()
    description = description[:400] + ("…" if len(description) > 400 else "")

    vmin, vmax, evidence = extract_value(text, ff)

    timescale = ff.get("timescale") or _first(TIMESCALE_RE, body)
    visit = ff.get("site visit availability") or _first(VISIT_RE, body)
    if visit and timescale and visit == timescale:
        visit = None

    attach_note = None
    attachments = bool(msg.attachments)
    if attachments:
        attach_note = ", ".join(msg.attachments)
    elif re.search(r"(photos?|pictures?|drawings?|plans?|images?)\s(attached|enclosed)|attached (are )?(some )?(photos?|pictures?|drawings?|plans?)", low):
        attachments, attach_note = True, "Mentioned in message (not received as file)"
    elif re.search(r"(can|happy to|could) (send|provide|share) (some )?(photos?|pictures?|drawings?|plans?)", low):
        attach_note = "Customer offered to send photos/drawings"

    existing_claim = bool(re.search(
        r"existing customer|you (installed|fitted|serviced)|our (service|maintenance) contract|your engineers?", low))

    if is_emergency(text):
        urgency = Urgency.EMERGENCY
    elif re.search(r"\b(asap|urgent|as soon as possible|this week|immediately)\b", low):
        urgency = Urgency.HIGH
    elif re.search(r"no rush|next year|flexible|in the new year|just (budgeting|exploring)", low):
        urgency = Urgency.LOW
    else:
        urgency = Urgency.NORMAL

    result = ExtractedEnquiry(
        customer_name=name, company_name=company, email=email, telephone=phone,
        site_address=site_address, site_postcode=postcode, premises_type=premises,
        existing_equipment=equipment, required_service=req, service_type=service_type,
        project_description=description, estimated_value_min=vmin, estimated_value_max=vmax,
        value_evidence=evidence, timescale=timescale, attachments_available=attachments,
        attachment_notes=attach_note, site_visit_availability=visit, existing_customer_claimed=existing_claim,
        urgency=urgency, uncertain_fields=uncertain, extraction_method="rules",
    )
    result.missing_information = compute_missing(result)
    return result


def compute_missing(e: ExtractedEnquiry) -> list[str]:
    missing = [label for field, label in REQUIRED_FIELDS.items() if not getattr(e, field)]
    if e.site_address and not e.site_postcode:
        missing.append("The site postcode")
    if not e.email:
        missing.append("An email address")
    if e.service_type == ServiceType.UNKNOWN and "A short description of the work required" not in missing:
        missing.append("Which service you need (heating, ventilation or air conditioning)")
    if not e.has_value:
        missing.append("An approximate budget, if you have one (this helps us allocate the right estimator)")
    if not e.attachments_available:
        missing.append("Photos of the existing equipment or area, if available")
    return missing
