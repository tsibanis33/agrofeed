"""The management page: what the reconciliation changes, every figure computed from this database."""
from __future__ import annotations

from datetime import date, timedelta

from .. import db
from ..config import settings
from . import views


def overview() -> dict:
    k = views.kpis()
    ao = settings.as_of
    since = (ao - timedelta(days=365)).isoformat()
    months = 12.0
    bank_m = (db.scalar("SELECT count(*) FROM bank_txn WHERE booked_on > :s", s=since) or 0) / months
    docs_m = (db.scalar("SELECT count(*) FROM FINDOC WHERE SOSOURCE IN (1351,1251,1151) AND TRNDATE > :s", s=since) or 0) / months
    issues_m = max(1.0, (db.scalar("SELECT count(*) FROM finding WHERE cause IS NULL") or 0) / 6.0)  # findings are concentrated in the last months
    s = settings
    rows = [
        dict(key="bank", per_hand=s.minutes_bank_line, per_auto=s.minutes_glance, volume=bank_m),
        dict(key="mydata", per_hand=s.minutes_mydata_doc, per_auto=s.minutes_glance, volume=docs_m),
        dict(key="vat", per_hand=s.minutes_vat_month, per_auto=30.0, volume=1.0),
        dict(key="chase", per_hand=s.minutes_unmatched, per_auto=s.minutes_unmatched, volume=issues_m),
    ]
    for r in rows:
        r["hours_hand"] = r["per_hand"] * r["volume"] / 60
        r["hours_auto"] = r["per_auto"] * r["volume"] / 60
    hours_hand = sum(r["hours_hand"] for r in rows)
    hours_auto = sum(r["hours_auto"] for r in rows)
    auto_share = (k["bank_matched"] + k["mydata_matched"]) / max(1, k["bank_lines"] + k["docs_all"])
    cats = []
    for a, (el, en) in [("sales", ("Πωλήσεις που το myDATA βλέπει αλλιώς", "Sales myDATA sees differently")),
                        ("purchases", ("Αγορές που λείπουν ή διαφέρουν από το myDATA", "Purchases missing from or differing with myDATA")),
                        ("bank", ("Κινήσεις τράπεζας που τα βιβλία δεν εξηγούν", "Bank lines the books do not explain")),
                        ("compliance", ("Κανονιστικοί κίνδυνοι (μετρητά, ΑΦΜ)", "Compliance risks (cash, tax numbers)")),
                        ("vat", ("Μήνες με διαφορά ΦΠΑ βιβλίων και myDATA", "Months where books and myDATA VAT differ"))]:
        r = db.one("SELECT count(*) AS n, round(sum(abs(coalesce(amount, 0))), 2) AS eur, round(sum(vat_at_risk), 2) AS vat FROM finding WHERE area = :a AND cause IS NULL", a=a)
        cats.append(dict(area=a, el=el, en=en, n=r["n"], eur=r["eur"] or 0, vat=r["vat"] or 0))
    cheque_back = db.one("SELECT round(sum(abs(amount)), 2) AS eur FROM finding WHERE rule = 'B06'")
    dup = db.one("SELECT round(sum(abs(amount)), 2) AS eur FROM finding WHERE rule IN ('B05', 'P05')")
    unbooked_in = db.one("SELECT round(sum(amount), 2) AS eur, count(*) AS n FROM finding WHERE rule = 'B01'")
    return dict(k=k, rows=rows, hours_hand=hours_hand, hours_auto=hours_auto, hours_saved=hours_hand - hours_auto, auto_share=auto_share,
                cats=cats, cheque_back=(cheque_back or {}).get("eur") or 0, dup=(dup or {}).get("eur") or 0,
                unbooked_in=unbooked_in or {}, bank_m=bank_m, docs_m=docs_m, as_of=ao)
