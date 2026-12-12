# Requirements and traceability

**Client:** Tarnwick Climate Services, Leeds. **Objective:** every genuine enquiry is acknowledged within one hour and
routed to the right person.

**Volumes:** about 60 emails a day (8–10 genuine). About 45 genuine enquiries a week: 30 by email, 10 by web form,
5 by phone.

## Functional requirements → implementation

| # | Requirement | Where | Test |
|---|---|---|---|
| F1 | Intake from M365 mailbox, website form, phone notes via one pipeline | `pipeline.Pipeline.process`, `sample_data.web_form_message/phone_message`, `integrations/mailbox.py` | `test_email_channel_processed`, `test_web_form_channel_processed`, `test_phone_channel_processed` |
| F2a | Uncertain classification → human review; reviewer can flag uncertain info | `pipeline.LOW_CONFIDENCE`, `Pipeline.flag_for_review` | `test_low_confidence_classification_goes_to_review`, `test_manual_flag_keeps_enquiry_in_review` |
| F2 | Classify: sales / supplier marketing / existing service / tender / job application / spam | `classifier.py` | `test_irrelevant_emails_filtered`, `test_mixed_inbox_has_60_emails_and_filters_noise` |
| F3 | Extract the 16 listed fields | `extractor.py`, `models.ExtractedEnquiry` | `test_extraction_fields` |
| F4 | Identify missing information and request it | `extractor.compute_missing`, `drafts._missing_block` | `test_missing_information_detected_and_requested` |
| F5 | Estimated value only if explicitly supplied | `extractor.extract_value` (+ `value_evidence`), LLM evidence guard in `llm.py` | `test_unknown_value_is_never_assumed_small` |
| R1 | Existing customer maintenance/repair → service desk | `routing.py` R1 | `test_existing_customer_service_goes_to_service_desk` |
| R2 | Air conditioning → Dana | R9 | `test_estimator_routing[ac_office]` |
| R3 | Heating & ventilation → Marek | R10 | `test_estimator_routing[heating_warehouse]`, `test_estimator_routing[ventilation_gym]` |
| R4 | Larger projects → Marek | R7 | `test_estimator_routing[large_hv]` |
| R5 | Likely < £5,000 → Jo | R6 (explicit value only) | `test_estimator_routing[small_works]`, `test_web_form_under_5k_band_goes_to_jo` |
| R6 | Multi-service or unclear value → human review | R4, R5, R8 | `test_multi_service_requires_review`, `test_value_range_straddling_threshold_requires_review` |
| R7 | Never invent a value; unknown → review, not "< £5k" | R8 | `test_unknown_value_is_never_assumed_small` |
| R8 | Sites within about 60 miles of Leeds | `geo.py`, R3 | `test_borderline_and_unknown_locations_flag_manual_review` |
| R9 | Outside area → polite decline draft | R3, `DraftType.OUT_OF_AREA_DECLINE` | `test_outside_area_gets_decline_draft` |
| R10 | Emergency non-customer → office phone (placeholder, flagged) | R2, `config.office_phone` | `test_emergency_non_customer_gets_phone_placeholder_and_flag`, `test_emergency_phone_note_with_negated_customer_status` |
| R11 | Rule conflicts → human review | R7 conflict, R6 config switch | `test_large_ac_project_conflict_requires_review` |
| A1 | Ack names the estimator only where assignment is confirmed | `drafts.build_draft` | `test_acknowledgement_content_rules`, `test_unknown_value_is_never_assumed_small` |
| A2 | Ack confirms receipt, requests missing info, no quote or date promises | `drafts.py` templates + `compliance_issues` | `test_acknowledgement_content_rules`, `test_compliance_check_blocks_prices_and_promises` |
| A3 | All outgoing email saved as a draft; never auto-send | `drafts.send_email`, `MockSharedMailbox.send` raise; approval = manual send | `test_drafts_are_never_sent` |
| A4 | Never generate, approve or send prices or quotations | Compliance check blocks approval | `test_compliance_check_blocks_prices_and_promises` |
| J1 | Look up customers and sites, create leads, avoid duplicate customers | `integrations/jms.py` | `test_existing_customer_linked_without_duplicate_record`, `test_new_customer_created_once` |
| J2 | Uncertain matches → human review, no record created | `MatchStatus.POSSIBLE` | `test_uncertain_match_flagged_and_no_record_created`, `test_duplicate_enquiry_across_channels` |
| D1 | Dashboard KPIs, channel, estimator, SLA, status and outcome | `app.page_dashboard` | `test_dashboard_starts_and_renders` |
| D2 | Inbox, New enquiry, Enquiry management, Human review, Email drafts, Reports pages | `app.py` | `test_all_pages_render`, `test_inbox_processes_mailbox_message` |
| H1 | Review and correct data, approve routing, update status, approve drafts | `Pipeline.update_extracted/approve_routing/update_status/approve_draft` | `test_routing_approval_regenerates_named_draft`, `test_human_correction_reroutes` |
| N1 | Persistence | `db.py` (SQLite) | `test_database_persistence` |

## Non-functional

- Python 3.12, Pydantic validation, type hints, logging, environment variables (`.env.example`), exception handling
  (the LLM falls back to rules; UI form errors are shown, not raised).
- Fully demonstrable offline with no API key.
