"""The reconciliation: the books (ERP copy) against myDATA, against the bank statements, then the compliance checks
and the monthly VAT comparison. Reads the source tables, rebuilds the derived ones (mydata_match, bank_match,
finding). Uses only what a real deployment would have: it never reads the table `planted`, except to report at the
end how many of the planted mistakes it found."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from rapidfuzz import fuzz
from sqlalchemy import text

from .. import db
from ..config import settings
from ..db import fold
from .rules import RULES

EU = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL",
      "PT", "RO", "SE", "SI", "SK"}
VIES = re.compile(r"^(AT|BE|BG|CY|CZ|DE|DK|EE|ES|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK)[0-9A-Z]{8,12}$")


def eur(v: float, lang: str = "el") -> str:
    s = f"{abs(v):,.2f}"
    if lang == "el":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
        return ("-" if v < 0 else "") + s + " €"
    return ("-" if v < 0 else "") + "€" + s


def vat_words(v: float, lang: str = "el") -> str:
    """A month's VAT the way the return says it: an amount to pay, or a credit; never a negative payable."""
    if v < 0:
        return f"πιστωτικό υπόλοιπο {eur(-v)}" if lang == "el" else f"a credit of {eur(-v, 'en')}"
    return f"προς απόδοση {eur(v)}" if lang == "el" else f"{eur(v, 'en')} payable"


