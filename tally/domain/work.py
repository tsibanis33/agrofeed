"""The work that follows a finding: what people decided about it, the month's file for the VAT return, the suppliers to
write to, the entries to pass in the ERP, the delivery notes, a supplier's statement against the books, and the
accounting office's view over all its companies. Reads through `views`; the only table it writes is finding_state."""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import date, timedelta

from .. import db
from ..config import settings
from . import views
from .recon import d_, digits, own_vat, stamp, vat_months
from .rules import RULES, owner

STATUSES = {"open": ("Ανοιχτό", "Open"), "approved": ("Εγκρίθηκε", "Approved"), "explained": ("Εξηγήθηκε", "Explained")}


# ---- what people decided -----------------------------------------------------------------------------------------------
def set_state(key: str, status: str, assignee: str | None, note: str | None) -> None:
    status = status if status in STATUSES else "open"
    with db.write() as c:
        c.exec_driver_sql("DELETE FROM finding_state WHERE key = ?", (key,))
        if status != "open" or (assignee or "").strip() or (note or "").strip():
            c.exec_driver_sql("INSERT INTO finding_state (key, status, assignee, note, updated) VALUES (?, ?, ?, ?, ?)",
                              (key, status, (assignee or "").strip()[:60] or None, (note or "").strip()[:1000] or None,
                               stamp().replace("T", " ")[:16]))


def change_states(items: list[dict]) -> list[dict]:
    """Several decisions in one transaction; a field that is not given stays as it is. Returns what each finding had before,
    in the same shape, so that sending it back undoes the change."""
    before = []
    with db.write():
        for it in items:
            f = next(iter(views.findings(key=it["key"])), None)
            if not f:
                raise KeyError(it["key"])
            old = {k: f[k] or "" for k in ("status", "assignee", "note")}
            before.append(dict(old, key=it["key"]))
            new = old | {k: it[k] for k in old if it.get(k) is not None}
            set_state(it["key"], new["status"], new["assignee"], new["note"])
    return before


def assignees() -> list[str]:
    return [r["assignee"] for r in db.q("SELECT DISTINCT assignee FROM finding_state WHERE assignee IS NOT NULL ORDER BY 1")]


def open_counts() -> dict[str, int]:
    """What still waits for somebody: the numbers next to the menu."""
    return {"findings": len(views.findings(status="open")),
            "entries": sum(1 for e in entries() if e["complete"] and e["status"] == "open")}


