"""End-to-end and rule tests for the Tarnwick enquiry pipeline."""
from datetime import timedelta

import pytest

from tarnwick.classifier import classify_rules
from tarnwick.db import Database
from tarnwick.demo import load_demo
from tarnwick.drafts import DraftOnlyViolation, compliance_issues, send_email
from tarnwick.extractor import extract_rules
from tarnwick.integrations.mailbox import MockSharedMailbox
from tarnwick.models import (
    Category,
    Channel,
    DraftStatus,
    DraftType,
    EnquiryStatus,
    LocationStatus,
    MatchStatus,
    ServiceType,
    Urgency,
)
from tarnwick.pipeline import Pipeline
from tarnwick.sample_data import (
    GENUINE_EMAILS,
    JMS_CUSTOMERS,
    JOBS,
    PHONE_NOTES,
    SERVICE_EMAILS,
    SPAM,
    SUPPLIER,
    TENDERS,
    WEB_FORMS,
    build_mixed_inbox,
    phone_message,
    web_form_message,
)
from tests.conftest import email

GEN = {d["key"]: d for d in GENUINE_EMAILS}


def _email_from(d):
    return email(d["body"], d["subject"], d["sender_email"], d["sender_name"], d.get("attachments"))


# ------------------------------------------------------------------ intake channels
def test_email_channel_processed(pipe):
    enq = pipe.process(_email_from(GEN["ac_office"]))
    assert enq.message.channel == Channel.EMAIL
    assert enq.classification.category == Category.SALES_ENQUIRY
    assert enq.routing.assignee_key == "dana" and enq.routing.confirmed


def test_web_form_channel_processed(pipe):
    enq = pipe.process(web_form_message(WEB_FORMS[0]["fields"]))
    assert enq.message.channel == Channel.WEB_FORM
    assert enq.classification.category == Category.SALES_ENQUIRY
    assert enq.extracted.company_name == "Grant & Webb Solicitors LLP"
    assert enq.routing.assignee_key == "dana"


def test_phone_channel_processed(pipe):
    p = PHONE_NOTES[0]
    enq = pipe.process(phone_message(p["caller"], p["number"], p["note"]))
    assert enq.message.channel == Channel.PHONE
    assert enq.classification.category == Category.SALES_ENQUIRY
    assert enq.extracted.telephone and enq.extracted.email is None
    assert "An email address" in enq.extracted.missing_information


# ------------------------------------------------------------------ filtering
@pytest.mark.parametrize("items,expected", [
    (SUPPLIER, Category.SUPPLIER_MARKETING), (TENDERS, Category.TENDER_ALERT),
    (JOBS, Category.JOB_APPLICATION), (SPAM, Category.SPAM),
])
def test_irrelevant_emails_filtered(pipe, items, expected):
    for subject, body in items:
        enq = pipe.process(email(body, subject, sender="noreply@vendor.example", name="Vendor"))
        assert enq.classification.category == expected, subject
        assert enq.status == EnquiryStatus.FILTERED
        assert pipe.db.drafts_for(enq.id) == []  # no draft for filtered mail


def test_mixed_inbox_has_60_emails_and_filters_noise(pipe):
    inbox = build_mixed_inbox()
    assert len(inbox) == 60
    results = [pipe.process(m) for m in inbox]
    genuine = [e for e in results if e.classification.category == Category.SALES_ENQUIRY]
    assert 8 <= len(genuine) <= 12
    assert sum(e.status == EnquiryStatus.FILTERED for e in results) >= 44


# ------------------------------------------------------------------ routing
@pytest.mark.parametrize("key,assignee,rule", [
    ("ac_office", "dana", "R9"),
    ("heating_warehouse", "marek", "R10"),
    ("large_hv", "marek", "R7"),
    ("small_works", "jo", "R6"),
    ("ventilation_gym", "marek", "R10"),
])
def test_estimator_routing(pipe, key, assignee, rule):
    enq = pipe.process(_email_from(GEN[key]))
    assert enq.routing.assignee_key == assignee
    assert enq.routing.rule_applied.startswith(rule)
    assert enq.routing.confirmed and enq.status == EnquiryStatus.ROUTED


def test_web_form_under_5k_band_goes_to_jo(pipe):
    enq = pipe.process(web_form_message(WEB_FORMS[1]["fields"]))
    assert enq.routing.assignee_key == "jo"


def test_multi_service_requires_review(pipe):
    enq = pipe.process(_email_from(GEN["multi_service"]))
    assert enq.extracted.service_type == ServiceType.MULTI_SERVICE
    assert enq.routing.needs_review and not enq.routing.confirmed
    assert enq.routing.assignee_key is None


