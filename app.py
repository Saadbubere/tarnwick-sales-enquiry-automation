"""Tarnwick Sales Enquiry Automation - Streamlit UI.

Run:  streamlit run app.py
"""
from __future__ import annotations

import json
from datetime import timedelta

import pandas as pd
import streamlit as st

from tarnwick.config import configure_logging, default_routing_config, get_settings
from tarnwick.db import Database
from tarnwick.demo import load_demo
from tarnwick.drafts import approval_blockers
from tarnwick.integrations.mailbox import MockSharedMailbox
from tarnwick.models import (
    FILTERED_CATEGORIES,
    Category,
    Channel,
    DraftStatus,
    EnquiryStatus,
    InboundMessage,
    MatchStatus,
    Outcome,
    ServiceType,
    Urgency,
    utcnow,
)
from tarnwick.pipeline import Pipeline
from tarnwick.routing import __doc__ as ROUTING_DOC
from tarnwick.sample_data import JMS_CUSTOMERS, new_arrivals, phone_message, web_form_message

configure_logging()
st.set_page_config(page_title="Tarnwick Enquiry Automation", page_icon="❄️", layout="wide")

settings = get_settings()
cfg = default_routing_config()


@st.cache_resource
def get_pipeline(db_path: str) -> Pipeline:
    db = Database(db_path)
    p = Pipeline(db, cfg, settings)
    p.jms.seed(JMS_CUSTOMERS)
    return p


pipe = get_pipeline(str(settings.db_path))
db = pipe.db
USER = st.sidebar.text_input("Signed in as", value="Callum Hughes")

st.sidebar.title("Tarnwick Climate Services")
st.sidebar.caption("Sales enquiry automation - prototype")
PAGES = ["Dashboard", "Inbox", "New enquiry", "Enquiry management", "Human review", "Email drafts", "Reports",
         "Customers & leads (mock JMS)", "Settings & rules"]
page = st.sidebar.radio("Navigate", PAGES, key="page")
st.sidebar.divider()
st.sidebar.info("**DRAFT-ONLY MODE** - no email is ever sent by this system. Approved drafts are sent manually from Outlook.")
st.sidebar.caption(f"AI engine: {'Claude (' + settings.llm_model + ')' if settings.llm_enabled else 'Deterministic rules engine (no API key)'}")
st.sidebar.caption("Integrations: Microsoft 365 & job management are **mock adapters** (no live access).")
if st.sidebar.button("Load demo data (60 emails + forms + calls)", use_container_width=True):
    counts = load_demo(pipe, reset=True)
    st.sidebar.success(f"Processed {sum(counts.values())} messages")
    st.rerun()

LABELS = {c.value: c.value.replace("_", " ").title() for c in Category}


def fmt_dt(d) -> str:
    return d.strftime("%d %b %H:%M") if d else "-"


def enquiry_rows(enqs) -> pd.DataFrame:
    rows = []
    for e in enqs:
        ex, r = e.extracted, e.routing
        rows.append({
            "ID": e.id, "Received": fmt_dt(e.message.received_at), "Channel": e.message.channel.value,
            "From": (ex.customer_name if ex else None) or e.message.sender_name or e.message.sender_email,
            "Subject": e.message.subject, "Category": LABELS[e.classification.category.value],
            "Conf.": f"{e.classification.confidence:.0%}",
            "Service": ex.service_type.value if ex else "", "Urgency": ex.urgency.value if ex else "",
            "Status": e.status.value, "Assigned": (r.assignee_name if r and r.confirmed else
                                                   (f"({cfg.estimator_name(r.suggested_assignee_key)}?)" if r and r.suggested_assignee_key else "")),
            "Review": "⚠️" if e.needs_review else "", "Lead": e.lead_ref or "",
        })
    return pd.DataFrame(rows)