def d_(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def afm_valid(v: str | None) -> bool:
    if not v or len(v) != 9 or not v.isdigit() or v == "000000000":
        return False
    d = list(map(int, v))
    return sum(x * 2 ** (8 - i) for i, x in enumerate(d[:8])) % 11 % 10 == d[8]


def norm_no(v: str | None) -> str:
    return re.sub(r"[^0-9A-ZΑ-Ω]", "", (v or "").upper())


def digits(v: str | None) -> str:
    return re.sub(r"\D", "", v or "").lstrip("0")


class Out:
    def __init__(self):
        self.findings: list[dict] = []
        self.mm: list[dict] = []
        self.bm: list[dict] = []
        self.keys: set[str] = set()

    def f(self, rule: str, el: str, en: str, *, ref_date=None, trdr=None, findoc=None, mydata_id=None, bank_txn_id=None,
          amount=None, vat=0.0):
        r = RULES[rule]
        # the same finding gets the same key at every run, so that what people noted about it stays with it
        what = (f"d{findoc}" if findoc else f"m{mydata_id}" if mydata_id else f"b{bank_txn_id}" if bank_txn_id
                else f"t{trdr}" if trdr else f"{ref_date:%Y%m}" if ref_date else "x")
        key, n = f"{rule}-{what}", 1
        while key in self.keys:
            n += 1
            key = f"{rule}-{what}-{n}"
        self.keys.add(key)
        self.findings.append(dict(key=key, area=r.area, rule=rule, severity=r.severity, ref_date=ref_date, trdr=trdr, findoc=findoc,
                                  mydata_id=mydata_id, bank_txn_id=bank_txn_id, amount=None if amount is None else round(amount, 2),
                                  vat_at_risk=round(vat or 0.0, 2), msg_el=el, msg_en=en, action_el=r.action_el, action_en=r.action_en, cause=None))


def stamp() -> str:
    """Now, on the data's day: the books are as of `settings.as_of`, so a run or a decision is dated then, at the clock's time."""
    return datetime.combine(settings.as_of, datetime.now().time()).isoformat(timespec="seconds")


def run() -> dict:
    with db.write() as c:
        return _run(c)


def _run(c) -> dict:
    started = stamp()
    as_of = settings.as_of
    out = Out()
    trdr = {t["TRDR"]: t for t in db.q("SELECT * FROM TRDR")}
    docs = db.q("SELECT * FROM FINDOC ORDER BY TRNDATE, FINDOC")
    for d in docs:
        d["TRNDATE"] = d_(d["TRNDATE"])
    md = db.q("SELECT * FROM mydata_doc")
    for m in md:
        m["issue_date"] = d_(m["issue_date"])

    _sales_vs_mydata(out, docs, md, trdr, as_of)
    _deliveries(out, docs, md, trdr, as_of)
    _purchases_vs_mydata(out, docs, md, trdr, own_vat())
    _bank(out, docs, trdr, as_of)
    _compliance(out, docs, trdr)
    _vat(out, docs, md, as_of)
    _by_cause(out, md, trdr)

    for t in ("finding", "bank_match", "mydata_match"):
        c.execute(text(f"DELETE FROM {t}"))
    if out.findings:
        cols = list(out.findings[0].keys())
        c.execute(text(f"INSERT INTO finding ({', '.join(cols)}) VALUES ({', '.join(':' + k for k in cols)})"), out.findings)
        # somebody said it was fixed and it is still here: the lists say so, the decision itself is theirs to change
        c.execute(text("UPDATE finding_state SET again = 1 WHERE status = 'fixed' AND key IN (SELECT key FROM finding)"))
    if out.mm:
        c.execute(text("INSERT INTO mydata_match (findoc, mydata_id, how) VALUES (:findoc, :mydata_id, :how)"), out.mm)
    if out.bm:
        c.execute(text("INSERT INTO bank_match (bank_txn_id, findoc, how, diff, score) VALUES (:bank_txn_id, :findoc, :how, :diff, :score)"),
                  out.bm)
    shown = sum(1 for f in out.findings if not f["cause"])
    matched_bank = len({b["bank_txn_id"] for b in out.bm})
    c.execute(text("INSERT INTO run_log (started, finished, findings, matched_bank, matched_mydata) VALUES (:s, :f, :n, :b, :m)"),
              dict(s=started, f=stamp(), n=shown, b=matched_bank, m=len(out.mm)))
    v = verify()
    return {"findings": shown, "matched_bank": matched_bank, "matched_mydata": len(out.mm), **v}


def verify() -> dict:
    """How many planted mistakes the findings cover. A planted mistake is found when a finding of the same rule points
    at the same document, myDATA record, bank line or (for rules about a whole trader or month) the same trader."""
    planted = db.q("SELECT * FROM planted")
    found = db.q("SELECT rule, findoc, mydata_id, bank_txn_id, trdr FROM finding")
    by_rule = defaultdict(list)
    for f in found:
        by_rule[f["rule"]].append(f)
    missed = []
    for p in planted:
        cands = by_rule.get(p["rule"], [])
        keys = [k for k in ("findoc", "mydata_id", "bank_txn_id") if p[k] is not None]
        if keys:
            ok = any(all(f[k] == p[k] for k in keys) for f in cands)
        elif p["trdr"] is not None:
            ok = any(f["trdr"] == p["trdr"] for f in cands)
        else:
            ok = bool(cands)
        if not ok:
            missed.append(p)
    return {"planted": len(planted), "planted_found": len(planted) - len(missed), "missed": missed}


# ---- sales -----------------------------------------------------------------------------------------------------------
def _sales_vs_mydata(out: Out, docs, md, trdr, as_of: date) -> None:
    income = [m for m in md if m["direction"] == "income"]
    by_mark = {m["mark"]: m for m in income}
    by_no = {(m["series"], m["aa"]): m for m in income}
    used: set[int] = set()
    for d in [x for x in docs if x["SOSOURCE"] in (1351, 1151)]:
        name = trdr.get(d["TRDR"], {}).get("NAME", "")
        m = by_mark.get(d["MYDATA_MARK"]) if d["MYDATA_MARK"] else None
        how = "mark"
        if m is None:
            num = d["FINCODE"].split("-", 1)[1].lstrip("0") if "-" in d["FINCODE"] else ""
            m = by_no.get((d["SERIES"], num))
            how = "number"
        if m is None:
            if d["ISCANCEL"]:
                continue
            if d["SOSOURCE"] == 1151:
                out.f("S07", f"{d['FINCODE']} ({name}): το δελτίο δεν έχει διαβιβαστεί, δεν έχει MARK.",
                      f"{d['FINCODE']} ({name}): the delivery note was not transmitted and has no MARK.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"])
            else:
                err = d["MYDATA_ERR"] or "-"
                out.f("S01", f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'])}: χωρίς MARK. Απάντηση myDATA: {err}.",
                      f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'], 'en')}: no MARK. myDATA answered: {err}.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
            continue
        used.add(m["id"])
        out.mm.append(dict(findoc=d["FINDOC"], mydata_id=m["id"], how=how))
        if how == "number":
            out.f("S05", f"{d['FINCODE']}: είναι στο myDATA με MARK {m['mark']}, αλλά το ERP δεν τον έχει.",
                  f"{d['FINCODE']}: in myDATA with MARK {m['mark']}, but the ERP does not hold it.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["SUMAMNT"])
        if d["ISCANCEL"] and not m["cancelled"]:
            out.f("S03", f"{d['FINCODE']} ({name}): ακυρώθηκε στο ERP, ο MARK {m['mark']} μετρά ακόμη {eur(m['total'])}.",
                  f"{d['FINCODE']} ({name}): cancelled in the ERP; MARK {m['mark']} still counts {eur(m['total'], 'en')}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=m["total"], vat=m["vat"])
            continue
        if d["ISCANCEL"]:
            continue  # cancelled on both sides: nothing to compare
        if m["cancelled"]:
            out.f("S10", f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'])}: ο MARK {m['mark']} ακυρώθηκε στο myDATA, το παραστατικό μετρά ακόμη στα βιβλία.",
                  f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'], 'en')}: MARK {m['mark']} was cancelled in myDATA; the books still count the document.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
            continue
        dn, dv = round(d["NETAMNT"] - m["net"], 2), round(d["VATAMNT"] - m["vat"], 2)
        if abs(dn) > settings.amount_tolerance or abs(dv) > settings.amount_tolerance:
            out.f("S02", f"{d['FINCODE']} ({name}): ERP καθαρό {eur(d['NETAMNT'])} / ΦΠΑ {eur(d['VATAMNT'])}, myDATA {eur(m['net'])} / {eur(m['vat'])}.",
                  f"{d['FINCODE']} ({name}): ERP net {eur(d['NETAMNT'], 'en')} / VAT {eur(d['VATAMNT'], 'en')}, myDATA {eur(m['net'], 'en')} / {eur(m['vat'], 'en')}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=dn + dv, vat=abs(dv))
        if (d["SOSOURCE"] == 1351 and m["inv_type"] == "1.1" and m.get("channel") == "erp"
                and d["TRNDATE"] > settings.einvoice_erp_until):
            out.f("S11", f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'])}: διαβιβάστηκε από το ERP, όχι μέσω παρόχου. Πρόστιμο έως {eur(d['VATAMNT'] / 2)}.",
                  f"{d['FINCODE']} ({name}) {eur(d['SUMAMNT'], 'en')}: sent from the ERP, not through a provider. Fine up to {eur(d['VATAMNT'] / 2, 'en')}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
        if d["SOSOURCE"] == 1351 and not m["classified"]:
            out.f("S06", f"{d['FINCODE']} ({name}): το myDATA δεν έχει χαρακτηρισμό εσόδου για {eur(m['net'])}.",
                  f"{d['FINCODE']} ({name}): myDATA holds no income classification for {eur(m['net'], 'en')}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=m["net"])
    afm_to_trdr = {t["AFM"]: t["TRDR"] for t in trdr.values() if t["SODTYPE"] == 13}
    for m in income:
        if m["id"] in used or m["cancelled"]:
            continue
        out.f("S04", f"MARK {m['mark']} {m['series']} {m['aa']} της {m['issue_date']:%d/%m/%Y} προς {m['counter_name']}, {eur(m['total'])}: δεν υπάρχει στο ERP.",
              f"MARK {m['mark']} {m['series']} {m['aa']} of {m['issue_date']:%d/%m/%Y} to {m['counter_name']}, {eur(m['total'], 'en')}: not in the ERP.",
              ref_date=m["issue_date"], trdr=afm_to_trdr.get(m["counter_afm"]), mydata_id=m["id"], amount=m["total"], vat=m["vat"])
    # delivery notes not invoiced by the 15th of the next month
    for d in [x for x in docs if x["SOSOURCE"] == 1151 and not x["FINDOCS"] and not x["ISCANCEL"]]:
        nm = d["TRNDATE"].replace(day=1) + timedelta(days=32)
        deadline = date(nm.year, nm.month, 15)
        if as_of > deadline:
            name = trdr.get(d["TRDR"], {}).get("NAME", "")
            out.f("S08", f"{d['FINCODE']} της {d['TRNDATE']:%d/%m/%Y} ({name}), {eur(d['SUMAMNT'])}: έπρεπε να τιμολογηθεί έως {deadline:%d/%m/%Y}.",
                  f"{d['FINCODE']} of {d['TRNDATE']:%d/%m/%Y} ({name}), {eur(d['SUMAMNT'], 'en')}: should have been invoiced by {deadline:%d/%m/%Y}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
    for d in [x for x in docs if x["SOSOURCE"] == 1351 and x["FPRMS"] == "ΠΤΕ" and not x["FINDOCS"] and not x["ISCANCEL"]]:
        name = trdr.get(d["TRDR"], {}).get("NAME", "")
        out.f("S09", f"{d['FINCODE']} ({name}), {eur(d['SUMAMNT'])}: δεν δείχνει ποιο τιμολόγιο διορθώνει.",
              f"{d['FINCODE']} ({name}), {eur(d['SUMAMNT'], 'en')}: does not say which invoice it corrects.",
              ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"])


# ---- delivery notes --------------------------------------------------------------------------------------------------
def qty(v: float, unit: str | None, lang: str = "el") -> str:
    s = f"{v:,.2f}".rstrip("0").rstrip(".")
    if lang == "el":
        s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",")
    return f"{s} {unit or ''}".strip()


def _deliveries(out: Out, docs, md, trdr, as_of: date) -> None:
    """Three quantities that must agree: what the note says was loaded, what the customer confirmed, what was invoiced."""
    notes = [d for d in docs if d["SOSOURCE"] == 1151 and not d["ISCANCEL"]]
    if not notes:
        return
    mark_of = {x["findoc"]: m["mark"] for x in out.mm for m in [next((m for m in md if m["id"] == x["mydata_id"]), None)] if m}
    lines = defaultdict(list)
    for ln in db.q("""SELECT l.*, m.NAME, m.NAME_EN, m.MTRUNIT FROM MTRLINES l JOIN MTRL m ON m.MTRL = l.MTRL
                      WHERE l.FINDOC IN (SELECT FINDOC FROM FINDOC WHERE SOSOURCE = 1151
                                         UNION SELECT FINDOCS FROM FINDOC WHERE SOSOURCE = 1151 AND FINDOCS IS NOT NULL)
                      ORDER BY l.FINDOC, l.LINENUM"""):
        lines[ln["FINDOC"]].append(ln)
    got = defaultdict(dict)
    for r in db.q("SELECT * FROM delivery_receipt"):
        got[r["mark"]][r["linenum"]] = r
    for d in notes:
        mark = mark_of.get(d["FINDOC"])
        if not mark or d["TRNDATE"] < settings.receipts_from:
            continue
        name = trdr.get(d["TRDR"], {}).get("NAME", "")
        if mark not in got:
            if (as_of - d["TRNDATE"]).days > settings.receipt_grace_days:
                out.f("D03", f"{d['FINCODE']} της {d['TRNDATE']:%d/%m/%Y} ({name}): καμία επιβεβαίωση παραλαβής.",
                      f"{d['FINCODE']} of {d['TRNDATE']:%d/%m/%Y} ({name}): no receipt confirmed.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"])
            continue
        el, en, value, vat = [], [], 0.0, 0.0
        for ln in lines[d["FINDOC"]]:
            r = got[mark].get(ln["LINENUM"])
            diff = round((r["qty"] if r else 0.0) - ln["QTY1"], 2)
            if abs(diff) < 0.005:
                continue
            el.append(f"{ln['NAME']}: φορτώθηκαν {qty(ln['QTY1'], ln['MTRUNIT'])}, παραλήφθηκαν {qty(ln['QTY1'] + diff, ln['MTRUNIT'])}")
            en.append(f"{ln['NAME_EN'] or ln['NAME']}: {qty(ln['QTY1'], ln['MTRUNIT'], 'en')} loaded, {qty(ln['QTY1'] + diff, ln['MTRUNIT'], 'en')} received")
            value += diff * ln["PRICE"]
            vat += diff * ln["PRICE"] * ln["VATPRC"] / 100
        if el:
            out.f("D01", f"{d['FINCODE']} ({name}). {'· '.join(el)}. Αξία διαφοράς {eur(value)}.",
                  f"{d['FINCODE']} ({name}). {'; '.join(en)}. Value of the difference {eur(value, 'en')}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=value, vat=abs(vat))
    by_invoice = defaultdict(list)
    for d in notes:
        if d["FINDOCS"]:
            by_invoice[d["FINDOCS"]].append(d)
    doc_by = {d["FINDOC"]: d for d in docs}
    for inv_id, ns in by_invoice.items():
        inv = doc_by.get(inv_id)
        if not inv or inv["ISCANCEL"]:
            continue
        loaded, billed, price = defaultdict(float), defaultdict(float), {}
        for n in ns:
            for ln in lines[n["FINDOC"]]:
                loaded[ln["MTRL"]] += ln["QTY1"]
        for ln in lines[inv_id]:
            billed[ln["MTRL"]] += ln["QTY1"]
            price[ln["MTRL"]] = ln
        el, en, value, vat = [], [], 0.0, 0.0
        for item in set(loaded) | set(billed):
            diff = round(billed[item] - loaded[item], 2)
            ln = price.get(item) or next(x for n in ns for x in lines[n["FINDOC"]] if x["MTRL"] == item)
            if abs(diff) < 0.005:
                continue
            el.append(f"{ln['NAME']}: δελτία {qty(loaded[item], ln['MTRUNIT'])}, τιμολόγιο {qty(billed[item], ln['MTRUNIT'])}")
            en.append(f"{ln['NAME_EN'] or ln['NAME']}: notes {qty(loaded[item], ln['MTRUNIT'], 'en')}, invoice {qty(billed[item], ln['MTRUNIT'], 'en')}")
            value += diff * ln["PRICE"]
            vat += diff * ln["PRICE"] * ln["VATPRC"] / 100
        if el:
            name = trdr.get(inv["TRDR"], {}).get("NAME", "")
            out.f("D02", f"{inv['FINCODE']} ({name}). {'· '.join(el)}. Αξία διαφοράς {eur(value)}.",
                  f"{inv['FINCODE']} ({name}). {'; '.join(en)}. Value of the difference {eur(value, 'en')}.",
                  ref_date=inv["TRNDATE"], trdr=inv["TRDR"], findoc=inv["FINDOC"], amount=value, vat=abs(vat))


# ---- purchases -------------------------------------------------------------------------------------------------------
def own_vat() -> dict[int, float]:
    """The VAT the company accounts for itself on each intra-EU purchase: every line at its item's rate."""
    return {r["FINDOC"]: r["vat"] for r in db.q("""
        SELECT l.FINDOC, round(sum(l.LINEVAL * m.VATPRC / 100), 2) AS vat FROM MTRLINES l JOIN MTRL m ON m.MTRL = l.MTRL
        JOIN FINDOC f ON f.FINDOC = l.FINDOC JOIN TRDR t ON t.TRDR = f.TRDR
        WHERE f.SOSOURCE = 1251 AND t.COUNTRY <> 'GR' GROUP BY l.FINDOC""")}


def _purchases_vs_mydata(out: Out, docs, md, trdr, rc: dict[int, float]) -> None:
    # a record the supplier cancelled supports no deduction: it matches nothing, and the booked invoice comes out as P02
    expense = [m for m in md if m["direction"] == "expense" and not m["cancelled"]]
    cancelled = {m["mark"] for m in md if m["direction"] == "expense" and m["cancelled"]}
    by_mark = {m["mark"]: m for m in expense}
    by_afm_no: dict[tuple, list[dict]] = defaultdict(list)
    by_no_total: dict[tuple, list[dict]] = defaultdict(list)
    for m in expense:
        by_afm_no[(m["issuer_afm"], digits(m["aa"]))].append(m)
        by_no_total[(digits(m["aa"]), round(m["total"], 2))].append(m)
    used: set[int] = set()
    purchases = [x for x in docs if x["SOSOURCE"] == 1251 and not x["ISCANCEL"]]
    # duplicates first: the later entry of the same supplier invoice
    seen: dict[tuple, dict] = {}
    dups: set[int] = set()
    for d in purchases:
        k = (d["TRDR"], norm_no(d["SUPINV"]))
        if not k[1]:
            continue  # no supplier number in the ERP: nothing to compare
        if k in seen:
            first = seen[k]
            dups.add(d["FINDOC"])
            name = trdr[d["TRDR"]]["NAME"]
            out.f("P05", f"{d['FINCODE']} και {first['FINCODE']}: το ίδιο τιμολόγιο {d['SUPINV']} του {name}, {eur(d['SUMAMNT'])}, καταχωρήθηκε δύο φορές.",
                  f"{d['FINCODE']} and {first['FINCODE']}: the same invoice {d['SUPINV']} from {name}, {eur(d['SUMAMNT'], 'en')}, booked twice.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
        else:
            seen[k] = d
    for d in purchases:
        if d["FINDOC"] in dups:
            continue
        t = trdr[d["TRDR"]]
        name = t["NAME"]
        foreign = t["COUNTRY"] != "GR"
        m = by_mark.get(d["MYDATA_MARK"]) if d["MYDATA_MARK"] else None
        how = "mark"
        number = digits((d["SUPINV"] or "").rsplit("-", 1)[-1])
        if m is None and number:
            cands = [x for x in by_afm_no.get((t["AFM"], number), []) if x["id"] not in used]
            m, how = (cands[0], "afm+number") if cands else (None, "")
        if m is None and number and not foreign:
            cands = [x for x in by_no_total.get((number, round(d["SUMAMNT"], 2)), [])
                     if x["id"] not in used and x["issuer_afm"] != t["AFM"] and fuzz.token_set_ratio(x["issuer_name"], name) > 80]
            if cands:
                m, how = cands[0], "number+amount"
                out.f("P08", f"{d['FINCODE']} ({name}): στο ERP ο ΑΦΜ είναι {t['AFM']}, ο προμηθευτής διαβίβασε με {m['issuer_afm']}.",
                      f"{d['FINCODE']} ({name}): the ERP has tax number {t['AFM']}; the supplier transmitted as {m['issuer_afm']}.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["SUMAMNT"])
        if m is None:
            if foreign:
                out.f("P06", f"{d['FINCODE']} ({name}) {eur(d['NETAMNT'])}: το 14.1 δεν διαβιβάστηκε· ΦΠΑ αυτοπαράδοσης {eur(rc.get(d['FINDOC'], 0))}.",
                      f"{d['FINCODE']} ({name}) {eur(d['NETAMNT'], 'en')}: the 14.1 was not transmitted; reverse-charge VAT {eur(rc.get(d['FINDOC'], 0), 'en')}.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["NETAMNT"], vat=rc.get(d["FINDOC"], 0))
            else:
                why_el, why_en = (("ακυρώθηκε στο myDATA", "cancelled in myDATA") if d["MYDATA_MARK"] in cancelled
                                  else ("δεν υπάρχει στο myDATA", "not in myDATA"))
                out.f("P02", f"{d['FINCODE']} = {d['SUPINV'] or '-'} του {name}, {eur(d['SUMAMNT'])}: {why_el}. ΦΠΑ {eur(d['VATAMNT'])} σε κίνδυνο.",
                      f"{d['FINCODE']} = {d['SUPINV'] or '-'} from {name}, {eur(d['SUMAMNT'], 'en')}: {why_en}. VAT {eur(d['VATAMNT'], 'en')} at risk.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"], vat=d["VATAMNT"])
            continue
        used.add(m["id"])
        out.mm.append(dict(findoc=d["FINDOC"], mydata_id=m["id"], how=how))
        if not foreign and how != "number+amount" and m["issuer_afm"] != t["AFM"]:
            out.f("P08", f"{d['FINCODE']} ({name}): στο ERP ο ΑΦΜ είναι {t['AFM']}, ο προμηθευτής διαβίβασε με {m['issuer_afm']}.",
                  f"{d['FINCODE']} ({name}): the ERP has tax number {t['AFM']}; the supplier transmitted as {m['issuer_afm']}.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["SUMAMNT"])
        if not foreign:
            dn, dv = round(d["NETAMNT"] - m["net"], 2), round(d["VATAMNT"] - m["vat"], 2)
            if abs(dn) > settings.amount_tolerance or abs(dv) > settings.amount_tolerance:
                out.f("P03", f"{d['FINCODE']} = {d['SUPINV']} ({name}): βιβλία {eur(d['NETAMNT'])} + ΦΠΑ {eur(d['VATAMNT'])}, myDATA {eur(m['net'])} + {eur(m['vat'])}.",
                      f"{d['FINCODE']} = {d['SUPINV']} ({name}): books {eur(d['NETAMNT'], 'en')} + VAT {eur(d['VATAMNT'], 'en')}, myDATA {eur(m['net'], 'en')} + {eur(m['vat'], 'en')}.",
                      ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=dn + dv, vat=abs(dv))
        if not m["classified"]:
            out.f("P04", f"{d['FINCODE']} = {d['SUPINV']} ({name}), {eur(d['NETAMNT'])}: καταχωρημένο, χωρίς χαρακτηρισμό στο myDATA.",
                  f"{d['FINCODE']} = {d['SUPINV']} ({name}), {eur(d['NETAMNT'], 'en')}: booked, not classified in myDATA.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], mydata_id=m["id"], amount=d["NETAMNT"])
    afm_to_trdr = {t["AFM"]: t["TRDR"] for t in trdr.values() if t["SODTYPE"] == 12}
    for m in expense:
        if m["id"] in used or m["cancelled"]:
            continue
        rule = "P07" if m["inv_type"].startswith("5.") else "P01"
        out.f(rule, f"MARK {m['mark']}: {m['series']}-{m['aa']} του {m['issuer_name']} της {m['issue_date']:%d/%m/%Y}, {eur(m['total'])} (ΦΠΑ {eur(m['vat'])}): δεν είναι στα βιβλία.",
              f"MARK {m['mark']}: {m['series']}-{m['aa']} from {m['issuer_name']} of {m['issue_date']:%d/%m/%Y}, {eur(m['total'], 'en')} (VAT {eur(m['vat'], 'en')}): not in the books.",
              ref_date=m["issue_date"], trdr=afm_to_trdr.get(m["issuer_afm"]), mydata_id=m["id"], amount=m["total"], vat=m["vat"])


# ---- bank ------------------------------------------------------------------------------------------------------------
FEE_RX = re.compile(r"ΠΡΟΜΗΘΕΙΑ|ΣΥΝΔΡΟΜΗ|ΕΞΟΔΑ")
CHQ_RX = re.compile(r"ΚΑΤΑΘΕΣΗ ΕΠΙΤΑΓΗΣ ΑΡ\. (\d+)")
CHQ_BACK_RX = re.compile(r"ΕΠΙΣΤΡΟΦΗ.*ΕΠΙΤΑΓΗΣ ΑΡ\. (\d+)")


def _bank(out: Out, docs, trdr, as_of: date) -> None:
    accounts = {a["id"]: a for a in db.q("SELECT * FROM bank_account")}
    own_ibans = {a["iban"] for a in accounts.values()}
    txns = db.q("SELECT * FROM bank_txn ORDER BY booked_on, id")
    for t in txns:
        t["booked_on"] = d_(t["booked_on"])
    money = [d for d in docs if d["SOSOURCE"] in (1381, 1281, 1412) and d["BANKACC"] and not d["ISCANCEL"]]
    fee_docs = {}
    for d in [x for x in money if x["SOSOURCE"] == 1412 and (x["COMMENTS"] or "").startswith("Τραπεζικά έξοδα")]:
        m, y = d["COMMENTS"].split()[-1].split("/")
        fee_docs[(d["BANKACC"], int(y), int(m))] = d
    money = [d for d in money if d["FINDOC"] not in {x["FINDOC"] for x in fee_docs.values()}]
    cheques = {d["CHEQUENO"]: d for d in money if d["CHEQUENO"]}
    matched_doc: set[int] = set()
    matched_txn: set[int] = set()
    doc_by_txn: dict[int, dict] = {}

    def link(t, d, how, diff=0.0, score=1.0):
        matched_txn.add(t["id"])
        if d is not None:
            matched_doc.add(d["FINDOC"])
            doc_by_txn[t["id"]] = d
        out.bm.append(dict(bank_txn_id=t["id"], findoc=None if d is None else d["FINDOC"], how=how, diff=round(diff, 2), score=score))

    # 1. own transfers, charges, interest, cheques
    fees_by_month: dict[tuple, list[dict]] = defaultdict(list)
    returns = []
    for t in txns:
        desc = t["description"] or ""
        if t["counterparty_iban"] in own_ibans:
            link(t, None, "own_transfer")
        elif t["amount"] < 0 and FEE_RX.search(desc):
            fees_by_month[(t["account_id"], t["booked_on"].year, t["booked_on"].month)].append(t)
        elif (mt := CHQ_RX.search(desc)) and mt.group(1) in cheques:
            link(t, cheques[mt.group(1)], "cheque")
        elif CHQ_BACK_RX.search(desc):
            returns.append(t)
    for (acc, y, mth), lines in fees_by_month.items():
        if (y, mth) == (as_of.year, as_of.month):
            for t in lines:
                link(t, None, "charges_current_month")
            continue  # booked when the month closes
        total = round(sum(t["amount"] for t in lines), 2)
        gl = fee_docs.get((acc, y, mth))
        if gl and abs(gl["SUMAMNT"] - total) <= 0.05:
            for t in lines:
                link(t, gl, "charges")
            matched_doc.add(gl["FINDOC"])
        else:
            for t in lines:
                link(t, None, "charges_unbooked")
            booked = gl["SUMAMNT"] if gl else 0.0
            out.f("B04", f"{accounts[acc]['name']} {mth:02d}/{y}: έξοδα τράπεζας {eur(-total)} στο αντίγραφο, {eur(-booked)} στα βιβλία ({len(lines)} χρεώσεις).",
                  f"{accounts[acc]['name']} {mth:02d}/{y}: bank charges {eur(-total, 'en')} on the statement, {eur(-booked, 'en')} in the books ({len(lines)} charges).",
                  ref_date=date(y, mth, 1), bank_txn_id=lines[-1]["id"], amount=total - booked)

    # 2. receipts and payments: same account, same sign, same amount, within the window; best evidence first
    def sign(d):
        return 1 if d["SOSOURCE"] == 1381 else -1 if d["SOSOURCE"] == 1281 else (1 if d["SUMAMNT"] > 0 else -1)

    def signed(d):
        return abs(d["SUMAMNT"]) * sign(d)

    alloc_codes = defaultdict(set)
    for r in db.q("SELECT m.PAYDOC, f.FINCODE, f.SUPINV FROM TRDTRNMATCH m JOIN FINDOC f ON f.FINDOC = m.INVDOC"):
        alloc_codes[r["PAYDOC"]].update(x for x in (r["FINCODE"], r["SUPINV"]) if x)
    by_amount: dict[tuple, list[dict]] = defaultdict(list)
    for d in money:
        if d["FINDOC"] not in matched_doc:
            by_amount[(d["BANKACC"], round(signed(d), 2))].append(d)
    window = timedelta(days=settings.bank_date_window_days)

    def identity(t, d) -> float:
        """How surely the line and the entry concern the same payer or payee, whatever the dates."""
        s = 0.0
        tr = trdr.get(d["TRDR"]) if d["TRDR"] else None
        ref = (t["reference"] or "") + " " + (t["description"] or "")
        if tr and tr["IBAN"] and t["counterparty_iban"] == tr["IBAN"]:
            s += 3
        if any(code and code in ref for code in alloc_codes.get(d["FINDOC"], ())):
            s += 3
        if tr and tr["CODE"] in ref:
            s += 2
        if tr and t["counterparty"]:
            s += fuzz.token_set_ratio(fold(tr["NAME"]), fold(t["counterparty"])) / 50
        if d["SOSOURCE"] == 1412:
            kw = {"ΜΙΣΘΟΔΟΣΙΑ": "Μισθοδοσία", "ΕΦΚΑ": "ΕΦΚΑ", "ΑΑΔΕ": "ΦΠΑ", "ΤΟΚΟΙ": "τόκοι"}
            s += 3 if any(k in (t["description"] or "") and v in (d["COMMENTS"] or "") for k, v in kw.items()) else 0
        return s

    def evidence(t, d) -> float:
        return identity(t, d) - abs((t["booked_on"] - d["TRNDATE"]).days) * 0.2

    pairs = []
    for t in txns:
        if t["id"] in matched_txn:
            continue
        for d in by_amount.get((t["account_id"], round(t["amount"], 2)), []):
            if abs(t["booked_on"] - d["TRNDATE"]) <= window:
                pairs.append((evidence(t, d), t, d))
    for score, t, d in sorted(pairs, key=lambda p: -p[0]):
        if t["id"] in matched_txn or d["FINDOC"] in matched_doc:
            continue
        link(t, d, "amount+date" + ("+evidence" if score >= 2 else ""), score=round(score, 2))

    # 3. receipts short by a fee kept on the way
    open_docs = [d for d in money if d["FINDOC"] not in matched_doc and d["SOSOURCE"] == 1381]
    for t in txns:
        if t["id"] in matched_txn or t["amount"] <= 0:
            continue
        best = None
        for d in open_docs:
            if d["FINDOC"] in matched_doc or d["BANKACC"] != t["account_id"]:
                continue
            short = round(d["SUMAMNT"] - t["amount"], 2)
            if 0 < short <= settings.fee_withheld_max and abs(t["booked_on"] - d["TRNDATE"]) <= window:
                e = evidence(t, d)
                # a name that agrees by 90 % is enough (as in _who); the date only ranks the candidates
                if identity(t, d) >= 1.8 and (best is None or e > best[0]):
                    best = (e, d, short)
        if best:
            e, d, short = best
            link(t, d, "amount-fee", diff=-short, score=round(e, 2))
            name = trdr[d["TRDR"]]["NAME"]
            out.f("B03", f"{d['FINCODE']} ({name}): στα βιβλία {eur(d['SUMAMNT'])}, στην τράπεζα {eur(t['amount'])}. Λείπουν {eur(short)}.",
                  f"{d['FINCODE']} ({name}): booked {eur(d['SUMAMNT'], 'en')}, the bank received {eur(t['amount'], 'en')}. {eur(short, 'en')} short.",
                  ref_date=t["booked_on"], trdr=d["TRDR"], findoc=d["FINDOC"], bank_txn_id=t["id"], amount=-short)

    # 4. returned cheques
    for t in returns:
        no = CHQ_BACK_RX.search(t["description"]).group(1)
        d = cheques.get(no)
        link(t, d, "cheque_returned")
        name = trdr[d["TRDR"]]["NAME"] if d else "-"
        out.f("B06", f"Επιταγή {no} ({name}) {eur(-t['amount'])} επέστρεψε στις {t['booked_on']:%d/%m/%Y}. Στα βιβλία μετρά ακόμη ως είσπραξη {d['FINCODE'] if d else ''}.",
              f"Cheque {no} ({name}) {eur(-t['amount'], 'en')} came back on {t['booked_on']:%d/%m/%Y}. The books still count it as receipt {d['FINCODE'] if d else ''}.",
              ref_date=t["booked_on"], trdr=d["TRDR"] if d else None, findoc=d["FINDOC"] if d else None, bank_txn_id=t["id"],
              amount=t["amount"])

    # 5. what is left on the bank side
    customers = [t for t in trdr.values() if t["SODTYPE"] == 13]
    suppliers = [t for t in trdr.values() if t["SODTYPE"] == 12]
    open_inv = _open_invoices()
    for t in txns:
        if t["id"] in matched_txn:
            continue
        if t["amount"] > 0:
            c = _who(t, customers)
            sugg_el = sugg_en = ""
            if c:
                invs = _subset(open_inv.get(c["TRDR"], []), t["amount"])
                if invs:
                    sugg_el = f" Πρόταση: {c['NAME']}, τιμολόγια {', '.join(i['FINCODE'] for i in invs)}."
                    sugg_en = f" Suggested: {c['NAME']}, invoices {', '.join(i['FINCODE'] for i in invs)}."
                else:
                    sugg_el, sugg_en = f" Πιθανός πελάτης: {c['NAME']}.", f" Likely customer: {c['NAME']}."
            out.f("B01", f"{t['booked_on']:%d/%m/%Y} {eur(t['amount'])} «{t['description']}».{sugg_el or ' Άγνωστος καταθέτης: ζητήστε το αντίγραφο από την τράπεζα.'}",
                  f"{t['booked_on']:%d/%m/%Y} {eur(t['amount'], 'en')} \"{t['description']}\".{sugg_en or ' Unknown payer: ask the bank for the deposit slip.'}",
                  ref_date=t["booked_on"], trdr=c["TRDR"] if c else None, bank_txn_id=t["id"], amount=t["amount"])
        else:
            twin = next((x for x in txns if x["id"] in doc_by_txn and x["account_id"] == t["account_id"] and x["amount"] == t["amount"]
                         and x["counterparty_iban"] == t["counterparty_iban"] and 0 < (t["booked_on"] - x["booked_on"]).days <= 10), None)
            s = _who(t, suppliers)
            if twin:
                d = doc_by_txn[twin["id"]]
                out.f("B05", f"{s['NAME'] if s else t['counterparty']}: {eur(-t['amount'])} στις {twin['booked_on']:%d/%m} και ξανά στις {t['booked_on']:%d/%m}. Τα βιβλία έχουν μία πληρωμή ({d['FINCODE']}).",
                      f"{s['NAME'] if s else t['counterparty']}: {eur(-t['amount'], 'en')} on {twin['booked_on']:%d/%m} and again on {t['booked_on']:%d/%m}. The books hold one payment ({d['FINCODE']}).",
                      ref_date=t["booked_on"], trdr=d["TRDR"], findoc=d["FINDOC"], bank_txn_id=t["id"], amount=t["amount"])
            else:
                out.f("B07", f"{t['booked_on']:%d/%m/%Y} {eur(-t['amount'])} προς {s['NAME'] if s else t['counterparty'] or '-'} «{t['reference'] or ''}»: δεν υπάρχει πληρωμή στα βιβλία.",
                      f"{t['booked_on']:%d/%m/%Y} {eur(-t['amount'], 'en')} to {s['NAME'] if s else t['counterparty'] or '-'} \"{t['reference'] or ''}\": no payment in the books.",
                      ref_date=t["booked_on"], trdr=s["TRDR"] if s else None, bank_txn_id=t["id"], amount=t["amount"])
    # 6. what is left on the books' side
    last = max((t["booked_on"] for t in txns), default=as_of)
    for d in money:
        if d["FINDOC"] in matched_doc:
            continue
        if d["CHEQUENO"] and d_(d["CHEQUEDUE"]) > last - timedelta(days=3):
            continue  # cheque in the portfolio, not due yet
        if d["TRNDATE"] > last - timedelta(days=2):
            continue  # booked in the last two days: the statement may not show it yet
        name = trdr[d["TRDR"]]["NAME"] if d["TRDR"] else (d["COMMENTS"] or "")
        out.f("B02", f"{d['FINCODE']} της {d['TRNDATE']:%d/%m/%Y} ({name}) {eur(abs(d['SUMAMNT']))} στον λογαριασμό «{accounts[d['BANKACC']]['name']}»: δεν βρέθηκε στο αντίγραφο.",
              f"{d['FINCODE']} of {d['TRNDATE']:%d/%m/%Y} ({name}) {eur(abs(d['SUMAMNT']), 'en')} to account \"{accounts[d['BANKACC']]['name']}\": not on the statement.",
              ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=signed(d))


def _who(t: dict, traders: list[dict]) -> dict | None:
    if t["counterparty_iban"]:
        for tr in traders:
            if tr["IBAN"] and tr["IBAN"] == t["counterparty_iban"]:
                return tr
    if t["counterparty"]:
        best = max(traders, key=lambda tr: fuzz.token_set_ratio(fold(tr["NAME"]), fold(t["counterparty"])))
        if fuzz.token_set_ratio(fold(best["NAME"]), fold(t["counterparty"])) >= 90:
            return best
    return None


def _open_invoices() -> dict[int, list[dict]]:
    rows = db.q("""SELECT f.FINDOC, f.FINCODE, f.TRDR, f.TRNDATE, f.DUEDATE,
                          round(f.SUMAMNT - coalesce((SELECT sum(AMOUNT) FROM TRDTRNMATCH m WHERE m.INVDOC = f.FINDOC), 0), 2) AS open
                   FROM FINDOC f WHERE f.SOSOURCE = 1351 AND f.FPRMS <> 'ΠΤΕ' AND f.ISCANCEL = 0
                   ORDER BY f.TRNDATE, f.FINDOC""")
    out = defaultdict(list)
    for r in rows:
        if r["open"] > 0.005:
            out[r["TRDR"]].append(r)
    return out


def _subset(invs: list[dict], amount: float) -> list[dict] | None:
    """Open invoices that add up to the amount: one invoice, or a run of the oldest ones (how customers pay)."""
    for i in invs:
        if abs(i["open"] - amount) <= 0.01:
            return [i]
    for start in range(len(invs)):
        s = 0.0
        for end in range(start, min(start + 6, len(invs))):
            s += invs[end]["open"]
            if abs(s - amount) <= 0.01:
                return invs[start:end + 1]
    return None


# ---- compliance ------------------------------------------------------------------------------------------------------
def _compliance(out: Out, docs, trdr) -> None:
    for d in docs:
        if d["SOSOURCE"] in (1381, 1281) and d["PAYMODE"] == "Μετρητά" and d["SUMAMNT"] > settings.cash_limit and not d["ISCANCEL"]:
            name = trdr[d["TRDR"]]["NAME"]
            kind_el, kind_en = ("είσπραξη από", "receipt from") if d["SOSOURCE"] == 1381 else ("πληρωμή σε", "payment to")
            out.f("C04" if d["SOSOURCE"] == 1381 else "C01", f"{d['FINCODE']} της {d['TRNDATE']:%d/%m/%Y}: {kind_el} {name} {eur(d['SUMAMNT'])} σε μετρητά.",
                  f"{d['FINCODE']} of {d['TRNDATE']:%d/%m/%Y}: {kind_en} {name} {eur(d['SUMAMNT'], 'en')} in cash.",
                  ref_date=d["TRNDATE"], trdr=d["TRDR"], findoc=d["FINDOC"], amount=d["SUMAMNT"])
    for t in trdr.values():
        if t["COUNTRY"] == "GR" and not afm_valid(t["AFM"]):
            who_el, who_en = ("Πελάτης", "Customer") if t["SODTYPE"] == 13 else ("Προμηθευτής", "Supplier")
            out.f("C02", f"{who_el} {t['CODE']} {t['NAME']}: ΑΦΜ {t['AFM']} δεν περνά τον έλεγχο ψηφίου.",
                  f"{who_en} {t['CODE']} {t['NAME']}: tax number {t['AFM']} fails the check digit.", trdr=t["TRDR"])
        if t["COUNTRY"] in EU and t["SODTYPE"] == 13 and not VIES.match((t["AFM"] or "").upper()):
            out.f("C03", f"Πελάτης {t['CODE']} {t['NAME']} ({t['COUNTRY']}): ΑΦΜ ΕΕ «{t['AFM']}» δεν έχει έγκυρη μορφή.",
                  f"Customer {t['CODE']} {t['NAME']} ({t['COUNTRY']}): EU VAT number \"{t['AFM']}\" has no valid form.", trdr=t["TRDR"])


def _by_cause(out: Out, md, trdr) -> None:
    """One wrong tax number on a supplier's record is one mistake to correct, however many invoices show it."""
    issuer = {m["id"]: m["issuer_afm"] for m in md}
    groups = defaultdict(list)
    for f in out.findings:
        if f["rule"] == "P08":
            groups[(f["trdr"], issuer[f["mydata_id"]])].append(f)
    invalid = {f["trdr"]: f for f in out.findings if f["rule"] == "C02"}
    for (tid, afm), fs in groups.items():
        t, n = trdr[tid], len(fs)
        bad = invalid.get(tid)
        last = max(fs, key=lambda f: f["ref_date"])
        out.f("P08", f"{t['NAME']}: στο ERP ο ΑΦΜ είναι {t['AFM']}{' (δεν περνά τον έλεγχο ψηφίου)' if bad else ''}, ο προμηθευτής διαβιβάζει με {afm}. "
                     f"Μία διόρθωση στην καρτέλα του· {'εμφανίζεται σε 1 παραστατικό' if n == 1 else f'εμφανίζεται σε {n} παραστατικά'}.",
              f"{t['NAME']}: the ERP has tax number {t['AFM']}{' (fails the check digit)' if bad else ''}; the supplier transmits as {afm}. "
              f"One correction on its record; it shows on {n} document{'' if n == 1 else 's'}.",
              ref_date=last["ref_date"], trdr=tid, amount=sum(f["amount"] or 0 for f in fs))
        root = out.findings[-1]
        for f in fs + ([bad] if bad else []):
            f["cause"] = root["key"]


# ---- VAT -------------------------------------------------------------------------------------------------------------
def vat_months(docs=None, md=None) -> list[dict]:
    """Output and input VAT per month, from the books and from myDATA, side by side."""
    docs = docs if docs is not None else [dict(d, TRNDATE=d_(d["TRNDATE"])) for d in db.q("SELECT * FROM FINDOC")]
    md = md if md is not None else [dict(m, issue_date=d_(m["issue_date"])) for m in db.q("SELECT * FROM mydata_doc")]
    foreign = {t["TRDR"] for t in db.q("SELECT TRDR FROM TRDR WHERE COUNTRY <> 'GR'")}
    rc = own_vat()
    rows: dict[str, dict] = defaultdict(lambda: dict(out_books=0.0, in_books=0.0, rc_books=0.0, out_md=0.0, in_md=0.0, rc_md=0.0,
                                                     sales_net=0.0, purch_net=0.0))
    for d in docs:
        if d["ISCANCEL"]:
            continue
        k = f"{d['TRNDATE']:%Y-%m}"
        sg = -1 if d["FPRMS"] in ("ΠΤΕ", "ΠΙΣ") else 1
        if d["SOSOURCE"] == 1351:
            rows[k]["out_books"] += sg * d["VATAMNT"]
            rows[k]["sales_net"] += sg * d["NETAMNT"]
        elif d["SOSOURCE"] == 1251:
            if d["TRDR"] in foreign:
                rows[k]["rc_books"] += rc.get(d["FINDOC"], 0.0)
            else:
                rows[k]["in_books"] += sg * d["VATAMNT"]
            rows[k]["purch_net"] += sg * d["NETAMNT"]
    for m in md:
        if m["cancelled"] or m["inv_type"] == "9.3":
            continue
        k = f"{m['issue_date']:%Y-%m}"
        sg = -1 if m["inv_type"].startswith("5.") else 1
        if m["direction"] == "income":
            rows[k]["out_md"] += sg * m["vat"]
        elif m["inv_type"] == "14.1":
            rows[k]["rc_md"] += m["vat"]
        else:
            rows[k]["in_md"] += sg * m["vat"]
    out = []
    for k in sorted(rows):
        r = {x: round(v, 2) for x, v in rows[k].items()}
        r["month"] = k
        r["payable_books"] = round(r["out_books"] - r["in_books"], 2)
        r["payable_md"] = round(r["out_md"] - r["in_md"], 2)
        r["diff"] = round(r["payable_books"] - r["payable_md"], 2)
        r["rc_diff"] = round(r["rc_books"] - r["rc_md"], 2)
        out.append(r)
    return out


def _vat(out: Out, docs, md, as_of: date) -> None:
    for r in vat_months(docs, md):
        if r["month"] < "2026-01":
            continue
        if abs(r["diff"]) > 1 or abs(r["rc_diff"]) > 1:
            y, m = map(int, r["month"].split("-"))
            out.f("V01", f"{m:02d}/{y}: ΦΠΑ {vat_words(r['payable_books'])} κατά τα βιβλία, {vat_words(r['payable_md'])} κατά το myDATA (διαφορά {eur(r['diff'])})."
                         + (f" Αυτοπαράδοση: διαφορά {eur(r['rc_diff'])}." if abs(r["rc_diff"]) > 1 else ""),
                  f"{m:02d}/{y}: VAT: {vat_words(r['payable_books'], 'en')} per the books, {vat_words(r['payable_md'], 'en')} per myDATA (difference {eur(r['diff'], 'en')})."
                  + (f" Reverse charge: difference {eur(r['rc_diff'], 'en')}." if abs(r["rc_diff"]) > 1 else ""),
                  ref_date=date(y, m, 1), amount=r["diff"], vat=abs(r["diff"]) + abs(r["rc_diff"]))
