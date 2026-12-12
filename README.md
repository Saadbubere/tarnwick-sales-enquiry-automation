# Tarnwick Sales Enquiry Automation — prototype

Working prototype for **Tarnwick Climate Services** (commercial HVAC, Leeds). It triages a mixed shared sales inbox,
website forms and reception phone notes. It then extracts enquiry details, applies Tarnwick's routing rules, checks for
existing customers and duplicates, and queues personalised acknowledgement **drafts** for human approval.

> **Draft-only.** The system never sends email. No code path sends mail: `send_email()` and the mailbox
> adapters' `send()` raise `DraftOnlyViolation`. Approving a draft marks it *approved for manual send*.
>
> **No live integrations.** Microsoft 365 and the job management system are integration-ready adapters with
> realistic local mocks. Nothing here connects to Tarnwick's real systems.
>
> **No API key required.** A deterministic local classification and extraction engine runs by default. Claude
> extraction is optional (set `ANTHROPIC_API_KEY`). Routing is always rule-based code.

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; works as-is with no API key
streamlit run app.py            # http://localhost:8501
```

The database ships pre-loaded. **Load demo data** in the sidebar resets it to 60 mixed emails, 4 website forms and 3 phone messages.

Run the tests with `pytest -q` (46 tests, including Streamlit start-up and page tests). Lint with `ruff check . --exclude .venv`.

**Launch command:** `cd /Users/saad/tarnwick-automation && source .venv/bin/activate && streamlit run app.py`

## Business problem

About 60 emails a day reach a mixed shared sales inbox; only 8–10 are genuine new enquiries (about 45 a week across
email, website and phone). Estimators sort mail between site visits, responses take 2–3 days and some enquiries are
missed. **Goal:** every genuine enquiry is acknowledged within one hour and routed to the right person.

## Technology stack

Python 3.12 · Streamlit · Pydantic v2 · SQLite · Pandas · Pytest · Ruff · optional Anthropic SDK (off without a key).

## Application sections

| Page | Purpose |
|---|---|
| Dashboard | KPIs, SLA, category / channel / estimator charts, status and outcome |
| Inbox | Fetch from the mock mailbox and process messages one by one; view every message with its classification and extracted data; filtered messages marked 🚫 |
| New enquiry | Simulate an email, a website form or a reception phone message |
| Enquiry management | All genuine enquiries and service requests: customer, project, estimator, missing info, location, duplicate warnings, status |
| Human review | Correct fields, re-classify, confirm location or customer, approve or override routing, flag uncertain information, update status |
| Email drafts | View, edit, approve for manual send, keep pending or reject. Nothing is sent |
| Reports | Classification breakdown, channel, estimator, status, processing and response times |
| Customers & leads | Mock job-management customers, sites, leads and flagged matches |
| Settings & rules | Routing precedence, configuration, AI engine status |

## What it does

| Area | Implementation |
|---|---|
| Multi-channel intake | Email, website form and reception phone note are normalised into one `InboundMessage` and processed by one `Pipeline` |
| Email filtering | Sales enquiry, existing-customer service, supplier marketing, tender alert, job application, spam/irrelevant |
| Extraction | Name, company, email, phone, site address and postcode, premises, equipment, service, description, value (**only if stated**, with verbatim evidence), timescale, attachments, site-visit availability, customer status, urgency, missing info |
| Routing | All 10 client rules, with documented precedence (R0–R10) and conflict-to-review. Configured in `config/routing_rules.json` |
| Geography | Configurable Leeds reference point and 60-mile radius. An offline, approximate postcode-area and town lookup; unknown or borderline locations go to **manual location review** |
| Drafts | Acknowledgement, service-desk handover, emergency signpost (phone **placeholder**, approval blocked until confirmed) and out-of-area decline. A compliance check blocks prices, quotations and date promises |
| Customers | Duplicate detection on email, company, domain, phone and site postcode. Uncertain matches go to review and **no record is created**. Leads are created in the mock job management system |
| Human-in-the-loop | Correct extracted data, re-classify, confirm location or customer, approve or override routing, flag uncertain information, edit, approve, keep pending or reject drafts, update status and outcome. Low-confidence classifications go to review automatically. Full processing history |
| Dashboard | Totals, genuine enquiries, filtered, high priority, awaiting review, drafts pending, by channel, by estimator, SLA, status and outcome |

## Project layout

```
app.py                      Streamlit UI
config/routing_rules.json   Team, thresholds, geography, office phone placeholder, SLA
tarnwick/
  models.py                 Pydantic domain models
  classifier.py             Deterministic classifier
  extractor.py              Deterministic extraction + missing-information detection
  llm.py                    OPTIONAL Claude adapter (falls back to rules on any failure)
  geo.py                    Distance check + manual-review statuses
  routing.py                Routing engine (precedence documented in module docstring)
  drafts.py                 Draft templates, compliance check, draft-only guard
  pipeline.py               Shared pipeline + human actions
  db.py                     SQLite repository
  integrations/mailbox.py   M365 adapter contract, mock, Graph skeleton (no send)
  integrations/jms.py       Job management adapter contract + mock with duplicate detection
  sample_data.py, demo.py   Synthetic data + demo loader
tests/                      pytest suite
docs/                       Requirements, architecture, assumptions, testing, demo script
```

See `docs/` for details. `docs/ASSUMPTIONS.md` lists the items that need client confirmation.

## Known limitations

- Microsoft 365 and job management integrations are **simulated** (mock adapters). No live connection.
- Location checks are approximate (offline postcode-area and town lookup). Uncertain cases go to manual review.
- The rules engine is tuned on synthetic data. Validate on a sample of the real inbox (shadow mode) before go-live.
- Single-user SQLite. No authentication; the "Signed in as" box only records who did what in the audit history.