# =========================================================================== DASHBOARD
def page_dashboard() -> None:
    st.title("Sales enquiry dashboard")
    enqs = db.list_enquiries()
    if not enqs:
        st.warning("No data yet. Use **Load demo data** in the sidebar, or add messages on the Inbox page.")
        return
    drafts = db.list_drafts()
    genuine = [e for e in enqs if e.classification.category == Category.SALES_ENQUIRY]
    filtered = [e for e in enqs if e.classification.category in FILTERED_CATEGORIES]
    high = [e for e in enqs if e.extracted and e.extracted.urgency in (Urgency.EMERGENCY, Urgency.HIGH)
            and e.classification.category not in FILTERED_CATEGORIES]
    review = [e for e in enqs if e.needs_review and e.status != EnquiryStatus.FILTERED]
    pending = [d for d in drafts if d.status == DraftStatus.PENDING_APPROVAL]

    c = st.columns(6)
    c[0].metric("Total messages", len(enqs))
    c[1].metric("Genuine sales enquiries", len(genuine))
    c[2].metric("Irrelevant filtered", len(filtered))
    c[3].metric("High priority", len(high))
    c[4].metric("Awaiting human review", len(review))
    c[5].metric("Drafts awaiting approval", len(pending))

    # SLA
    st.subheader(f"Response-time SLA (target: acknowledged within {cfg.sla_minutes} min)")
    sla = timedelta(minutes=cfg.sla_minutes)
    by_enq = {e.id: e for e in enqs}
    live = [d for d in drafts if d.status != DraftStatus.SUPERSEDED]
    first_draft: dict[str, object] = {}
    for d in sorted(live, key=lambda d: d.created_at):
        first_draft.setdefault(d.enquiry_id, d)
    ready = [d.created_at - by_enq[d.enquiry_id].message.received_at for d in first_draft.values() if d.enquiry_id in by_enq]
    approved = [d for d in live if d.approved_at]
    acked = [d.approved_at - by_enq[d.enquiry_id].message.received_at for d in approved if d.enquiry_id in by_enq]
    now = utcnow()
    overdue = [d for d in pending if d.enquiry_id in by_enq and now - by_enq[d.enquiry_id].message.received_at > sla]
    s = st.columns(4)
    s[0].metric("Draft ready within SLA", f"{(sum(r <= sla for r in ready) / len(ready)):.0%}" if ready else "-",
                help="Time from message receipt to acknowledgement draft being ready for approval.")
    s[1].metric("Median time to draft", f"{pd.Series(ready).median().total_seconds() / 60:.0f} min" if ready else "-")
    s[2].metric("Acknowledged (approved) within SLA", f"{(sum(a <= sla for a in acked) / len(acked)):.0%}" if acked else "-",
                help="Time from receipt to a human approving the draft for sending.")
    s[3].metric("Pending drafts past SLA", len(overdue), delta=None if not overdue else "needs attention", delta_color="inverse")
    st.caption("Demo data simulates a 5-minute mailbox polling interval for draft creation. Approval times are real clock times.")

    left, right = st.columns(2)
    with left:
        st.subheader("Messages by category")
        st.bar_chart(pd.Series([LABELS[e.classification.category.value] for e in enqs]).value_counts(), horizontal=True)
        st.subheader("Enquiries by channel (excl. filtered)")
        st.bar_chart(pd.Series([e.message.channel.value for e in enqs if e not in filtered]).value_counts())
    with right:
        st.subheader("Enquiries by estimator")
        names = []
        for e in enqs:
            if e in filtered or not e.routing:
                continue
            r = e.routing
            names.append(r.assignee_name if r.confirmed and r.assignee_name else "Awaiting review / unassigned")
        st.bar_chart(pd.Series(names).value_counts(), horizontal=True)
        st.subheader("Status and outcome")
        df = pd.DataFrame([{"Status": e.status.value, "Outcome": e.outcome.value} for e in enqs if e not in filtered])
        st.dataframe(df.value_counts().reset_index(name="Count"), hide_index=True, use_container_width=True)

    st.subheader("High-priority enquiries")
    st.dataframe(enquiry_rows(high), hide_index=True, use_container_width=True)


# =========================================================================== INBOX
def show_result(enq) -> None:
    st.success(f"Processed as **{LABELS[enq.classification.category.value]}** → status **{enq.status.value}**")
    if enq.routing:
        st.write(f"Rule: `{enq.routing.rule_applied}` · assigned: **{enq.routing.assignee_name if enq.routing.confirmed else 'not confirmed'}**")
        for r in enq.routing.review_reasons:
            st.warning(r)
    if enq.extracted:
        show_extracted(enq.extracted)
    st.session_state["selected_enquiry"] = enq.id


