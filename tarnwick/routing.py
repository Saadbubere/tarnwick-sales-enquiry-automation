"""Tarnwick routing engine.

PRECEDENCE (evaluated top to bottom; first terminal rule wins):

  R0  Non-sales categories (marketing, tender, job application, spam) -> filtered, no draft.
  R1  Existing customer + maintenance/repair/service request          -> Service Desk.
  R2  Emergency breakdown from a NON-customer                          -> emergency signpost draft
                                                                          (office phone placeholder; flagged).
  R3  Site outside ~60 miles of Leeds                                  -> polite decline draft (review before send).
      Unknown / borderline location                                    -> continue, but flag for manual location review.
  R4  Multi-service enquiry (AC + heating/ventilation)                 -> human review (Callum / estimator).
  R5  Unknown service type                                             -> human review.
  R6  Explicit value ceiling <= £5,000                                         -> Jo (small works; overrides discipline, configurable).
  R7  Explicit value >= large-project threshold                        -> Marek; if service is AC this CONFLICTS with
                                                                          the AC rule -> human review.
  R8  Value NOT supplied / straddles thresholds                        -> human review, with discipline-based
                                                                          SUGGESTED estimator (never assume < £5k).
  R9  Air conditioning                                                 -> Dana.
  R10 Heating and/or ventilation                                       -> Marek.

Any review flag makes the assignment *unconfirmed*: acknowledgement drafts then do
not name an estimator until a human approves the routing.
"""
from __future__ import annotations

from .config import RoutingConfig
from .models import (
    FILTERED_CATEGORIES,
    Category,
    Classification,
    CustomerMatch,
    DraftType,
    EnquiryStatus,
    ExtractedEnquiry,
    LocationCheck,
    LocationStatus,
    MatchStatus,
    RoutingDecision,
    ServiceType,
    Urgency,
)

DISCIPLINE = {
    ServiceType.AIR_CONDITIONING: "dana",
    ServiceType.HEATING: "marek",
    ServiceType.VENTILATION: "marek",
    ServiceType.HEATING_VENTILATION: "marek",
}


def _decision(cfg: RoutingConfig, **kw) -> RoutingDecision:
    d = RoutingDecision(**kw)
    d.assignee_name = cfg.estimator_name(d.assignee_key)
    return d