def test_large_ac_project_conflict_requires_review(pipe):
    p = PHONE_NOTES[0]
    enq = pipe.process(phone_message(p["caller"], p["number"], p["note"]))
    assert enq.routing.rule_applied.startswith("R7")
    assert enq.routing.needs_review and any("conflict" in r.lower() for r in enq.routing.review_reasons)


def test_existing_customer_service_goes_to_service_desk(pipe):
    for d in SERVICE_EMAILS:
        enq = pipe.process(_email_from(d))
        assert enq.status == EnquiryStatus.SERVICE_DESK, d["subject"]
        assert enq.routing.assignee_key == "service_desk"
        assert enq.customer_match.status == MatchStatus.MATCHED
        assert enq.lead_ref is None  # service work is not a sales lead


def test_emergency_non_customer_gets_phone_placeholder_and_flag(pipe, cfg):
    enq = pipe.process(_email_from(GEN["emergency_noncustomer"]))
    assert enq.extracted.urgency == Urgency.EMERGENCY
    assert enq.status == EnquiryStatus.EMERGENCY_SIGNPOSTED
    assert any("placeholder" in r.lower() for r in enq.routing.review_reasons)
    draft = pipe.db.drafts_for(enq.id)[0]
    assert draft.draft_type == DraftType.EMERGENCY_SIGNPOST
    assert cfg.office_phone in draft.body
    with pytest.raises(ValueError, match="placeholder"):
        pipe.approve_draft(draft.id, "tester")


def test_emergency_phone_note_with_negated_customer_status(pipe):
    p = PHONE_NOTES[1]  # "Not an existing customer"
    enq = pipe.process(phone_message(p["caller"], p["number"], p["note"]))
    assert enq.status == EnquiryStatus.EMERGENCY_SIGNPOSTED


def test_outside_area_gets_decline_draft(pipe):
    enq = pipe.process(_email_from(GEN["out_of_area"]))
    assert enq.location.status == LocationStatus.OUTSIDE_AREA
    assert enq.location.distance_miles > 100
    assert enq.status == EnquiryStatus.DECLINED_OUT_OF_AREA
    draft = pipe.db.drafts_for(enq.id)[0]
    assert draft.draft_type == DraftType.OUT_OF_AREA_DECLINE
    assert "outside the area" in draft.body


def test_borderline_and_unknown_locations_flag_manual_review(pipe):
    enq = pipe.process(_email_from(GEN["borderline"]))
    assert enq.location.status == LocationStatus.BORDERLINE
    assert enq.routing.needs_review and not enq.routing.confirmed
    enq2 = pipe.process(email("We need air conditioning for our office. Budget £10,000.", "AC"))
    assert enq2.location.status == LocationStatus.UNKNOWN
    assert any("location" in r.lower() for r in enq2.routing.review_reasons)
    # manual confirmation resolves the location flag
    enq = pipe.set_location(enq.id, True, "tester")
    assert enq.location.status == LocationStatus.MANUALLY_CONFIRMED_IN
    assert enq.routing.confirmed and enq.routing.assignee_key == "marek"


# ------------------------------------------------------------------ extraction & missing info
def test_extraction_fields(pipe):
    ex = extract_rules(_email_from(GEN["ac_office"]))
    assert ex.customer_name == "Sarah Bennett"
    assert ex.company_name == "Northgate Accountants Ltd"
    assert ex.email == "sarah.bennett@northgate-accountants.co.uk"
    assert ex.telephone.startswith("0113")
    assert ex.site_postcode == "LS1 4DL"
    assert ex.premises_type == "office"
    assert ex.service_type == ServiceType.AIR_CONDITIONING  # existing radiators are not a heating request
    assert ex.estimated_value_min == ex.estimated_value_max == 18000
    assert "£18,000" in ex.value_evidence
    assert ex.attachments_available
    assert ex.timescale and "May" in ex.timescale
    assert ex.site_visit_availability


def test_missing_information_detected_and_requested(pipe):
    enq = pipe.process(_email_from(GEN["unknown_value_ac"]))
    missing = enq.extracted.missing_information
    assert any("site address" in m.lower() for m in missing)
    assert any("timescale" in m.lower() for m in missing)
    assert any("budget" in m.lower() for m in missing)
    draft = pipe.db.drafts_for(enq.id)[0]
    assert "could you please reply with the following" in draft.body
    assert "timescale" in draft.body.lower()


def test_unknown_value_is_never_assumed_small(pipe):
    enq = pipe.process(_email_from(GEN["unknown_value_ac"]))
    assert enq.extracted.estimated_value_min is None and enq.extracted.estimated_value_max is None
    assert enq.routing.rule_applied.startswith("R8")
    assert enq.routing.assignee_key is None
    assert enq.routing.suggested_assignee_key == "dana"  # suggestion only
    assert enq.routing.needs_review
    draft = pipe.db.drafts_for(enq.id)[0]
    assert "Dana" not in draft.body  # unconfirmed estimator not named