def show_extracted(ex) -> None:
    rows = {
        "Customer": ex.customer_name, "Company": ex.company_name, "Email": ex.email, "Telephone": ex.telephone,
        "Site address": ex.site_address, "Premises": ex.premises_type, "Existing equipment": ex.existing_equipment,
        "Required service": ex.required_service, "Service type": ex.service_type.value,
        "Value (stated)": (f"{ex.estimated_value_min or '-'} – {ex.estimated_value_max or '-'}" if ex.has_value else "Not stated"),
        "Value evidence": ex.value_evidence, "Timescale": ex.timescale,
        "Photos / attachments": ex.attachment_notes or ("yes" if ex.attachments_available else "none"),
        "Site visit availability": ex.site_visit_availability, "Existing customer (stated)": ex.existing_customer_claimed,
        "Urgency": ex.urgency.value,
    }
    st.dataframe(pd.DataFrame([{"Field": k, "Value": "—" if v in (None, "") else str(v)} for k, v in rows.items()]),
                 hide_index=True, use_container_width=True)
    if ex.missing_information:
        st.markdown("**Missing information:** " + "; ".join(ex.missing_information))


def page_inbox() -> None:
    st.title("Inbox")
    st.caption("Shared sales mailbox (**mock adapter** - no live Microsoft 365 connection). Every message passes through the "
               "same pipeline: classify → extract → location → customer check → route → draft.")

    # --- unprocessed messages waiting in the mock mailbox
    st.subheader("New messages in mailbox")
    if "mailbox" not in st.session_state:
        st.session_state["mailbox"] = MockSharedMailbox(new_arrivals())
        st.session_state["unprocessed"] = []
    c1, c2 = st.columns([1, 3])
    if c1.button("Check mailbox (mock)"):
        st.session_state["unprocessed"] += st.session_state["mailbox"].fetch_new_messages()
    queue = [m for m in st.session_state["unprocessed"] if not db.message_exists(m.id)]
    if not queue:
        c2.caption("No unprocessed messages. Click *Check mailbox* to fetch new mail, or use **New enquiry** to simulate one.")
    for m in queue:
        with st.expander(f"✉️ {m.sender_name} <{m.sender_email}> · {m.subject}", expanded=True):
            st.text(m.body)
            if st.button("Process this message", key=f"proc-{m.id}", type="primary"):
                show_result(pipe.process(m))

    # --- processed messages
    st.subheader("Processed messages")
    enqs = db.list_enquiries()
    a, b = st.columns([3, 1])
    show = a.multiselect("Categories", [LABELS[c.value] for c in Category], default=[LABELS[c.value] for c in Category])
    only_filtered = b.toggle("Filtered only")
    df = enquiry_rows(enqs)
    if not df.empty:
        df = df[df["Category"].isin(show)]
        if only_filtered:
            df = df[df["Status"] == "filtered"]
        df.insert(0, "Filtered", df["Status"].eq("filtered").map({True: "🚫", False: ""}))
    st.dataframe(df, hide_index=True, use_container_width=True, height=380)

    st.subheader("View a message")
    if enqs:
        ids = [e.id for e in enqs]
        pick = st.selectbox("Message", ids, format_func=lambda i: next(
            f"{e.id} · {LABELS[e.classification.category.value]} · {e.message.subject[:70]}" for e in enqs if e.id == i))
        e = next(x for x in enqs if x.id == pick)
        col_l, col_r = st.columns(2)
        with col_l:
            st.caption(f"{e.message.channel.value} · {fmt_dt(e.message.received_at)} · {e.message.sender_name or ''} <{e.message.sender_email or ''}>")
            st.text(e.message.full_text)
        with col_r:
            st.markdown(f"**Classification:** {LABELS[e.classification.category.value]} "
                        f"({e.classification.confidence:.0%}, {e.classification.method})")
            st.caption("Signals: " + " · ".join(e.classification.reasons))
            if e.routing:
                st.markdown(f"**Routing:** `{e.routing.rule_applied}` → status **{e.status.value}**")
            if e.extracted:
                show_extracted(e.extracted)
            else:
                st.info("Filtered - no extraction, no draft, kept for audit.")