# ---- the month ---------------------------------------------------------------------------------------------------------
def closing_month() -> str:
    """The month whose return is due next: the one before the data date."""
    return (views.as_of().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def vat_deadline(month: str) -> date:
    """The periodic return is due on the last working day of the month after."""
    y, m = map(int, month.split("-"))
    return views._last_working(y + (m == 12), m % 12 + 1)


def explain(month: str) -> list[dict]:
    """Every document that makes the month's VAT differ between the books and myDATA. A document counts in the month of its
    own date on each side, so the rows add up to the difference exactly."""
    rc = own_vat()
    md = {m["id"]: m for m in db.q("SELECT * FROM mydata_doc")}
    docs = db.q("""SELECT f.FINDOC, f.FINCODE, f.SOSOURCE, f.FPRMS, f.TRNDATE, f.VATAMNT, f.ISCANCEL, f.TRDR, t.NAME AS trader, t.COUNTRY,
                          (SELECT mm.mydata_id FROM mydata_match mm WHERE mm.findoc = f.FINDOC) AS mydata_id
                   FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR WHERE f.SOSOURCE IN (1351, 1251)""")
    by_afm = {t["AFM"]: t for t in db.q("SELECT TRDR, NAME, AFM FROM TRDR")}
    rules = defaultdict(set)
    for f in db.q("SELECT rule, findoc, mydata_id FROM finding WHERE area IN ('sales', 'purchases', 'delivery')"):
        for k in ("findoc", "mydata_id"):
            if f[k]:
                rules[(k, f[k])].add(f["rule"])

    def books(d) -> tuple[str, float]:
        side = "out" if d["SOSOURCE"] == 1351 else "rc" if d["COUNTRY"] != "GR" else "in"
        if d["ISCANCEL"] or str(d["TRNDATE"])[:7] != month:
            return side, 0.0
        sign = -1 if d["FPRMS"] in ("ΠΤΕ", "ΠΙΣ") else 1
        return side, rc.get(d["FINDOC"], 0.0) if side == "rc" else sign * d["VATAMNT"]

    def mydata(m) -> tuple[str, float]:
        side = "out" if m["direction"] == "income" else "rc" if m["inv_type"] == "14.1" else "in"
        if m["cancelled"] or m["inv_type"] == "9.3" or str(m["issue_date"])[:7] != month:
            return side, 0.0
        return side, (-1 if m["inv_type"].startswith("5.") else 1) * m["vat"]

    rows, used = [], set()
    for d in docs:
        m = md.get(d["mydata_id"])
        side, b = books(d)
        v = mydata(m)[1] if m else 0.0
        if m:
            used.add(m["id"])
        if abs(b - v) < 0.005:
            continue
        rs = rules[("findoc", d["FINDOC"])] | (rules[("mydata_id", m["id"])] if m else set())
        rows.append(dict(side=side, findoc=d["FINDOC"], code=d["FINCODE"], trdr=d["TRDR"], trader=d["trader"], date=d["TRNDATE"],
                         books=round(b, 2), mydata=round(v, 2), rules=sorted(rs), mark=m["mark"] if m else None,
                         other_month=bool(m) and str(m["issue_date"])[:7] != str(d["TRNDATE"])[:7]))
    for m in md.values():
        side, v = mydata(m)
        if m["id"] in used or abs(v) < 0.005:
            continue
        who = by_afm.get(m["counter_afm"] if m["direction"] == "income" else m["issuer_afm"]) or {}
        rows.append(dict(side=side, findoc=None, code=f"{m['series']} {m['aa']}", trdr=who.get("TRDR"),
                         trader=who.get("NAME") or (m["counter_name"] if m["direction"] == "income" else m["issuer_name"]),
                         date=m["issue_date"], books=0.0, mydata=round(v, 2), rules=sorted(rules[("mydata_id", m["id"])]),
                         mark=m["mark"], other_month=False))
    for r in rows:
        # what the row does to the VAT payable (books less myDATA); the reverse charge has its own total
        r["effect"] = round((r["books"] - r["mydata"]) * (-1 if r["side"] == "in" else 1), 2)
        r["owner"] = owner(r["rules"][0]) if r["rules"] else "us"
    return sorted(rows, key=lambda r: -abs(r["effect"]))


def month_file(month: str) -> dict:
    zero = dict(month=month, out_books=0.0, in_books=0.0, rc_books=0.0, out_md=0.0, in_md=0.0, rc_md=0.0, payable_books=0.0,
                payable_md=0.0, diff=0.0, rc_diff=0.0)
    v = next((r for r in vat_months() if r["month"] == month), zero)
    rows = explain(month)
    fs = views.findings(month=month)
    blocking = [f for f in fs if f["area"] in ("sales", "purchases", "delivery") and f["severity"] != "low" and f["status"] != "explained"]
    deadline = vat_deadline(month)
    return dict(month=month, vat=v, rows=[r for r in rows if r["side"] != "rc"], rc_rows=[r for r in rows if r["side"] == "rc"],
                findings=fs, blocking=blocking, deadline=deadline, days_left=(deadline - views.as_of()).days,
                ready=abs(v["diff"]) <= 1 and abs(v["rc_diff"]) <= 1 and not blocking,
                closed=sum(1 for f in fs if f["status"] != "open"), steps=_close_steps(month, v, fs, blocking))


def _close_steps(month: str, v: dict, fs: list[dict], blocking: list[dict]) -> list[dict]:
    """The month's checklist. The steps marked `must` are exactly the conditions of `ready`; the others are worth closing
    but do not change the VAT return."""
    def count(area):
        return sum(1 for f in blocking if f["area"] == area)

    def waiting(*areas):
        return sum(1 for f in fs if f["area"] in areas and f["status"] == "open")

    keys = {f["key"] for f in fs}
    to_approve = sum(1 for e in entries() if e["key"] in keys and e["complete"] and e["status"] == "open")
    steps = [dict(key=a, left=count(a), must=True, link=f"/findings?area={a}&month={month}") for a in ("sales", "purchases", "delivery")]
    steps += [dict(key="vat", amount=v["diff"], left=int(abs(v["diff"]) > 1), must=True, link="#difference"),
              dict(key="rc", amount=v["rc_diff"], left=int(abs(v["rc_diff"]) > 1), must=True, link="#reverse-charge"),
              dict(key="entries", left=to_approve, must=False, link="/entries"),
              dict(key="bank", left=waiting("bank"), must=False, link=f"/findings?area=bank&month={month}"),
              dict(key="compliance", left=waiting("compliance"), must=False, link=f"/findings?area=compliance&month={month}")]
    return steps


# ---- suppliers to write to -----------------------------------------------------------------------------------------------
CHASE = ("P02", "P01", "P03", "P07")


def chase() -> list[dict]:
    """One letter per supplier for everything only they can put right, with the date by which it matters."""
    co = views.company()
    sup = {t["TRDR"]: t for t in db.q("SELECT * FROM TRDR WHERE SODTYPE = 12")}
    md = {m["id"]: m for m in db.q("SELECT * FROM mydata_doc WHERE direction = 'expense'")}
    doc = {d["FINDOC"]: d for d in db.q("SELECT FINDOC, FINCODE, SUPINV, TRNDATE, SUMAMNT, NETAMNT, VATAMNT FROM FINDOC WHERE SOSOURCE = 1251")}
    groups: dict[int, dict] = {}
    for f in views.findings(rules=CHASE):
        t = sup.get(f["trdr"])
        if not t:
            continue
        g = groups.setdefault(t["TRDR"], dict(trdr=t["TRDR"], name=t["NAME"], email=t["EMAIL"], afm=t["AFM"], items=[], deadline=None, vat=0.0))
        d, m = doc.get(f["findoc"]), md.get(f["mydata_id"])
        month = str(f["ref_date"])[:7]
        item = dict(f, number=(d["SUPINV"] if d else f"{m['series']}-{m['aa']}" if m else ""), date=d_(f["ref_date"]),
                    total=(d["SUMAMNT"] if d else m["total"] if m else 0.0), books=d, md=m,
                    deadline=vat_deadline(month))
        g["items"].append(item)
        g["vat"] += f["vat_at_risk"] or 0
        if item["deadline"]:
            g["deadline"] = min(g["deadline"] or item["deadline"], item["deadline"])
    out = []
    for g in groups.values():
        g["days_left"] = (g["deadline"] - views.as_of()).days if g["deadline"] else None
        g["rules"] = sorted({i["rule"] for i in g["items"]})
        g["vat"] = round(g["vat"], 2)
        for lang in ("el", "en"):
            g[f"subject_{lang}"], g[f"body_{lang}"] = _letter(g, co, lang)
        out.append(g)
    return sorted(out, key=lambda g: (g["days_left"] if g["days_left"] is not None else 999, -g["vat"]))


def _letter(g: dict, co: dict, lang: str) -> tuple[str, str]:
    from .recon import eur
    el = lang == "el"
    lines = []
    for i in g["items"]:
        ref = f"{i['number']} {'της' if el else 'of'} {i['date']:%d/%m/%Y}, {eur(i['total'], lang)}"
        if i["rule"] == "P02":
            lines.append(f"- {ref}: " + ("δεν το βρίσκουμε στο myDATA. Παρακαλούμε διαβιβάστε το." if el else
                                         "we cannot find it in myDATA. Please transmit it."))
        elif i["rule"] == "P03":
            b, m = i["books"], i["md"]
            lines.append(f"- {ref}: " + (f"στο myDATA φαίνεται με καθαρή αξία {eur(m['net'])} και ΦΠΑ {eur(m['vat'])}, ενώ το τιμολόγιο που έχουμε "
                                         f"γράφει {eur(b['NETAMNT'])} και {eur(b['VATAMNT'])}. Παρακαλούμε διορθώστε τη διαβίβαση ή στείλτε μας το σωστό."
                                         if el else
                                         f"myDATA shows net {eur(m['net'], 'en')} and VAT {eur(m['vat'], 'en')}, while the invoice we hold says "
                                         f"{eur(b['NETAMNT'], 'en')} and {eur(b['VATAMNT'], 'en')}. Please correct the transmission or send us the right one."))
        else:
            what = ("πιστωτικό" if el else "credit note") if i["rule"] == "P07" else ("τιμολόγιο" if el else "invoice")
            lines.append(f"- {ref}: " + (f"το βλέπουμε στο myDATA (MARK {i['md']['mark']}) αλλά δεν έχουμε λάβει το {what}. Παρακαλούμε στείλτε μας αντίγραφο."
                                         if el else
                                         f"we see it in myDATA (MARK {i['md']['mark']}) but have not received the {what}. Please send us a copy."))
    name = co["NAME"] if el else co.get("NAME_EN") or co["NAME"]
    due = ""
    if g["deadline"]:
        due = (f"\nΧρειαζόμαστε την τακτοποίηση έως {g['deadline'] - timedelta(days=3):%d/%m/%Y}, πριν από τη δήλωση ΦΠΑ της περιόδου.\n" if el else
               f"\nWe need this settled by {g['deadline'] - timedelta(days=3):%d/%m/%Y}, before the VAT return of the period.\n")
    if el:
        return (f"Παραστατικά προς τακτοποίηση στο myDATA - {name}",
                f"Καλημέρα σας,\n\nαπό τον έλεγχο των βιβλίων μας με το myDATA προκύπτουν τα παρακάτω για την εταιρεία σας (ΑΦΜ {g['afm']}):\n\n"
                + "\n".join(lines) + f"\n{due}\nΕυχαριστούμε,\nΛογιστήριο, {name}\nΑΦΜ {co['AFM']}")
    return (f"Documents to settle in myDATA - {name}",
            f"Good morning,\n\nchecking our books against myDATA we found the following for your company (tax number {g['afm']}):\n\n"
            + "\n".join(lines) + f"\n{due}\nThank you,\nAccounts office, {name}\nTax number {co['AFM']}")


# ---- entries to pass in the ERP -------------------------------------------------------------------------------------------
ENTRY_RULES = ("B01", "B07", "B06", "B03", "B04", "P01", "P07")
ACCOUNT = {"bank": ("38.03.{:02d}", "Καταθέσεις όψεως", "Sight deposits"), "charges": ("65.98.00", "Τραπεζικά έξοδα", "Bank charges"),
           "vat": ("54.00.20", "ΦΠΑ αγορών", "Input VAT"), "goods": ("24.01.00", "Αγορές πρώτων υλών", "Purchases of raw materials"),
           "services": ("64.98.00", "Λοιπά έξοδα", "Other expenses"), "unknown": ("—", "Να οριστεί", "To be chosen")}
SERVICES = {"Μεταφορές", "Ενέργεια", "Καύσιμα", "Συντήρηση", "Αναλύσεις", "Ασφάλιστρα", "Συσκευασία"}


def entries(key: str | None = None) -> list[dict]:
    """For each finding that an entry puts right, the entry: debit and credit lines that add up. The account codes follow the
    usual Greek chart; at installation they become the company's own."""
    trader = {t["TRDR"]: t for t in db.q("SELECT TRDR, CODE, NAME, SODTYPE, TRDCATEGORY FROM TRDR")}
    acc_of = {t["id"]: t["account_id"] for t in db.q("SELECT id, account_id FROM bank_txn WHERE id IN (SELECT bank_txn_id FROM finding)")}
    md = {m["id"]: m for m in db.q("SELECT * FROM mydata_doc WHERE id IN (SELECT mydata_id FROM finding)")}
    out = []
    for f in views.findings(rules=ENTRY_RULES, key=key):
        t = trader.get(f["trdr"])
        a = abs(f["amount"] or 0.0)

        def line(kind, debit=0.0, credit=0.0, n=None):
            if kind == "partner":
                code, el, en = (t["CODE"], t["NAME"], t["NAME"]) if t else ACCOUNT["unknown"]
            else:
                code, el, en = ACCOUNT[kind]
                code = code.format(n or 0)
            return dict(account=code, el=el, en=en, debit=round(debit, 2), credit=round(credit, 2))

        bank = acc_of.get(f["bank_txn_id"])
        r = f["rule"]
        if r == "B01":
            kind, lines = ("Είσπραξη", "Receipt"), [line("bank", debit=a, n=bank), line("partner", credit=a)]
        elif r == "B07":
            kind, lines = ("Πληρωμή", "Payment"), [line("partner", debit=a), line("bank", credit=a, n=bank)]
        elif r == "B06":
            kind, lines = ("Αντιλογισμός είσπραξης", "Receipt reversed"), [line("partner", debit=a), line("bank", credit=a, n=bank)]
        elif r == "B03":
            kind, lines = ("Έξοδα τράπεζας πελάτη", "Fee kept by the payer's bank"), [line("charges", debit=a), line("partner", credit=a)]
        elif r == "B04":
            kind, lines = ("Τραπεζικά έξοδα", "Bank charges"), [line("charges", debit=a), line("bank", credit=a, n=bank)]
        else:
            m = md.get(f["mydata_id"])
            if not m:
                continue
            cost = "services" if t and t["TRDCATEGORY"] in SERVICES else "goods"
            if r == "P01":
                kind = ("Τιμολόγιο αγοράς", "Purchase invoice")
                lines = [line(cost, debit=m["net"]), line("vat", debit=m["vat"]), line("partner", credit=m["total"])]
            else:
                kind = ("Πιστωτικό προμηθευτή", "Supplier credit note")
                lines = [line("partner", debit=m["total"]), line(cost, credit=m["net"]), line("vat", credit=m["vat"])]
        out.append(dict(f, kind=kind, lines=lines, complete=all(x["account"] != "—" for x in lines),
                        total=round(sum(x["debit"] for x in lines), 2)))
    return out


def entries_csv(lang: str, only_approved: bool = True) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if lang == "el" else ",")
    w.writerow(["entry", "date", "type", "account", "account_name", "debit", "credit", "reference", "text"])
    num = lambda v: "" if not v else f"{v:.2f}".replace(".", "," if lang == "el" else ".")  # noqa: E731
    for e in entries():
        if only_approved and e["status"] != "approved":
            continue
        for x in e["lines"]:
            w.writerow([e["key"], str(e["ref_date"])[:10], e["kind"][lang == "en"], x["account"], x[lang], num(x["debit"]), num(x["credit"]),
                        e["fincode"] or "", RULES[e["rule"]].el if lang == "el" else RULES[e["rule"]].en])
    return buf.getvalue()


