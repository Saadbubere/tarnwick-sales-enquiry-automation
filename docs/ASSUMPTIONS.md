# Assumptions and open questions

Items marked **CONFIRM** need a decision from Callum Hughes before go-live.

| # | Assumption | Why | Where to change |
|---|---|---|---|
| 1 | **CONFIRM** "Larger projects" means a stated value ≥ **£50,000** | Not defined by the client | `config/routing_rules.json` → `large_projects.min_value_gbp` |
| 2 | **CONFIRM** Small works (Jo) takes precedence over the discipline rules when the customer states a value ≤ £5,000 | Jo coordinates small works across all disciplines. Setting this to `false` makes it a conflict → review | `small_works_overrides_discipline` |
| 3 | A stated ceiling of exactly £5,000 ("under £5k" band) counts as small works | "Under £5k" web-form band | `routing.py` R6 |
| 4 | **CONFIRM** Office phone number. A placeholder `[[OFFICE_PHONE_NUMBER - NOT CONFIRMED]]` is used; emergency drafts cannot be approved until it is set and `office_phone_confirmed` is `true` | Rule 10: don't invent | `office_phone`, `office_phone_confirmed` |
| 5 | Unknown project value → human review with a *suggested* estimator. The acknowledgement does not name an estimator until routing is approved | Rules 6–7 + "name the estimator where an assignment is confirmed" | `routing.py` R8 |
| 6 | Multi-service = AC plus heating or ventilation. Heating + ventilation together is Marek's discipline, not multi-service | Marek covers both | `extractor.detect_service_type` |
| 7 | Mentions of *existing* equipment ("only the existing radiators") do not count as a service request | Avoids false multi-service | `extractor.EXISTING_CONTEXT_RE` |
| 8 | Distance uses an offline lookup of approximate postcode-area and town centroids. Results within ±6 miles of the limit, or not locatable, go to **manual review** | No geocoding service in the assessment; must not pretend to verify | `geography` config, `geo.py` |
| 9 | Leeds reference point is city centre (53.7997, -1.5492) | "within about 60 miles of Leeds" | `geography` |
| 10 | Tender alerts are filtered (logged, visible, no draft) and not routed as enquiries | Tenders are portal notices, not customer enquiries | `classifier.py` |
| 11 | A confident customer match requires an exact email, or the same company + same corporate email domain. Anything weaker but plausible → possible match → review | "Never create duplicate customer records" | `integrations/jms.py` |
| 12 | Duplicate-enquiry window is 14 days (same email, or same phone + postcode) | Reasonable for re-sends across channels | `pipeline.DUPLICATE_WINDOW_DAYS` |
| 13 | SLA is measured as (a) receipt → draft ready, and (b) receipt → human approval. Demo data simulates 5-minute polling | No live mailbox | `app.page_dashboard` |
| 14 | Service-desk requests get a handover acknowledgement draft; the service desk email is a placeholder | Rule 1 | `service_desk` |
| 15 | A breakdown from a non-customer that is not an emergency follows the normal sales rules | Only emergencies trigger rule 10 | `routing.py` |
| 16 | All sample people, companies and addresses are fictional. Phone numbers are in Ofcom drama ranges | Synthetic data | `sample_data.py` |
| 17 | Claude is optional (`ANTHROPIC_API_KEY`). The deterministic engine is the default and the fallback. Claude never makes routing decisions | No API key available; auditability | `.env`, `llm.py` |
| 18 | Rules-engine classifications below 60% confidence that are not filtered go to human review | "Flag uncertain outputs" | `pipeline.LOW_CONFIDENCE` |
| 19 | Duplicate-enquiry detection compares enquiries of the same category only, so a repair request isn't a duplicate of an earlier sales enquiry | Avoids false positives | `pipeline._find_duplicate_enquiry` |
| 20 | The Inbox page's "Check mailbox" fetches 3 pre-defined new messages from the mock mailbox (per browser session) | No live mailbox | `sample_data.NEW_ARRIVALS` |
