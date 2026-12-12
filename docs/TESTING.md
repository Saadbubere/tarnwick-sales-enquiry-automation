# Testing

```bash
cd /Users/saad/tarnwick-automation && source .venv/bin/activate
pytest -q                       # 46 tests
ruff check . --exclude .venv    # lint (config in pyproject.toml)
```

**Latest results (run 12 Dec 2026):** `46 passed` and Ruff `All checks passed!`. No type checker is configured.

Tests force `TARNWICK_USE_LLM=off`, so they always exercise the deterministic engine. Each test uses a temporary
SQLite database seeded with the mock job-management customers.

| Required area | Tests (`tests/test_pipeline.py` unless noted) |
|---|---|
| All three intake channels | `test_email_channel_processed`, `test_web_form_channel_processed`, `test_phone_channel_processed` |
| Genuine enquiry classification | `test_genuine_enquiry_classification` (all 12 genuine sample emails) |
| Supplier / tender / job / spam filtering | `test_irrelevant_emails_filtered` (×4 categories, no drafts created), `test_mixed_inbox_has_60_emails_and_filters_noise` |
| AC / heating / ventilation / small works routing | `test_estimator_routing` (Dana, Marek heating, Marek large, Jo, Marek ventilation), `test_web_form_under_5k_band_goes_to_jo` |
| Multi-service and rule conflicts | `test_multi_service_requires_review`, `test_large_ac_project_conflict_requires_review` |
| Unknown project value | `test_unknown_value_is_never_assumed_small`, `test_value_range_straddling_threshold_requires_review` |
| Existing customer service routing | `test_existing_customer_service_goes_to_service_desk`, `test_service_request_not_flagged_as_duplicate_of_sales` |
| Emergency non-customer | `test_emergency_non_customer_gets_phone_placeholder_and_flag`, `test_emergency_phone_note_with_negated_customer_status` |
| Outside area / unverified location | `test_outside_area_gets_decline_draft`, `test_borderline_and_unknown_locations_flag_manual_review` |
| Missing information | `test_missing_information_detected_and_requested`, `test_missing_site_address_flagged`, `test_extraction_fields` |
| Uncertainty → review | `test_low_confidence_classification_goes_to_review`, `test_manual_flag_keeps_enquiry_in_review`, `test_classifier_confidence_for_vague_message` |
| Duplicate detection | `test_existing_customer_linked_without_duplicate_record`, `test_uncertain_match_flagged_and_no_record_created`, `test_company_domain_match`, `test_new_customer_created_once`, `test_duplicate_enquiry_across_channels` |
| Draft-only email behaviour | `test_drafts_are_never_sent`, `test_acknowledgement_content_rules`, `test_compliance_check_blocks_prices_and_promises`, `test_routing_approval_regenerates_named_draft` |
| Human review | `test_human_correction_reroutes`, `test_routing_approval_regenerates_named_draft` |
| SQLite persistence | `test_database_persistence` (reopen DB, idempotent re-processing) |
| Dashboard start-up and all pages | `tests/test_app.py`: `test_dashboard_starts_and_renders`, `test_all_pages_render`, `test_inbox_processes_mailbox_message` |
| Demo / SLA | `test_demo_loader_and_sla` |

## Manual verification performed (Chrome, http://localhost:8501)

- **Dashboard** with stored demo data: 67 messages, 18 genuine, 45 filtered.
- **Inbox:** *Check mailbox (mock)* → *Process this message* (Hannah Lee). It was classified as a sales enquiry and
  sent to review under R8 (no value), with the extracted fields shown.
- **Human review:** *Confirm within area* on the Scarborough hotel re-routed it to Marek.
- **Enquiry management, Reports and Email drafts** pages render stored data. All drafts show
  `pending_approval`; nothing is sent.

## Known limitations

- The rules engine is tuned on the synthetic dataset. Measure precision and recall on real inbox samples before
  go-live (2-week shadow mode recommended).
- Location is approximate by design; anything uncertain goes to manual review.