def test_value_range_straddling_threshold_requires_review(pipe):
    enq = pipe.process(email("We need our heating system replaced at our office, Leeds LS2 8AA. "
                             "Budget somewhere between £4,000 and £8,000.", "Heating"))
    assert enq.extracted.estimated_value_min == 4000 and enq.extracted.estimated_value_max == 8000
    assert enq.routing.rule_applied.startswith("R8") and enq.routing.needs_review


# ------------------------------------------------------------------ duplicates
def test_existing_customer_linked_without_duplicate_record(pipe):
    before = len(pipe.jms.table("jms_customers"))
    enq = pipe.process(_email_from(GEN["existing_new_site"]))
    assert enq.customer_match.status == MatchStatus.MATCHED
    assert enq.customer_match.customer_id == "CUST-1004"
    assert enq.lead_ref
    assert len(pipe.jms.table("jms_customers")) == before  # no duplicate customer
    lead = next(row for row in pipe.jms.table("jms_leads") if row["ref"] == enq.lead_ref)
    assert lead["customer_id"] == "CUST-1004"


def test_uncertain_match_flagged_and_no_record_created(pipe):
    before = len(pipe.jms.table("jms_customers"))
    enq = pipe.process(_email_from(GEN["possible_dup_customer"]))
    assert enq.customer_match.status == MatchStatus.POSSIBLE
    assert enq.routing.needs_review and enq.lead_ref is None
    assert len(pipe.jms.table("jms_customers")) == before
    # human confirms the existing customer -> lead created against existing record
    enq = pipe.confirm_customer(enq.id, "CUST-1003", "tester")
    assert enq.customer_match.status == MatchStatus.MATCHED
    assert enq.lead_ref and len(pipe.jms.table("jms_customers")) == before


def test_company_domain_match(pipe):
    from tarnwick.models import ExtractedEnquiry
    m = pipe.jms.find_customer(ExtractedEnquiry(email="new.person@calderbrook-logistics.co.uk",
                                                company_name="Calderbrook Logistics Limited"))
    assert m.status == MatchStatus.MATCHED and m.customer_id == "CUST-1002"


def test_new_customer_created_once(pipe):
    enq = pipe.process(_email_from(GEN["heating_warehouse"]))
    assert enq.lead_ref
    custs = [c for c in pipe.jms.table("jms_customers") if c["email"] == "phil.ogden@ogdenfreight.co.uk"]
    assert len(custs) == 1
    # Same customer enquires again via web form -> flagged as duplicate enquiry, not re-created
    again = pipe.process(web_form_message({"Name": "Phil Ogden", "Email": "phil.ogden@ogdenfreight.co.uk",
                                           "Service": "Heating", "Message": "Following up on warehouse heating",
                                           "Site address": "Unit 9, Normanton Industrial Estate, Wakefield WF6 1TN"}))
    assert again.customer_match.status == MatchStatus.MATCHED
    assert again.duplicate_of == enq.id
    assert len([c for c in pipe.jms.table("jms_customers") if c["email"] == "phil.ogden@ogdenfreight.co.uk"]) == 1


def test_duplicate_enquiry_across_channels(pipe):
    first = pipe.process(_email_from(GEN["unknown_value_ac"]))
    second = pipe.process(web_form_message(WEB_FORMS[3]["fields"]))
    assert second.duplicate_of == first.id
    assert any("duplicate" in r.lower() for r in second.routing.review_reasons)


# ------------------------------------------------------------------ drafts: draft-only behaviour
def test_drafts_are_never_sent(pipe):
    enq = pipe.process(_email_from(GEN["ac_office"]))
    drafts = pipe.db.drafts_for(enq.id)
    assert len(drafts) == 1 and drafts[0].status == DraftStatus.PENDING_APPROVAL
    with pytest.raises(DraftOnlyViolation):
        send_email(drafts[0])
    with pytest.raises(DraftOnlyViolation):
        MockSharedMailbox().send(drafts[0])
    approved = pipe.approve_draft(drafts[0].id, "Callum Hughes")
    assert approved.status == DraftStatus.APPROVED_FOR_MANUAL_SEND  # approved for MANUAL send only
    assert pipe.db.get_enquiry(enq.id).status == EnquiryStatus.ACKNOWLEDGED


def test_acknowledgement_content_rules(pipe):
    enq = pipe.process(_email_from(GEN["ac_office"]))
    body = pipe.db.drafts_for(enq.id)[0].body
    assert "Dana Whitlock" in body  # confirmed estimator named
    assert "received your enquiry" in body
    assert "£" not in body
    assert compliance_issues(body) == []
    assert "not a quotation" in body