def page_new_enquiry() -> None:
    st.title("New enquiry")
    st.caption("Simulate an enquiry arriving through any of the three channels. All use the same pipeline.")
    tab_email, tab_web, tab_phone = st.tabs(["Email", "Website form", "Reception phone message"])

    with tab_email:
        with st.form("email"):
            c1, c2 = st.columns(2)
            name = c1.text_input("From name", "Rachel Moss")
            email = c2.text_input("From email", "rachel.moss@moss-architects.example")
            subject = st.text_input("Subject", "Air conditioning for studio")
            body = st.text_area("Body", height=200, value=(
                "Hi,\n\nWe need air conditioning installed in our architecture studio at 9 Mill Street, Leeds LS9 8AB.\n"
                "Budget around £8,000. Ideally by the end of June.\n\nThanks,\nRachel Moss\nMoss Architects Ltd\n0113 496 0999"))
            att = st.text_input("Attachment filenames (comma-separated)", "")
            if st.form_submit_button("Receive & process email", type="primary"):
                msg = InboundMessage(channel=Channel.EMAIL, sender_name=name, sender_email=email, subject=subject, body=body,
                                     attachments=[a.strip() for a in att.split(",") if a.strip()])
                show_result(pipe.process(msg))

    with tab_web:
        with st.form("web"):
            c1, c2, c3 = st.columns(3)
            f = {
                "Name": c1.text_input("Name", "Tom Ellis"), "Company": c2.text_input("Company", "Ellis Dental Ltd"),
                "Email": c3.text_input("Email", "tom@ellisdental.example"), "Phone": c1.text_input("Phone", "0113 496 0555"),
                "Site address": c2.text_input("Site address", "4 Station Road, Horsforth, Leeds LS18 5NT"),
                "Service": c3.selectbox("Service", ["Air conditioning", "Heating", "Ventilation", "Other / not sure"]),
                "Budget": c1.selectbox("Budget", ["Not sure", "Under £5k", "£5k–£25k", "£25k–£100k", "Over £100k"]),
                "Timescale": c2.text_input("Timescale", "Within 2 months"),
            }
            f["Message"] = st.text_area("Message", "Two treatment rooms get too hot; looking for air conditioning.")
            if st.form_submit_button("Submit website form", type="primary"):
                show_result(pipe.process(web_form_message({k: v for k, v in f.items() if v})))

    with tab_phone:
        with st.form("phone"):
            c1, c2 = st.columns(2)
            caller = c1.text_input("Caller", "Nadia Hussain")
            number = c2.text_input("Number", "07700 900555")
            note = st.text_area("Message (as typed by reception)", height=160, value=(
                "Caller: Nadia Hussain, Hussain Foods Ltd\nNumber: 07700 900555  Email: nadia@hussainfoods.example\n"
                "Message: Wants ventilation for new food production unit in Batley WF17 5AA. Budget £40,000. "
                "Available for a visit Thursdays.\nTaken by: Reception"))
            if st.form_submit_button("Log phone message", type="primary"):
                show_result(pipe.process(phone_message(caller, number, note)))