# ---- delivery notes ----------------------------------------------------------------------------------------------------------
def deliveries(limit: int = 300) -> dict:
    rows = db.q(f"""SELECT f.FINDOC, f.FINCODE, f.TRNDATE, f.TRDR, t.NAME AS trader, f.FINDOCS, i.FINCODE AS invoice, f.ISCANCEL,
                           l.LINENUM, l.QTY1, l.PRICE, m.NAME, m.NAME_EN, m.MTRUNIT, r.qty AS received, r.received_on, md.mark,
                           (SELECT group_concat(DISTINCT x.rule) FROM finding x WHERE x.area = 'delivery' AND x.findoc IN (f.FINDOC, f.FINDOCS)) AS rules
                    FROM FINDOC f JOIN MTRLINES l ON l.FINDOC = f.FINDOC JOIN MTRL m ON m.MTRL = l.MTRL
                    LEFT JOIN TRDR t ON t.TRDR = f.TRDR LEFT JOIN FINDOC i ON i.FINDOC = f.FINDOCS
                    LEFT JOIN mydata_match mm ON mm.findoc = f.FINDOC LEFT JOIN mydata_doc md ON md.id = mm.mydata_id
                    LEFT JOIN delivery_receipt r ON r.mark = md.mark AND r.linenum = l.LINENUM
                    WHERE f.SOSOURCE = 1151 AND f.TRNDATE >= :since ORDER BY f.TRNDATE DESC, f.FINDOC DESC, l.LINENUM LIMIT {int(limit)}""",
                since=settings.receipts_from.isoformat())
    for r in rows:
        r["diff"] = None if r["received"] is None else round(r["received"] - r["QTY1"], 2)
    notes = {r["FINDOC"] for r in rows}
    return dict(rows=rows, notes=len(notes), confirmed=len({r["FINDOC"] for r in rows if r["received"] is not None}),
                differing=len({r["FINDOC"] for r in rows if r["diff"]}),
                value=round(sum(abs(r["diff"] * r["PRICE"]) for r in rows if r["diff"]), 2),
                not_invoiced=len({r["FINDOC"] for r in rows if not r["FINDOCS"] and not r["ISCANCEL"]}))