def route(
    classification: Classification,
    extracted: ExtractedEnquiry | None,
    location: LocationCheck | None,
    customer: CustomerMatch | None,
    cfg: RoutingConfig,
) -> RoutingDecision:
    trace: list[str] = []
    director = cfg.sales_director["key"]

    # R0 ---------------------------------------------------------------
    if classification.category in FILTERED_CATEGORIES:
        return _decision(cfg, rule_applied=f"R0: filtered ({classification.category.value})",
                         status=EnquiryStatus.FILTERED, trace=["R0 matched: not a sales enquiry"])

    assert extracted is not None, "extracted data required for non-filtered messages"
    is_customer = (customer is not None and customer.status == MatchStatus.MATCHED) or extracted.existing_customer_claimed
    review: list[str] = []
    if customer and customer.status == MatchStatus.POSSIBLE:
        review.append("Possible existing customer match - confirm before creating records")

    # R1 ---------------------------------------------------------------
    emergency_noncustomer = (extracted.urgency == Urgency.EMERGENCY and classification.is_repair_or_breakdown
                             and not is_customer)
    if classification.category == Category.EXISTING_SERVICE or (classification.is_repair_or_breakdown and is_customer):
        if is_customer or not emergency_noncustomer:
            trace.append("R1 matched: existing customer service/repair request")
            if not is_customer:
                review.append("Service request but customer not found in job management system - verify customer status")
            return _decision(cfg, assignee_key="service_desk", confirmed=not review, rule_applied="R1: existing customer service -> Service Desk",
                             status=EnquiryStatus.SERVICE_DESK, draft_type=DraftType.SERVICE_DESK_HANDOVER,
                             needs_review=bool(review), review_reasons=review, trace=trace)
    trace.append("R1 not matched")

    # R2 ---------------------------------------------------------------
    if emergency_noncustomer:
        trace.append("R2 matched: emergency breakdown from non-customer")
        reasons = review + (["Office phone number is a placeholder - confirm before sending"] if not cfg.office_phone_confirmed else [])
        return _decision(cfg, suggested_assignee_key=director, rule_applied="R2: emergency non-customer -> signpost office phone",
                         status=EnquiryStatus.EMERGENCY_SIGNPOSTED, draft_type=DraftType.EMERGENCY_SIGNPOST,
                         needs_review=bool(reasons), review_reasons=reasons, trace=trace)
    trace.append("R2 not matched")

    # R3 ---------------------------------------------------------------
    loc_status = location.status if location else LocationStatus.UNKNOWN
    if loc_status in (LocationStatus.OUTSIDE_AREA, LocationStatus.MANUALLY_CONFIRMED_OUT):
        trace.append(f"R3 matched: outside area ({location.note if location else ''})")
        return _decision(cfg, suggested_assignee_key=director, rule_applied="R3: outside ~60 miles -> decline draft",
                         status=EnquiryStatus.DECLINED_OUT_OF_AREA, draft_type=DraftType.OUT_OF_AREA_DECLINE,
                         needs_review=True, review_reasons=review + ["Confirm out-of-area decline before sending"], trace=trace)
    if loc_status in (LocationStatus.UNKNOWN, LocationStatus.BORDERLINE):
        review.append(f"Manual location review: {location.note if location else 'no location supplied'}")
        trace.append("R3: location unverified -> flagged")
    else:
        trace.append("R3: within area")

    svc = extracted.service_type
    vmin, vmax = extracted.estimated_value_min, extracted.estimated_value_max
    small_max = cfg.small_works.max_value_gbp or 5000
    large_min = cfg.large_projects.min_value_gbp or 50000

    def review_decision(rule: str, reason: str, suggested: str | None) -> RoutingDecision:
        return _decision(cfg, suggested_assignee_key=suggested, rule_applied=rule, status=EnquiryStatus.AWAITING_REVIEW,
                         draft_type=DraftType.ACKNOWLEDGEMENT, needs_review=True,
                         review_reasons=review + [reason], trace=trace + [rule])

    # R4 / R5 -----------------------------------------------------------
    if svc == ServiceType.MULTI_SERVICE:
        return review_decision("R4: multi-service enquiry -> human review", "Multi-service enquiry (AC + heating/ventilation)", director)
    if svc == ServiceType.UNKNOWN:
        return review_decision("R5: service type unclear -> human review", "Service type could not be determined", director)

    discipline = DISCIPLINE[svc]
    assignee: str | None = None
    rule = ""
    # R6 ----------------------------------------------------------------
    if vmax is not None and vmax <= small_max and (vmin is None or vmin < small_max):
        if cfg.small_works_overrides_discipline:
            assignee, rule = cfg.small_works.estimator, f"R6: explicit value < £{small_max:,.0f} -> small works"
        else:
            return review_decision("R6: small works conflicts with discipline", "Small works vs discipline estimator conflict", cfg.small_works.estimator)
    # R7 ----------------------------------------------------------------
    elif vmin is not None and vmin >= large_min:
        large = cfg.large_projects.estimator
        if discipline != large:
            return review_decision(
                "R7: large project conflicts with discipline rule",
                f"Rule conflict: large project (>= £{large_min:,.0f}) -> {cfg.estimator_name(large)}, but service suggests {cfg.estimator_name(discipline)}",
                large,
            )
        assignee, rule = large, f"R7: explicit value >= £{large_min:,.0f} -> larger projects"
    # R8 ----------------------------------------------------------------
    elif vmin is None and vmax is None:
        return review_decision("R8: project value not supplied -> human review",
                               "Project value unknown - not assumed to be under £5,000", discipline)
    elif (vmin is not None and vmin < small_max) and (vmax is None or vmax > small_max):
        return review_decision("R8: value range straddles £5,000 -> human review",
                               "Stated value range straddles the small-works threshold", discipline)
    else:
        # R9 / R10: mid-band value, discipline decides
        assignee = discipline
        rule = "R9: air conditioning -> Dana" if discipline == "dana" else "R10: heating/ventilation -> Marek"

    trace.append(rule)
    confirmed = not review
    return _decision(
        cfg, assignee_key=assignee, suggested_assignee_key=assignee, confirmed=confirmed, rule_applied=rule,
        status=EnquiryStatus.ROUTED if confirmed else EnquiryStatus.AWAITING_REVIEW,
        draft_type=DraftType.ACKNOWLEDGEMENT, needs_review=not confirmed, review_reasons=review, trace=trace,
    )