# =========================================================================== ENQUIRIES / REVIEW
def page_review() -> None:
    st.title("Human review")
    enqs = [e for e in db.list_enquiries()]
    c1, c2 = st.columns([1, 3])
    only_review = c1.toggle("Needs review only", value=True)
    include_filtered = c1.toggle("Include filtered messages", value=False)
    pool = [e for e in enqs if (include_filtered or e.status != EnquiryStatus.FILTERED)
            and (not only_review or e.needs_review)]
    if not pool:
        st.info("Nothing to review.")
        return
    ids = [e.id for e in pool]
    sel = st.session_state.get("selected_enquiry")
    idx = ids.index(sel) if sel in ids else 0
    choice = c2.selectbox("Enquiry", ids, index=idx, format_func=lambda i: next(
        f"{'⚠️ ' if e.needs_review else ''}{e.id} · {e.message.channel.value} · {e.message.subject[:60]}" for e in pool if e.id == i))
    st.session_state["selected_enquiry"] = choice
    enq = db.get_enquiry(choice)
    assert enq
    r, ex = enq.routing, enq.extracted

    st.markdown(f"### {enq.message.subject}")
    m = st.columns(5)
    facts = [
        ("Category", f"{LABELS[enq.classification.category.value]} ({enq.classification.confidence:.0%}, {enq.classification.method})"),
        ("Status", enq.status.value.replace("_", " ")),
        ("Assigned", (r.assignee_name if r and r.confirmed else "Not confirmed") if r else "-"),
        ("Urgency", ex.urgency.value if ex else "-"),
        ("JMS lead", enq.lead_ref or "-"),
    ]
    for col, (label, value) in zip(m, facts, strict=True):
        col.caption(label)
        col.markdown(f"**{value}**")
    if r and r.review_reasons:
        for reason in r.review_reasons:
            st.warning(reason)

    left, right = st.columns([1, 1])
    with left:
        with st.expander("Original message", expanded=True):
            msg = enq.message
            st.caption(f"{msg.channel.value} · received {fmt_dt(msg.received_at)} · from {msg.sender_name or ''} <{msg.sender_email or ''}> {msg.sender_phone or ''}")  # noqa: E501
            if msg.attachments:
                st.caption("📎 " + ", ".join(msg.attachments))
            st.text(msg.full_text)
        with st.expander("Classification"):
            new_cat = st.selectbox("Correct category", [c.value for c in Category],
                                   index=[c.value for c in Category].index(enq.classification.category.value), format_func=LABELS.get)
            st.caption(" · ".join(enq.classification.reasons))
            if st.button("Re-classify") and new_cat != enq.classification.category.value:
                pipe.reclassify(enq.id, Category(new_cat), USER)
                st.rerun()

        if ex:
            with st.expander("Extracted data (edit to correct)", expanded=True):
                with st.form(f"ex-{enq.id}"):
                    a, b = st.columns(2)
                    vals = {
                        "customer_name": a.text_input("Customer name", ex.customer_name or ""),
                        "company_name": b.text_input("Company", ex.company_name or ""),
                        "email": a.text_input("Email", ex.email or ""),
                        "telephone": b.text_input("Telephone", ex.telephone or ""),
                        "site_address": a.text_input("Site address", ex.site_address or ""),
                        "site_postcode": b.text_input("Site postcode", ex.site_postcode or ""),
                        "premises_type": a.text_input("Premises type", ex.premises_type or ""),
                        "existing_equipment": b.text_input("Existing equipment", ex.existing_equipment or ""),
                        "required_service": a.text_input("Required service", ex.required_service or ""),
                        "timescale": b.text_input("Timescale", ex.timescale or ""),
                        "site_visit_availability": a.text_input("Site visit availability", ex.site_visit_availability or ""),
                    }
                    svc = b.selectbox("Service type", [s.value for s in ServiceType], index=[s.value for s in ServiceType].index(ex.service_type.value))
                    urg = a.selectbox("Urgency", [u.value for u in Urgency], index=[u.value for u in Urgency].index(ex.urgency.value))
                    vmin = b.text_input("Value min £ (only if stated by customer)", "" if ex.estimated_value_min is None else f"{ex.estimated_value_min:.0f}")
                    vmax = a.text_input("Value max £ (only if stated by customer)", "" if ex.estimated_value_max is None else f"{ex.estimated_value_max:.0f}")
                    evidence = b.text_input("Value evidence (source text)", ex.value_evidence or "")
                    st.caption(f"Description: {ex.project_description}")
                    st.caption(f"Attachments/photos: {'yes' if ex.attachments_available else 'no'} {ex.attachment_notes or ''} · "
                               f"Existing customer claimed: {ex.existing_customer_claimed} · method: {ex.extraction_method}")
                    if st.form_submit_button("Save corrections & re-run routing", type="primary"):
                        def num(x: str):
                            x = x.replace(",", "").replace("£", "").strip()
                            return float(x) if x else None
                        changes = {k: (v or None) for k, v in vals.items()}
                        changes.update(service_type=ServiceType(svc), urgency=Urgency(urg),
                                       estimated_value_min=num(vmin), estimated_value_max=num(vmax),
                                       value_evidence=evidence or (f"Entered by {USER}" if (vmin or vmax) else None))
                        try:
                            pipe.update_extracted(enq.id, changes, USER)
                            st.rerun()
                        except Exception as exc:  # validation errors etc.
                            st.error(f"Could not save: {exc}")
                if ex.missing_information:
                    st.markdown("**Missing information (requested in draft):**")
                    st.markdown("\n".join(f"- {m}" for m in ex.missing_information))
                if ex.uncertain_fields:
                    st.caption(f"Uncertain: {', '.join(ex.uncertain_fields)}")

    with right:
        if enq.location:
            with st.expander("Location check", expanded=True):
                loc = enq.location
                st.write(f"**{loc.status.value}** - {loc.note}")
                st.caption(f"Matched on: {loc.matched_on or '-'} · method: {loc.method}")
                a, b = st.columns(2)
                if a.button("Confirm within area", key="loc_in"):
                    pipe.set_location(enq.id, True, USER); st.rerun()
                if b.button("Confirm outside area", key="loc_out"):
                    pipe.set_location(enq.id, False, USER); st.rerun()
        if enq.customer_match:
            with st.expander("Customer / duplicate check (mock JMS)", expanded=True):
                cm = enq.customer_match
                st.write(f"**{cm.status.value}** (score {cm.score:.2f}) - {cm.note}")
                if cm.matched_on:
                    st.caption("Matched on: " + ", ".join(cm.matched_on))
                if enq.duplicate_of:
                    st.warning(f"Possible duplicate enquiry of {enq.duplicate_of}")
                if cm.candidates:
                    st.dataframe(pd.DataFrame(cm.candidates), hide_index=True, use_container_width=True)
                if cm.status == MatchStatus.POSSIBLE or cm.candidates:
                    opts = {c["customer_id"]: f"Link to {c['company']} ({c['customer_id']})" for c in cm.candidates}
                    opts["__new__"] = "Confirm as NEW customer"
                    pick = st.radio("Resolve match", list(opts), format_func=opts.get, key="match_pick")
                    if st.button("Confirm customer"):
                        pipe.confirm_customer(enq.id, None if pick == "__new__" else pick, USER); st.rerun()
        if r:
            with st.expander("Routing decision", expanded=True):
                st.write(f"**Rule:** `{r.rule_applied}`")
                st.write(f"**Assignee:** {r.assignee_name or '-'} {'(confirmed)' if r.confirmed else '(not confirmed)'} · "
                         f"suggested: {cfg.estimator_name(r.suggested_assignee_key) or '-'}")
                st.caption(" → ".join(r.trace))
                if enq.status != EnquiryStatus.FILTERED:
                    keys = list(cfg.estimators) + [cfg.sales_director["key"], "service_desk"]
                    default = r.assignee_key or r.suggested_assignee_key or keys[0]
                    who = st.selectbox("Assign to", keys, index=keys.index(default) if default in keys else 0, format_func=cfg.estimator_name)
                    if st.button("Approve routing", type="primary"):
                        pipe.approve_routing(enq.id, who, USER); st.rerun()
        with st.expander("Flag uncertain information"):
            note = st.text_input("What is uncertain?", key="flag_note", placeholder="e.g. site postcode looks wrong")
            if st.button("Flag for review"):
                pipe.flag_for_review(enq.id, note, USER); st.rerun()
        with st.expander("Status & outcome"):
            s_vals, o_vals = [s.value for s in EnquiryStatus], [o.value for o in Outcome]
            ns = st.selectbox("Status", s_vals, index=s_vals.index(enq.status.value))
            no = st.selectbox("Outcome", o_vals, index=o_vals.index(enq.outcome.value))
            if st.button("Update status"):
                pipe.update_status(enq.id, EnquiryStatus(ns), Outcome(no), USER); st.rerun()
        with st.expander("Drafts for this enquiry", expanded=True):
            for d in db.drafts_for(enq.id):
                st.write(f"`{d.id}` · {d.draft_type.value} · **{d.status.value}** · {fmt_dt(d.created_at)}")
                if d.status == DraftStatus.PENDING_APPROVAL:
                    st.text(d.body)
            st.caption("Approve drafts on the Email drafts page.")
        with st.expander("Processing history"):
            st.dataframe(pd.DataFrame([{"When": fmt_dt(h.ts), "Actor": h.actor, "Action": h.action, "Detail": h.detail}
                                       for h in enq.history]), hide_index=True, use_container_width=True)