# ---- a supplier's statement against the books ---------------------------------------------------------------------------------
HEAD = {"date": ("ΗΜΕΡ", "ΗΜ/ΝΙΑ", "DATE"), "number": ("ΠΑΡΑΣΤ", "ΑΡΙΘ", "NUMBER", "DOC", "REF"), "text": ("ΑΙΤΙΟΛ", "ΠΕΡΙΓΡ", "DESCR", "TEXT"),
        "debit": ("ΧΡΕΩΣ", "DEBIT"), "credit": ("ΠΙΣΤΩΣ", "CREDIT"), "amount": ("ΠΟΣΟ", "AMOUNT"), "balance": ("ΥΠΟΛ", "BALANCE")}


class StatementError(ValueError):
    pass


def _date(s: str) -> date | None:
    s = s.strip()
    for rx, order in ((r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", (3, 2, 1)), (r"(\d{4})-(\d{1,2})-(\d{1,2})", (1, 2, 3)),
                      (r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2})$", (3, 2, 1))):
        if (m := re.match(rx, s)):
            y, mo, d = (int(m.group(i)) for i in order)
            try:
                return date(y + 2000 if y < 100 else y, mo, d)
            except ValueError:
                return None
    return None


def parse_statement(data: bytes) -> list[dict]:
    """A statement as suppliers send it from their own program, saved as CSV: a date, a document number, and either debit
    and credit columns or one amount. Greek or English headings and numbers, any of ; , or tab between the columns."""
    if len(data) > 2_000_000:
        raise StatementError("too large")
    for enc in ("utf-8-sig", "cp1253"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise StatementError("encoding")
    head = next((ln for ln in text.splitlines() if ln.strip()), "")
    sep = max(";\t,", key=head.count)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise StatementError("empty")
    col = {}
    for i, h in enumerate(rows[0]):
        for name, keys in HEAD.items():
            if name not in col and any(k in db.fold(h) for k in keys):
                col[name] = i
                break
    if "date" not in col or not ({"debit", "credit", "amount"} & set(col)):
        raise StatementError("columns")
    out = []
    for r in rows[1:]:
        get = lambda k: r[col[k]].strip() if k in col and col[k] < len(r) else ""  # noqa: E731
        when = _date(get("date"))
        if not when:
            continue
        debit, credit = (views.parse_amount(get(k)) or 0.0 for k in ("debit", "credit"))
        amount = (views.parse_amount(get("amount")) or 0.0) if "amount" in col and not (debit or credit) else debit - credit
        if abs(amount) < 0.005:
            continue  # an opening balance or a heading
        out.append(dict(date=when, number=get("number"), text=get("text"), amount=round(amount, 2)))
    if not out:
        raise StatementError("empty")
    return out


def our_side(trdr: int, since: date, until: date) -> list[dict]:
    """The supplier's account in the books as the supplier sees it: invoices raise what we owe, credit notes and payments lower it."""
    rows = []
    for d in db.q("""SELECT * FROM FINDOC WHERE TRDR = :t AND ISCANCEL = 0 AND SOSOURCE IN (1251, 1281)
                     AND TRNDATE BETWEEN :a AND :b ORDER BY TRNDATE, FINDOC""", t=trdr, a=since.isoformat(), b=until.isoformat()):
        sign = 1 if d["SOSOURCE"] == 1251 and d["FPRMS"] != "ΠΙΣ" else -1
        rows.append(dict(findoc=d["FINDOC"], code=d["FINCODE"], date=d_(d["TRNDATE"]), number=d["SUPINV"] or "", amount=round(sign * d["SUMAMNT"], 2),
                         payment=d["SOSOURCE"] == 1281))
    return rows


def compare_statement(trdr: int, theirs: list[dict]) -> dict:
    since, until = min(x["date"] for x in theirs), max(x["date"] for x in theirs)
    ours = our_side(trdr, since, until)
    free = list(ours)
    rows, matched = [], 0

    def take(pred):
        for o in free:
            if pred(o):
                free.remove(o)
                return o
        return None

    pending = []
    for t in theirs:  # same number and same amount
        n = digits(t["number"])
        o = take(lambda o: n and not o["payment"] and digits(o["number"]) == n and abs(o["amount"] - t["amount"]) < 0.01)
        if o:
            matched += 1
        else:
            pending.append(t)
    rest = []
    for t in pending:  # same number, another amount
        n = digits(t["number"])
        o = take(lambda o: n and not o["payment"] and digits(o["number"]) == n and (o["amount"] > 0) == (t["amount"] > 0))
        if o:
            rows.append(dict(what="amount", theirs=t, ours=o, diff=round(t["amount"] - o["amount"], 2)))
        else:
            rest.append(t)
    for t in rest:  # payments: the amount, within a few days
        o = take(lambda o: o["payment"] and abs(o["amount"] - t["amount"]) < 0.01 and abs((o["date"] - t["date"]).days) <= 7) if t["amount"] < 0 else None
        if o:
            matched += 1
        else:
            rows.append(dict(what="theirs", theirs=t, ours=None, diff=t["amount"]))
    for o in free:
        rows.append(dict(what="ours", theirs=None, ours=o, diff=round(-o["amount"], 2)))
    total_theirs, total_ours = round(sum(t["amount"] for t in theirs), 2), round(sum(o["amount"] for o in ours), 2)
    return dict(since=since, until=until, lines=len(theirs), matched=matched, rows=sorted(rows, key=lambda r: -abs(r["diff"])),
                theirs=total_theirs, ours=total_ours, diff=round(total_theirs - total_ours, 2))


def sample_statement(trdr: int, lang: str = "el") -> str:
    """The statement this supplier would send for the last three months: the books, with the three usual differences. An
    invoice they issued that never arrived, our last payment not yet on their side, and one amount they hold differently."""
    until = views.as_of()
    ours = our_side(trdr, until - timedelta(days=92), until)
    theirs = [dict(date=o["date"], number=o["number"] or "", amount=o["amount"], text="") for o in ours]
    pays = [i for i, o in enumerate(ours) if o["payment"]]
    invs = [i for i, o in enumerate(ours) if not o["payment"] and o["amount"] > 0]
    if pays:  # our payment they have not entered yet: the last one that still has an invoice after it
        theirs[next((i for i in reversed(pays) if invs and i < invs[-1]), pays[-1])] = None
    if invs:
        theirs[invs[len(invs) // 2]]["amount"] = round(theirs[invs[len(invs) // 2]]["amount"] + 124.0, 2)
        last = digits(theirs[invs[-1]]["number"]) or "100"
        theirs.append(dict(date=until - timedelta(days=9), number=f"ΤΔΑ-{int(last) + 3}", amount=1860.0, text=""))
    theirs = sorted([t for t in theirs if t], key=lambda t: t["date"])
    el = lang == "el"
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if el else ",")
    w.writerow(["Ημερομηνία", "Παραστατικό", "Αιτιολογία", "Χρέωση", "Πίστωση", "Υπόλοιπο"] if el else ["Date", "Document", "Description", "Debit", "Credit", "Balance"])
    num = lambda v: f"{v:.2f}".replace(".", ",") if el else f"{v:.2f}"  # noqa: E731
    bal = 0.0
    for t in theirs:
        bal += t["amount"]
        what = ("Τιμολόγιο" if el else "Invoice") if t["amount"] > 0 and t["number"] else ("Πιστωτικό" if el else "Credit note") if t["number"] else ("Είσπραξη" if el else "Receipt")
        w.writerow([f"{t['date']:%d/%m/%Y}", t["number"], what, num(t["amount"]) if t["amount"] > 0 else "", num(-t["amount"]) if t["amount"] < 0 else "", num(bal)])
    return buf.getvalue()


# ---- the accounting office: every company on one screen ------------------------------------------------------------------------
def clients() -> list[dict]:
    out = []
    for cid in db.client_ids():
        with db.client(cid), db.snapshot():
            if not db.has_data():
                continue
            k, co = views.kpis(), views.company()
            prev = closing_month()
            m = month_file(prev)
            due = [o for o in views.obligations() if o["state"] == "issue"]
            out.append(dict(id=cid, name=co["NAME"], name_en=co.get("NAME_EN") or co["NAME"], afm=co["AFM"], city=co["CITY"],
                            findings=k["findings"], high=k["findings_high"], vat_at_risk=k["vat_at_risk"], month=prev, ready=m["ready"],
                            vat_diff=m["vat"]["diff"], blocking=len(m["blocking"]), deadline=m["deadline"], days_left=m["days_left"],
                            chase=len(chase()), bank_unexplained=k["bank_unexplained"], overdue=k["overdue"],
                            next_due=due[0] if due else None, last_run=k["last_run"]))
    return out
