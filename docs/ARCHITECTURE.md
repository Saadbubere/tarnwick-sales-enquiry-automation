# Architecture

## Workflow

```mermaid
flowchart TD
    A1[M365 shared mailbox<br/>MailboxAdapter - mock] --> N[Normalise to InboundMessage]
    A2[Website form] --> N
    A3[Reception phone note] --> N
    N --> C{Classify<br/>rules engine / optional Claude}
    C -->|supplier marketing, tender,<br/>job application, spam| F[Filtered - logged, no draft]
    C -->|sales enquiry or<br/>existing-customer service| E[Extract fields<br/>+ missing information]
    E --> G[Geographic check<br/>Leeds ~60 mi, approx.]
    G --> M[Customer / duplicate check<br/>JobManagementAdapter - mock]
    M --> R{Routing engine<br/>R1-R10 precedence}
    R -->|existing customer service| SD[Service Desk handover draft]
    R -->|emergency non-customer| EM[Emergency signpost draft<br/>phone placeholder - flagged]
    R -->|outside area| DEC[Decline draft - review]
    R -->|conflict / multi-service /<br/>unknown value or location /<br/>possible duplicate| HR[Human review queue<br/>generic ack draft]
    R -->|confirmed| AS[Assign Dana / Marek / Jo<br/>create lead in JMS]
    AS --> ACK[Named acknowledgement draft]
    HR -->|human approves routing| AS
    SD & EM & DEC & ACK & HR --> Q[(Draft queue - SQLite)]
    Q --> AP{Human approval}
    AP -->|approved| MS[Approved for MANUAL send<br/>system never sends]
    AP -->|rejected / edited| Q
```

## Components

| Layer | Module | Notes |
|---|---|---|
| UI | `app.py` (Streamlit) | Dashboard, Inbox (mock mailbox queue), New enquiry, Enquiry management, Human review, Email drafts, Reports, mock JMS views, settings. UI only calls `Pipeline` methods; no business logic in the UI |
| Orchestration | `pipeline.py` | One `process()` for all channels; human actions re-run evaluation and keep manual decisions |
| Intelligence | `classifier.py`, `extractor.py`, `llm.py` | Deterministic by default. Claude adapter is optional; the model never routes |
| Rules | `routing.py`, `config/routing_rules.json` | Precedence in code, values in config |
| Geography | `geo.py` | `GeocoderAdapter` protocol; `OfflineGeocoder` is approximate |
| Drafts | `drafts.py` | Templates, compliance check, approval blockers, `send_email` raises |
| Integrations | `integrations/mailbox.py`, `integrations/jms.py` | Protocols + mocks. Graph skeleton documents draft-only endpoints |
| Persistence | `db.py` | SQLite: `enquiries`, `drafts`, mock `jms_*` tables. Enquiry stored as validated JSON plus indexed columns |

## Routing precedence

The first terminal rule wins. Any review flag makes the assignment *unconfirmed*, and the acknowledgement then names
no estimator.

| Rule | Condition | Result |
|---|---|---|
| R0 | Supplier marketing, tender, job application, spam | Filtered, no draft |
| R1 | Existing customer (JMS match or stated) + service, maintenance or repair | Service Desk handover |
| R2 | Emergency breakdown and **not** a customer | Signpost office phone (placeholder flagged; approval blocked until configured) |
| R3 | Outside radius | Decline draft (review before send). Unknown or borderline → manual location review flag |
| R4 | Multi-service (AC + heating/ventilation) | Human review (Callum) |
| R5 | Service unclear | Human review |
| R6 | Explicit value ceiling ≤ £5,000 | Jo. Overrides discipline (configurable `small_works_overrides_discipline`; if false, conflict → review) |
| R7 | Explicit value ≥ large threshold (£50k, assumption) | Marek. If the service is AC, Dana's rule conflicts → review |
| R8 | No value stated, or range straddles £5k | Review with a *suggested* discipline estimator. Never assumed to be < £5k |
| R9 | Air conditioning, mid-band value | Dana |
| R10 | Heating and/or ventilation, mid-band value | Marek |

Additional review triggers:
- A rules-engine classification below 60% confidence.
- A reviewer's manual "flag uncertain information".
- A possible customer match (no records created).
- A possible duplicate enquiry (same email, or same phone + postcode, within 14 days).
- An unknown or borderline location.

## Safety controls

1. **Draft-only:** no send implementation exists. `send()` raises, and a production Graph app would not be granted
   `Mail.Send`.
2. **Compliance check:** `drafts.compliance_issues` blocks approval of drafts that mention £ amounts, quotes, prices,
   costs, guarantees or completion dates.
3. **Placeholders:** drafts containing `[[...]]` cannot be approved.
4. **Value guard:** values carry verbatim evidence. LLM values without evidence in the source text are discarded.
5. **Records:** customers are created only on a confident "new" outcome after routing is confirmed. Possible matches
   wait for a human.
6. **Audit trail:** every step is written to `Enquiry.history` with actor and timestamp.

## Production path

- **Mailbox:**
  - Graph subscription or 5-minute delta polling on the shared mailbox (application permission limited by an
    ApplicationAccessPolicy).
  - `createReply` to place drafts in the mailbox's Drafts folder.
  - The website form posts to an endpoint; reception uses a small form.
- **Job management:** implement `JobManagementAdapter` against the vendor API.
- **Geocoding:** replace `OfflineGeocoder` with postcodes.io or OS Places and keep the manual-review path for
  failures.
- **Hosting:** container + scheduler; SQLite → Postgres when multi-user.