# =========================================================================== MANAGEMENT
def page_management() -> None:
    st.title("Enquiry management")
    enqs = [e for e in db.list_enquiries() if e.classification.category not in FILTERED_CATEGORIES]
    c1, c2, c3 = st.columns(3)
    est = c1.multiselect("Assigned to", sorted({(e.routing.assignee_name if e.routing and e.routing.confirmed else "Unassigned") for e in enqs}))
    sts = c2.multiselect("Status", sorted({e.status.value for e in enqs}))
    chn = c3.multiselect("Source", sorted({e.message.channel.value for e in enqs}))
    rows = []
    for e in enqs:
        ex, r = e.extracted, e.routing
        who = r.assignee_name if r and r.confirmed else "Unassigned"
        if (est and who not in est) or (sts and e.status.value not in sts) or (chn and e.message.channel.value not in chn):
            continue
        rows.append({
            "ID": e.id, "Received": fmt_dt(e.message.received_at), "Source": e.message.channel.value,
            "Customer": ex.customer_name if ex else "", "Company": ex.company_name if ex else "",
            "Email": ex.email if ex else "", "Phone": ex.telephone if ex else "",
            "Site": ex.site_address if ex else "", "Premises": ex.premises_type if ex else "",
            "Service": ex.service_type.value if ex else "", "Urgency": ex.urgency.value if ex else "",
            "Value stated": "yes" if ex and ex.has_value else "no",
            "Assigned": who + ("" if not r or r.confirmed or not r.suggested_assignee_key else f" (suggest {cfg.estimator_name(r.suggested_assignee_key)})"),
            "Missing info": len(ex.missing_information) if ex else 0,
            "Location": e.location.status.value if e.location else "",
            "Customer match": e.customer_match.status.value if e.customer_match else "",
            "Duplicate": f"⚠️ {e.duplicate_of}" if e.duplicate_of else "",
            "Status": e.status.value, "Outcome": e.outcome.value, "Lead": e.lead_ref or "",
            "Review": "⚠️" if e.needs_review else "",
        })
    st.caption(f"{len(rows)} genuine enquiries / service requests")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, height=560)
    st.caption("Open an enquiry on the **Human review** page (turn off *Needs review only* to see all).")