def test_compliance_check_blocks_prices_and_promises(pipe):
    assert compliance_issues("The price will be £4,500") != []
    assert compliance_issues("We will send a quote tomorrow") != []
    assert compliance_issues("We will complete by Friday") != []
    enq = pipe.process(_email_from(GEN["ac_office"]))
    d = pipe.db.drafts_for(enq.id)[0]
    pipe.edit_draft(d.id, d.subject, d.body + "\nThe cost will be £9,000.", d.to_address, "tester")
    with pytest.raises(ValueError):
        pipe.approve_draft(d.id, "tester")


def test_routing_approval_regenerates_named_draft(pipe):
    enq = pipe.process(_email_from(GEN["unknown_value_ac"]))
    enq = pipe.approve_routing(enq.id, "dana", "Callum Hughes")
    assert enq.routing.confirmed and enq.status == EnquiryStatus.ROUTED and enq.lead_ref
    drafts = pipe.db.drafts_for(enq.id)
    assert [d.status for d in drafts].count(DraftStatus.SUPERSEDED) == 1
    current = [d for d in drafts if d.status == DraftStatus.PENDING_APPROVAL][0]
    assert "Dana Whitlock" in current.body


def test_human_correction_reroutes(pipe):
    enq = pipe.process(_email_from(GEN["unknown_value_ac"]))
    enq = pipe.update_extracted(enq.id, {"estimated_value_min": 15000, "estimated_value_max": 15000,
                                         "value_evidence": "Confirmed by phone", "site_postcode": "HD1 4EN",
                                         "site_address": "12 Greenhead Road, Huddersfield HD1 4EN"}, "tester")
    assert enq.routing.assignee_key == "dana" and enq.routing.confirmed


# ------------------------------------------------------------------ persistence & demo
def test_database_persistence(tmp_path, cfg):
    path = tmp_path / "persist.db"
    p1 = Pipeline(Database(path), cfg)
    p1.jms.seed(JMS_CUSTOMERS)
    enq = p1.process(_email_from(GEN["ac_office"]))
    p2 = Pipeline(Database(path), cfg)  # fresh connection
    loaded = p2.db.get_enquiry(enq.id)
    assert loaded is not None and loaded.routing.assignee_key == "dana"
    assert len(p2.db.drafts_for(enq.id)) == 1
    assert len(loaded.history) >= 5
    with pytest.raises(ValueError):
        p2.process(enq.message)  # idempotent: same message not processed twice


def test_demo_loader_and_sla(pipe):
    counts = load_demo(pipe)
    assert sum(counts.values()) == 67
    for d in pipe.db.list_drafts():
        enq = pipe.db.get_enquiry(d.enquiry_id)
        assert d.created_at - enq.message.received_at <= timedelta(minutes=60)


def test_classifier_confidence_for_vague_message():
    c = classify_rules(email("hello", "hi"))
    assert c.confidence < 0.5


def test_genuine_enquiry_classification(pipe):
    for d in GENUINE_EMAILS:
        assert pipe.process(_email_from(d)).classification.category == Category.SALES_ENQUIRY, d["subject"]


def test_missing_site_address_flagged(pipe):
    enq = pipe.process(_email_from(GEN["unknown_value_ac"]))  # no address or postcode supplied
    assert enq.extracted.site_address is None
    assert "The full site address including postcode" in enq.extracted.missing_information


def test_low_confidence_classification_goes_to_review(pipe):
    import tarnwick.pipeline as pl
    from tarnwick.models import Classification
    orig = pl.classify_rules
    pl.classify_rules = lambda m: Classification(category=Category.SALES_ENQUIRY, confidence=0.5, method="rules")
    try:
        enq = pipe.process(_email_from(GEN["ac_office"]))
    finally:
        pl.classify_rules = orig
    assert enq.routing.needs_review and not enq.routing.confirmed
    assert any("Low classification confidence" in r for r in enq.routing.review_reasons)


def test_manual_flag_keeps_enquiry_in_review(pipe):
    enq = pipe.process(_email_from(GEN["ac_office"]))
    enq = pipe.flag_for_review(enq.id, "postcode looks wrong", "tester")
    assert enq.needs_review and any("postcode looks wrong" in r for r in enq.routing.review_reasons)
    enq = pipe.update_extracted(enq.id, {"timescale": "June"}, "tester")  # flag survives re-evaluation
    assert enq.needs_review
    enq = pipe.approve_routing(enq.id, "dana", "tester")
    assert not enq.routing.needs_review


def test_service_request_not_flagged_as_duplicate_of_sales(pipe):
    sales = pipe.process(_email_from(GEN["existing_new_site"]))
    from tarnwick.sample_data import new_arrivals
    repair = pipe.process(new_arrivals()[2])
    assert repair.status == EnquiryStatus.SERVICE_DESK and repair.duplicate_of is None
    assert sales.lead_ref
