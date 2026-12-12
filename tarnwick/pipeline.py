"""Shared processing pipeline for all intake channels + human-in-the-loop actions."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .classifier import classify_rules
from .config import RoutingConfig, Settings, default_routing_config, get_settings
from .db import Database
from .drafts import approve_draft, build_draft
from .extractor import compute_missing, extract_rules
from .geo import check_location
from .integrations.jms import MockJobManagementSystem, norm_phone
from .llm import analyse_with_llm
from .models import (
    FILTERED_CATEGORIES,
    Category,
    CustomerMatch,
    DraftStatus,
    EmailDraft,
    Enquiry,
    EnquiryStatus,
    ExtractedEnquiry,
    InboundMessage,
    LocationCheck,
    LocationStatus,
    MatchStatus,
    Outcome,
    utcnow,
)
from .routing import route

log = logging.getLogger(__name__)

DUPLICATE_WINDOW_DAYS = 14
LOW_CONFIDENCE = 0.6


class Pipeline:
    def __init__(self, db: Database, cfg: RoutingConfig | None = None, settings: Settings | None = None):
        self.db = db
        self.cfg = cfg or default_routing_config()
        self.settings = settings or get_settings()
        self.jms = MockJobManagementSystem(db)

    # ================================================================ intake
    def process(self, msg: InboundMessage, now: datetime | None = None) -> Enquiry:
        """Classify -> extract -> validate location -> match customer -> route -> draft -> persist."""
        now = now or utcnow()
        if self.db.message_exists(msg.id):
            raise ValueError(f"Message {msg.id} already processed")

        llm = analyse_with_llm(msg, self.settings)
        if llm:
            classification, extracted = llm
            extracted.missing_information = compute_missing(extracted)
        else:
            classification = classify_rules(msg)
            extracted = None if classification.category in FILTERED_CATEGORIES else extract_rules(msg)

        enq = Enquiry(message=msg, classification=classification, processed_at=now)
        enq.log("received", f"via {msg.channel.value}", ts=msg.received_at)
        enq.log("classified", f"{classification.category.value} ({classification.confidence:.0%}, {classification.method})", ts=now)

        if classification.category in FILTERED_CATEGORIES:
            enq.routing = route(classification, None, None, None, self.cfg)
            enq.status = enq.routing.status
            enq.outcome = Outcome.NOT_APPLICABLE
            enq.log("filtered", enq.routing.rule_applied, ts=now)
            self.db.save_enquiry(enq)
            return enq

        assert extracted is not None
        enq.extracted = extracted
        enq.log("extracted", f"{extracted.extraction_method}; missing: {len(extracted.missing_information)} item(s)", ts=now)
        self._evaluate(enq, now)
        self.db.save_enquiry(enq)
        return enq

    def _evaluate(self, enq: Enquiry, now: datetime, keep_manual: bool = True) -> None:
        ex = enq.extracted
        assert ex is not None
        # Location (manual overrides survive re-evaluation)
        if not (keep_manual and enq.location and enq.location.status in
                (LocationStatus.MANUALLY_CONFIRMED_IN, LocationStatus.MANUALLY_CONFIRMED_OUT)):
            enq.location = check_location(ex.site_postcode, ex.site_address, self.cfg.geography,
                                          free_text=enq.message.full_text)
        enq.log("location", f"{enq.location.status.value}: {enq.location.note}", ts=now)

        # Customer / duplicate detection (manual confirmations survive)
        if not (keep_manual and enq.customer_match and "confirmed by" in enq.customer_match.note):
            enq.customer_match = self.jms.find_customer(ex)
        enq.log("customer_check", f"{enq.customer_match.status.value} {enq.customer_match.matched_on}", ts=now)
        dup = self._find_duplicate_enquiry(enq)
        enq.duplicate_of = dup.id if dup else None

        enq.routing = route(enq.classification, ex, enq.location, enq.customer_match, self.cfg)
        if dup:
            enq.routing.needs_review = True
            enq.routing.confirmed = False
            enq.routing.review_reasons.append(
                f"Possible duplicate of enquiry {dup.id} ({dup.message.channel.value}, {dup.message.received_at:%d %b %H:%M})")
            if enq.routing.status == EnquiryStatus.ROUTED:
                enq.routing.status = EnquiryStatus.AWAITING_REVIEW
        if (enq.classification.method == "rules" and enq.classification.confidence < LOW_CONFIDENCE
                and enq.classification.category not in FILTERED_CATEGORIES):
            enq.routing.needs_review = True
            enq.routing.confirmed = False
            enq.routing.review_reasons.append(
                f"Low classification confidence ({enq.classification.confidence:.0%}) - confirm this is a genuine enquiry")
            if enq.routing.status == EnquiryStatus.ROUTED:
                enq.routing.status = EnquiryStatus.AWAITING_REVIEW
        if enq.manual_flags:
            enq.routing.needs_review = True
            enq.routing.review_reasons.extend(f"Flagged by reviewer: {f}" for f in enq.manual_flags)
        enq.status = enq.routing.status
        enq.log("routed", f"{enq.routing.rule_applied}; assignee={enq.routing.assignee_name or '-'}; "
                          f"review={enq.routing.needs_review}", ts=now)
        if enq.status in (EnquiryStatus.DECLINED_OUT_OF_AREA,):
            enq.outcome = Outcome.DECLINED

        self._maybe_create_lead(enq, now)
        self._regenerate_draft(enq, now)

    def _find_duplicate_enquiry(self, enq: Enquiry) -> Enquiry | None:
        ex = enq.extracted
        if not ex:
            return None
        cutoff = enq.message.received_at - timedelta(days=DUPLICATE_WINDOW_DAYS)
        phone = norm_phone(ex.telephone)
        for other in self.db.list_enquiries():
            if (other.id == enq.id or other.classification.category != enq.classification.category
                    or not other.extracted):
                continue
            if other.message.received_at < cutoff or other.message.received_at > enq.message.received_at:
                continue
            o = other.extracted
            same_email = ex.email and o.email and ex.email.lower() == o.email.lower()
            same_phone = phone and len(phone) >= 10 and phone == norm_phone(o.telephone)
            same_site = ex.site_postcode and o.site_postcode and ex.site_postcode == o.site_postcode
            if same_email or (same_phone and same_site):
                return other
        return None

    def _maybe_create_lead(self, enq: Enquiry, now: datetime) -> None:
        r, m, ex = enq.routing, enq.customer_match, enq.extracted
        if enq.lead_ref or not (r and r.confirmed and r.status == EnquiryStatus.ROUTED and m and ex):
            return
        if m.status == MatchStatus.POSSIBLE or enq.duplicate_of:
            return  # never create records on an uncertain match
        if m.status == MatchStatus.MATCHED and m.customer_id:
            cid = m.customer_id
        else:
            cid = self.jms.create_customer(ex)
            enq.customer_match = CustomerMatch(status=MatchStatus.NEW, customer_id=cid, note="New customer record created (mock JMS).")
            enq.log("jms", f"customer {cid} created", ts=now)
        sid = m.site_id if m.site_id else self.jms.create_site(cid, ex.site_address, ex.site_postcode)
        enq.lead_ref = self.jms.create_lead(enq.id, cid, sid, r.assignee_key, ex.service_type.value,
                                            ex.project_description or "")
        enq.log("jms", f"lead {enq.lead_ref} created (customer {cid}, site {sid})", ts=now)

    def _regenerate_draft(self, enq: Enquiry, now: datetime, actor: str = "system") -> EmailDraft | None:
        existing = [d for d in self.db.drafts_for(enq.id)]
        if any(d.status == DraftStatus.APPROVED_FOR_MANUAL_SEND for d in existing):
            return None  # already acknowledged; never overwrite an approved draft
        draft = build_draft(enq, self.cfg)
        for d in existing:
            if d.status == DraftStatus.PENDING_APPROVAL:
                d.status = DraftStatus.SUPERSEDED
                self.db.save_draft(d)
        if draft:
            draft.created_at = now
            self.db.save_draft(draft)
            enq.log("draft_created", f"{draft.draft_type.value} draft {draft.id} saved for approval (not sent)", actor=actor, ts=now)
        return draft

    # ================================================================ human actions
    def _load(self, enquiry_id: str) -> Enquiry:
        enq = self.db.get_enquiry(enquiry_id)
        if not enq:
            raise KeyError(enquiry_id)
        return enq

    def update_extracted(self, enquiry_id: str, changes: dict, user: str) -> Enquiry:
        enq = self._load(enquiry_id)
        assert enq.extracted
        data = enq.extracted.model_dump()
        data.update(changes)
        data["extraction_method"] = f"{enq.extracted.extraction_method}+edited"
        ex = ExtractedEnquiry.model_validate(data)
        ex.missing_information = compute_missing(ex)
        enq.extracted = ex
        enq.log("data_corrected", ", ".join(sorted(changes)), actor=user)
        self._evaluate(enq, utcnow())
        self.db.save_enquiry(enq)
        return enq

    def reclassify(self, enquiry_id: str, category: Category, user: str) -> Enquiry:
        enq = self._load(enquiry_id)
        enq.classification.category = category
        enq.classification.method = "manual"
        enq.classification.confidence = 1.0
        enq.log("reclassified", category.value, actor=user)
        if category in FILTERED_CATEGORIES:
            enq.routing = route(enq.classification, None, None, None, self.cfg)
            enq.status = EnquiryStatus.FILTERED
            enq.outcome = Outcome.NOT_APPLICABLE
            for d in self.db.drafts_for(enq.id):
                if d.status == DraftStatus.PENDING_APPROVAL:
                    d.status = DraftStatus.SUPERSEDED
                    self.db.save_draft(d)
        else:
            if enq.extracted is None:
                enq.extracted = extract_rules(enq.message)
            enq.outcome = Outcome.OPEN
            self._evaluate(enq, utcnow())
        self.db.save_enquiry(enq)
        return enq

    def set_location(self, enquiry_id: str, within_area: bool, user: str, note: str = "") -> Enquiry:
        enq = self._load(enquiry_id)
        prev = enq.location.distance_miles if enq.location else None
        enq.location = LocationCheck(
            status=LocationStatus.MANUALLY_CONFIRMED_IN if within_area else LocationStatus.MANUALLY_CONFIRMED_OUT,
            distance_miles=prev, method=f"manual review by {user}", note=note or "Location confirmed manually.")
        enq.log("location_confirmed", enq.location.status.value, actor=user)
        self._evaluate(enq, utcnow())
        self.db.save_enquiry(enq)
        return enq

    def confirm_customer(self, enquiry_id: str, customer_id: str | None, user: str) -> Enquiry:
        """customer_id=None -> confirmed as a NEW customer; otherwise link to the given existing customer."""
        enq = self._load(enquiry_id)
        if customer_id:
            enq.customer_match = CustomerMatch(status=MatchStatus.MATCHED, customer_id=customer_id, score=1.0,
                                               matched_on=["manual"], note=f"Existing customer confirmed by {user}.")
        else:
            enq.customer_match = CustomerMatch(status=MatchStatus.NEW, note=f"New customer confirmed by {user}.")
        enq.log("customer_confirmed", customer_id or "new customer", actor=user)
        self._evaluate(enq, utcnow())
        self.db.save_enquiry(enq)
        return enq

    def approve_routing(self, enquiry_id: str, assignee_key: str, user: str, clear_duplicate: bool = True) -> Enquiry:
        """Human confirms (or overrides) the assignment. Resolves the review flag."""
        enq = self._load(enquiry_id)
        assert enq.routing
        now = utcnow()
        r = enq.routing
        r.assignee_key = assignee_key
        r.assignee_name = self.cfg.estimator_name(assignee_key)
        r.confirmed = True
        r.needs_review = False
        r.trace.append(f"Human approval by {user}: assigned to {r.assignee_name}")
        r.rule_applied = f"{r.rule_applied} | approved by {user}"
        if assignee_key == "service_desk":
            r.status = EnquiryStatus.SERVICE_DESK
        elif r.status == EnquiryStatus.AWAITING_REVIEW:
            r.status = EnquiryStatus.ROUTED
        if clear_duplicate:
            enq.duplicate_of = None
        enq.manual_flags = []
        if enq.customer_match and enq.customer_match.status == MatchStatus.POSSIBLE:
            # Approving routing does not silently resolve an uncertain customer match.
            r.review_reasons = [x for x in r.review_reasons if "customer" in x.lower()]
            r.needs_review = bool(r.review_reasons)
        else:
            r.review_reasons = []
        enq.status = r.status
        enq.log("routing_approved", f"{r.assignee_name}", actor=user, ts=now)
        self._maybe_create_lead(enq, now)
        self._regenerate_draft(enq, now, actor=user)
        self.db.save_enquiry(enq)
        return enq

    def flag_for_review(self, enquiry_id: str, note: str, user: str) -> Enquiry:
        """Reviewer marks information as uncertain; keeps the enquiry in the review queue."""
        enq = self._load(enquiry_id)
        enq.manual_flags.append(note.strip() or "information uncertain")
        if enq.routing:
            enq.routing.needs_review = True
            enq.routing.review_reasons.append(f"Flagged by reviewer: {enq.manual_flags[-1]}")
        enq.log("flagged_for_review", enq.manual_flags[-1], actor=user)
        self.db.save_enquiry(enq)
        return enq

    def update_status(self, enquiry_id: str, status: EnquiryStatus, outcome: Outcome, user: str) -> Enquiry:
        enq = self._load(enquiry_id)
        enq.status, enq.outcome = status, outcome
        enq.log("status_updated", f"{status.value} / {outcome.value}", actor=user)
        self.db.save_enquiry(enq)
        return enq

    def edit_draft(self, draft_id: str, subject: str, body: str, to_address: str | None, user: str) -> EmailDraft:
        d = self.db.get_draft(draft_id)
        if not d or d.status != DraftStatus.PENDING_APPROVAL:
            raise ValueError("Only pending drafts can be edited")
        d.subject, d.body, d.to_address = subject, body, to_address or None
        self.db.save_draft(d)
        enq = self._load(d.enquiry_id)
        enq.log("draft_edited", d.id, actor=user)
        self.db.save_enquiry(enq)
        return d

    def approve_draft(self, draft_id: str, user: str) -> EmailDraft:
        """Marks the draft approved for MANUAL sending. Does not send anything."""
        d = self.db.get_draft(draft_id)
        if not d or d.status != DraftStatus.PENDING_APPROVAL:
            raise ValueError("Draft is not pending approval")
        enq = self._load(d.enquiry_id)
        # A generic acknowledgement (no estimator named) may be approved while routing is still under review.
        approve_draft(d, user)
        self.db.save_draft(d)
        enq.acknowledged_at = d.approved_at
        if enq.status in (EnquiryStatus.ROUTED,):
            enq.status = EnquiryStatus.ACKNOWLEDGED
        enq.log("draft_approved", f"{d.id} approved for manual send (not sent by system)", actor=user)
        self.db.save_enquiry(enq)
        return d

    def reject_draft(self, draft_id: str, user: str, reason: str = "") -> EmailDraft:
        d = self.db.get_draft(draft_id)
        if not d:
            raise KeyError(draft_id)
        d.status = DraftStatus.REJECTED
        self.db.save_draft(d)
        enq = self._load(d.enquiry_id)
        enq.log("draft_rejected", reason, actor=user)
        self.db.save_enquiry(enq)
        return d