# =========================================================================== REPORTS
def page_reports() -> None:
    st.title("Reports")
    enqs = db.list_enquiries()
    if not enqs:
        st.info("No data yet.")
        return
    genuine = [e for e in enqs if e.classification.category not in FILTERED_CATEGORIES]
    col_l, col_r = st.columns(2)
    with col_l:
        st.subheader("Classification breakdown")
        st.dataframe(pd.Series([LABELS[e.classification.category.value] for e in enqs]).value_counts()
                     .rename_axis("Category").reset_index(name="Messages"), hide_index=True, use_container_width=True)
        st.subheader("Enquiries by channel")
        ch = pd.crosstab(pd.Series([e.message.channel.value for e in enqs], name="Channel"),
                         pd.Series(["filtered" if e.status == EnquiryStatus.FILTERED else "genuine / service" for e in enqs], name="Type"))
        st.bar_chart(ch)
    with col_r:
        st.subheader("Enquiries by estimator")
        st.dataframe(pd.Series([(e.routing.assignee_name if e.routing and e.routing.confirmed else "Awaiting review / unassigned")
                                for e in genuine]).value_counts().rename_axis("Estimator").reset_index(name="Enquiries"),
                     hide_index=True, use_container_width=True)
        st.subheader("Enquiry status")
        st.dataframe(pd.Series([e.status.value for e in genuine]).value_counts().rename_axis("Status")
                     .reset_index(name="Enquiries"), hide_index=True, use_container_width=True)
    st.subheader("Processing and response times")
    drafts = [d for d in db.list_drafts() if d.status != DraftStatus.SUPERSEDED]
    by = {e.id: e for e in enqs}
    rows = []
    for d in drafts:
        e = by.get(d.enquiry_id)
        if not e:
            continue
        rows.append({"Enquiry": e.id, "Source": e.message.channel.value, "Draft type": d.draft_type.value,
                     "Minutes to draft": round((d.created_at - e.message.received_at).total_seconds() / 60, 1),
                     "Minutes to approval": round((d.approved_at - e.message.received_at).total_seconds() / 60, 1) if d.approved_at else None,
                     "Draft status": d.status.value})
    df = pd.DataFrame(rows)
    if not df.empty:
        m = st.columns(4)
        m[0].metric("Drafts created", len(df))
        m[1].metric("Avg minutes to draft", f"{df['Minutes to draft'].mean():.1f}")
        m[2].metric("Within 60 min (draft)", f"{(df['Minutes to draft'] <= cfg.sla_minutes).mean():.0%}")
        m[3].metric("Approved", int(df["Minutes to approval"].notna().sum()))
        st.dataframe(df, hide_index=True, use_container_width=True)


