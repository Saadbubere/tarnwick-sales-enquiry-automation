"""Job management system integration.

`JobManagementAdapter` is the integration contract (lookup customers/sites,
create customers/sites/leads). `MockJobManagementSystem` is a realistic local
implementation backed by SQLite tables prefixed `jms_` - it is NOT connected to
Tarnwick's real system. A production adapter would implement the same Protocol
against the vendor's API.
"""
from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher
from typing import Protocol

from ..db import Database
from ..models import CustomerMatch, ExtractedEnquiry, MatchStatus, new_id, utcnow

log = logging.getLogger(__name__)

FREE_MAIL = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.co.uk", "btinternet.com",
             "icloud.com", "live.co.uk", "hotmail.co.uk", "aol.com", "sky.com", "virginmedia.com"}

STRONG = 0.85   # >= -> confident match (link existing)
WEAK = 0.5      # >= -> possible match (human review; do not create)


def norm_company(name: str | None) -> str:
    if not name:
        return ""
    n = name.lower()
    n = re.sub(r"\b(ltd|limited|llp|plc|group|uk|the|co|company|&|and)\b\.?", " ", n)
    return re.sub(r"[^a-z0-9]", "", n)


def norm_postcode(pc: str | None) -> str:
    return re.sub(r"\s", "", pc or "").upper()


def norm_phone(p: str | None) -> str:
    d = re.sub(r"\D", "", p or "")
    return "0" + d[2:] if d.startswith("44") else d


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


class JobManagementAdapter(Protocol):
    def find_customer(self, extracted: ExtractedEnquiry) -> CustomerMatch: ...
    def create_customer(self, extracted: ExtractedEnquiry) -> str: ...
    def create_site(self, customer_id: str, address: str | None, postcode: str | None) -> str: ...
    def create_lead(self, enquiry_id: str, customer_id: str, site_id: str | None, assignee: str | None,
                    service_type: str, summary: str) -> str: ...


class MockJobManagementSystem:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------- lookup
    def _customers(self) -> list[dict]:
        with self.db.conn() as c:
            custs = [dict(r) for r in c.execute("SELECT * FROM jms_customers").fetchall()]
            sites = [dict(r) for r in c.execute("SELECT * FROM jms_sites").fetchall()]
        for cu in custs:
            cu["sites"] = [s for s in sites if s["customer_id"] == cu["id"]]
        return custs

    def find_customer(self, ex: ExtractedEnquiry) -> CustomerMatch:
        email = (ex.email or "").lower()
        domain = email.split("@")[-1] if "@" in email else ""
        comp = norm_company(ex.company_name)
        pc = norm_postcode(ex.site_postcode)
        phone = norm_phone(ex.telephone)
        best: tuple[float, dict, list[str], str | None] | None = None
        candidates = []
        for cu in self._customers():
            score, why = 0.0, []
            if email and email == (cu["email"] or "").lower():
                score += 0.9; why.append("exact email")
            elif domain and domain not in FREE_MAIL and domain == (cu["email"] or "").split("@")[-1].lower():
                score += 0.45; why.append(f"email domain @{domain}")
            cs = similar(comp, norm_company(cu["company"]))
            if cs >= 0.92:
                score += 0.6; why.append("company name")
            elif cs >= 0.75:
                score += 0.25; why.append(f"similar company name ({cs:.0%})")
            if phone and len(phone) >= 10 and phone == norm_phone(cu["phone"]):
                score += 0.35; why.append("telephone")
            site_hit = None
            for s in cu["sites"]:
                if pc and pc == norm_postcode(s["postcode"]):
                    site_hit = s["id"]
                    score += 0.25; why.append("site postcode")
                    break
            score = min(score, 1.0)
            if score >= WEAK:
                candidates.append({"customer_id": cu["id"], "company": cu["company"], "name": cu["name"],
                                   "email": cu["email"], "score": round(score, 2), "matched_on": why})
            if score > 0 and (best is None or score > best[0]):
                best = (score, cu, why, site_hit)

        if best is None or best[0] < WEAK:
            return CustomerMatch(status=MatchStatus.NEW, note="No existing customer record found.")
        score, cu, why, site_id = best
        strong_count = sum(1 for c in candidates if c["score"] >= STRONG)
        # A confident link needs an exact email, or company name + same corporate email domain.
        identity = "exact email" in why or ("company name" in why and any(w.startswith("email domain") for w in why))
        if score >= STRONG and strong_count == 1 and identity:
            note = f"Linked to existing customer {cu['company'] or cu['name']}."
            if site_id is None and pc:
                note += " Site not on record - new site will be added to existing customer."
            return CustomerMatch(status=MatchStatus.MATCHED, customer_id=cu["id"], site_id=site_id, score=round(score, 2),
                                 matched_on=why, candidates=candidates, note=note)
        return CustomerMatch(status=MatchStatus.POSSIBLE, customer_id=cu["id"], site_id=site_id, score=round(score, 2),
                             matched_on=why, candidates=candidates,
                             note="Uncertain match - human review required before any customer record is created.")

    # ------------------------------------------------------------- writes
    def create_customer(self, ex: ExtractedEnquiry) -> str:
        cid = new_id("CUST")
        with self.db.conn() as c:
            c.execute("INSERT INTO jms_customers (id,name,company,email,phone,created_by) VALUES (?,?,?,?,?,?)",
                      (cid, ex.customer_name, ex.company_name, (ex.email or "").lower() or None, ex.telephone, "automation"))
        log.info("JMS(mock): created customer %s", cid)
        return cid

    def create_site(self, customer_id: str, address: str | None, postcode: str | None) -> str:
        with self.db.conn() as c:
            row = c.execute("SELECT id FROM jms_sites WHERE customer_id=? AND REPLACE(UPPER(postcode),' ','')=?",
                            (customer_id, norm_postcode(postcode))).fetchone() if postcode else None
            if row:
                return row["id"]
            sid = new_id("SITE")
            c.execute("INSERT INTO jms_sites (id,customer_id,address,postcode) VALUES (?,?,?,?)",
                      (sid, customer_id, address, postcode))
        return sid

    def create_lead(self, enquiry_id: str, customer_id: str, site_id: str | None, assignee: str | None,
                    service_type: str, summary: str) -> str:
        with self.db.conn() as c:
            existing = c.execute("SELECT ref FROM jms_leads WHERE enquiry_id=?", (enquiry_id,)).fetchone()
            if existing:
                return existing["ref"]
            n = c.execute("SELECT COUNT(*) AS n FROM jms_leads").fetchone()["n"]
            ref = f"LD-{24001 + n}"
            c.execute("INSERT INTO jms_leads VALUES (?,?,?,?,?,?,?,?)",
                      (ref, enquiry_id, customer_id, site_id, assignee, service_type, summary[:200], utcnow().isoformat()))
        log.info("JMS(mock): created lead %s for %s", ref, enquiry_id)
        return ref

    # ------------------------------------------------------------- seed / read
    def seed(self, customers: list[dict]) -> None:
        with self.db.conn() as c:
            for cu in customers:
                c.execute("INSERT OR IGNORE INTO jms_customers (id,name,company,email,phone) VALUES (?,?,?,?,?)",
                          (cu["id"], cu["name"], cu["company"], cu["email"], cu["phone"]))
                for s in cu.get("sites", []):
                    c.execute("INSERT OR IGNORE INTO jms_sites VALUES (?,?,?,?)", (s["id"], cu["id"], s["address"], s["postcode"]))

    def table(self, name: str) -> list[dict]:
        assert name in {"jms_customers", "jms_sites", "jms_leads"}
        with self.db.conn() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM {name}").fetchall()]