# =========================================================================== DRAFTS
def page_drafts() -> None:
    st.title("Email drafts")
    st.error("Draft-only mode (first month): this system **never sends email**. Approving marks a draft as ready for a person to send manually from the shared mailbox.")  # noqa: E501
    status = st.radio("Show", [s.value for s in DraftStatus], horizontal=True, index=0)
    drafts = db.list_drafts(DraftStatus(status))
    if not drafts:
        st.info("No drafts in this state.")
        return
    for d in drafts:
        enq = db.get_enquiry(d.enquiry_id)
        blockers = approval_blockers(d)
        title = f"{'🚫 ' if blockers else ''}{d.draft_type.value} → {d.to_name or ''} <{d.to_address or 'no email'}> · {enq.message.subject if enq else ''}"
        with st.expander(title, expanded=False):
            st.caption(f"Draft {d.id} · enquiry {d.enquiry_id} · created {fmt_dt(d.created_at)}"
                       + (f" · approved by {d.approved_by} {fmt_dt(d.approved_at)}" if d.approved_at else ""))
            for w in d.warnings:
                st.warning(w)
            for b in blockers:
                st.error(f"Approval blocked: {b}")
            if d.status == DraftStatus.PENDING_APPROVAL:
                with st.form(f"d-{d.id}"):
                    to = st.text_input("To", d.to_address or "")
                    subj = st.text_input("Subject", d.subject)
                    body = st.text_area("Body", d.body, height=320)
                    a, b, c, k = st.columns(4)
                    save = a.form_submit_button("Save edits")
                    approve = b.form_submit_button("Approve for manual send", type="primary")
                    keep = k.form_submit_button("Keep pending")
                    reject = c.form_submit_button("Reject")
                if keep:
                    st.info("Draft left pending approval.")
                if save or approve:
                    pipe.edit_draft(d.id, subj, body, to, USER)
                if approve:
                    try:
                        pipe.approve_draft(d.id, USER)
                        st.success("Approved - copy into Outlook and send manually.")
                    except ValueError as exc:
                        st.error(str(exc))
                if reject:
                    pipe.reject_draft(d.id, USER)
                if save or approve or reject:
                    st.rerun()
            else:
                st.text(f"To: {d.to_address}\nSubject: {d.subject}\n\n{d.body}")


# =========================================================================== JMS
def page_jms() -> None:
    st.title("Customers & leads - mock job management system")
    st.caption("Integration-ready adapter with a local mock. No live job management access.")
    t1, t2, t3 = st.tabs(["Leads", "Customers", "Sites"])
    t1.dataframe(pd.DataFrame(pipe.jms.table("jms_leads")), hide_index=True, use_container_width=True)
    t2.dataframe(pd.DataFrame(pipe.jms.table("jms_customers")), hide_index=True, use_container_width=True)
    t3.dataframe(pd.DataFrame(pipe.jms.table("jms_sites")), hide_index=True, use_container_width=True)
    st.subheader("Enquiries flagged for duplicate / uncertain customer match")
    flagged = [e for e in db.list_enquiries() if e.customer_match and
               (e.customer_match.status == MatchStatus.POSSIBLE or e.duplicate_of)]
    st.dataframe(pd.DataFrame([{"Enquiry": e.id, "Subject": e.message.subject, "Match": e.customer_match.status.value,
                                "Score": e.customer_match.score, "On": ", ".join(e.customer_match.matched_on),
                                "Duplicate of": e.duplicate_of or ""} for e in flagged]), hide_index=True, use_container_width=True)


# =========================================================================== SETTINGS
def page_settings() -> None:
    st.title("Settings & routing rules")
    st.markdown("Routing configuration file: `" + str(settings.routing_config_path) + "`")
    if not cfg.office_phone_confirmed:
        st.warning(f"Office phone number not confirmed - placeholder in use: `{cfg.office_phone}`. Emergency drafts cannot be approved until it is set.")
    st.subheader("Precedence (first matching rule wins)")
    st.code(ROUTING_DOC.strip(), language="text")
    st.subheader("Current configuration")
    st.json(json.loads(cfg.model_dump_json()))
    st.subheader("AI engine")
    st.write("Claude enabled" if settings.llm_enabled else
             "Deterministic rules engine active. Set `ANTHROPIC_API_KEY` in `.env` to enable optional Claude-assisted extraction; routing remains rule-based either way.")  # noqa: E501


{"Dashboard": page_dashboard, "Inbox": page_inbox, "New enquiry": page_new_enquiry,
 "Enquiry management": page_management, "Human review": page_review, "Email drafts": page_drafts,
 "Reports": page_reports, "Customers & leads (mock JMS)": page_jms, "Settings & rules": page_settings}[page]()
