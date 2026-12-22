"""The work that follows a finding: what people decided about it, the month's file for the VAT return, the suppliers to
write to, the entries to pass in the ERP, the delivery notes, a supplier's statement against the books, and the
accounting office's view over all its companies. Reads through `views`; the only tables it writes are finding_state and
export_batch."""
from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import date, timedelta

from .. import db
from ..config import settings
from . import views
from .recon import EU, d_, digits, own_vat, stamp, vat_months
from .rules import RULES, owner

STATUSES = {"open": ("Ανοιχτό", "Open"), "waiting": ("Σε αναμονή", "Waiting"), "approved": ("Εγκρίθηκε", "Approved"),
            "fixed": ("Διορθώθηκε", "Fixed"), "explained": ("Εξηγήθηκε", "Explained")}
UNDECIDED = ("open", "waiting")


# ---- what people decided -----------------------------------------------------------------------------------------------
class Refused(ValueError):
    """A decision that cannot stand yet, with the reason for the person who made it."""

    def __init__(self, key: str, why: tuple[str, str]):
        super().__init__(key)
        self.key, self.why = key, why


WHY = {"none": ("Δεν υπάρχει εγγραφή για έγκριση. Επιλέξτε «Διορθώθηκε» ή «Εξηγήθηκε».", "There is no entry to approve. Choose Fixed or Explained."),
       "partner": ("Επιλέξτε πρώτα τον συναλλασσόμενο της εγγραφής.", "Choose the entry's customer or supplier first."),
       "document": ("Το παραστατικό δεν έχει παραληφθεί. Σημειώστε την παραλαβή του πριν από την έγκριση.",
                    "The document has not been received. Record its receipt before approving."),
       "exported": ("Η εγγραφή έχει ήδη εξαχθεί. Για να αλλάξει, ακυρώστε πρώτα την εξαγωγή.",
                    "The entry has already been exported. To change it, cancel the export first."),
       "trader": ("Ο συναλλασσόμενος δεν ταιριάζει σε αυτή την εγγραφή.", "This customer or supplier does not fit the entry.")}
PARTNER_OF = {"B01": 13, "B07": 12}  # entries whose customer or supplier a person may choose
DOCUMENT_OF = ("P01", "P07")  # entries that stand on a document the supplier has yet to send


def set_state(key: str, status: str, assignee: str | None, note: str | None, partner: int | None = None, received: bool | None = None) -> None:
    """Records a decision. `partner` (0 for none) and `received` stay as they are when not given. An approval that cannot be
    posted is refused, and so is a change to what an exported entry says."""
    status = status if status in STATUSES else "open"
    with db.write() as c:
        f = next(iter(views.findings(key=key)), None)
        if not f:
            raise KeyError(key)
        key = f["cause"] or key
        new_partner = f["partner"] if partner is None else partner or None
        if new_partner == f["suggested"]:
            new_partner = None
        new_received = bool(f["received"]) if received is None else bool(received)
        if f["exported"] and (new_partner, new_received) != (f["partner"], bool(f["received"])):
            raise Refused(key, WHY["exported"])
        if new_partner and new_partner != f["partner"] and db.scalar("SELECT SODTYPE FROM TRDR WHERE TRDR = :t", t=new_partner) != PARTNER_OF.get(f["rule"], -1):
            raise Refused(key, WHY["trader"])
        c.exec_driver_sql("DELETE FROM finding_state WHERE key = ?", (key,))
        assignee, note = (assignee or "").strip()[:60] or None, (note or "").strip()[:1000] or None
        if status != "open" or assignee or note or new_partner or new_received or f["exported"]:
            c.exec_driver_sql("INSERT INTO finding_state (key, status, assignee, note, updated, partner, received, exported, again) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (key, status, assignee, note, stamp().replace("T", " ")[:16], new_partner, int(new_received) or None, f["exported"],
                               f["again"] or None if status == f["status"] else None))
        if status == "approved" and not f["exported"]:
            e = next(iter(entries(key=key)), None)
            why = "none" if not e else e["wait"]
            if why and (e or f["status"] != "approved"):
                raise Refused(key, WHY[why])


def change_states(items: list[dict]) -> list[dict]:
    """Several decisions in one transaction; a field that is not given stays as it is. Returns what each finding had before,
    in the same shape, so that sending it back undoes the change."""
    before = []
    with db.write():
        for it in items:
            f = next(iter(views.findings(key=it["key"])), None)
            if not f:
                raise KeyError(it["key"])
            old = {k: f[k] or "" for k in ("status", "assignee", "note")} | {"partner": f["partner"] or 0, "received": bool(f["received"])}
            before.append(dict(old, key=it["key"]))
            new = old | {k: it[k] for k in old if it.get(k) is not None}
            set_state(it["key"], **new)
    return before


def assignees() -> list[str]:
    return [r["assignee"] for r in db.q("SELECT DISTINCT assignee FROM finding_state WHERE assignee IS NOT NULL ORDER BY 1")]


def open_counts() -> dict[str, int]:
    """What still waits for somebody: the numbers next to the menu."""
    return {"findings": len(views.findings(status="open")),
            "entries": sum(1 for e in entries() if e["ready"] and e["status"] in UNDECIDED)}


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
    rules, about = defaultdict(set), defaultdict(list)
    for f in db.q("""SELECT f.key, f.rule, f.findoc, f.mydata_id, f.vat_at_risk, coalesce(s.status, 'open') AS status
                     FROM finding f LEFT JOIN finding_state s ON s.key = coalesce(f.cause, f.key)
                     WHERE f.area IN ('sales', 'purchases', 'delivery')"""):
        for k in ("findoc", "mydata_id"):
            if f[k]:
                rules[(k, f[k])].add(f["rule"])
                about[(k, f[k])].append(f)

    def explained(findoc, mydata_id) -> bool:
        """Somebody explained the findings that carry the VAT of this document (all of them, when none does)."""
        fs = about.get(("findoc", findoc), []) + about.get(("mydata_id", mydata_id), [])
        fs = [f for f in fs if f["vat_at_risk"]] or fs
        return bool(fs) and all(f["status"] == "explained" for f in fs)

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
                         explained=explained(d["FINDOC"], m["id"] if m else None),
                         other_month=bool(m) and str(m["issue_date"])[:7] != str(d["TRNDATE"])[:7]))
    for m in md.values():
        side, v = mydata(m)
        if m["id"] in used or abs(v) < 0.005:
            continue
        who = by_afm.get(m["counter_afm"] if m["direction"] == "income" else m["issuer_afm"]) or {}
        rows.append(dict(side=side, findoc=None, code=f"{m['series']} {m['aa']}", trdr=who.get("TRDR"),
                         trader=who.get("NAME") or (m["counter_name"] if m["direction"] == "income" else m["issuer_name"]),
                         date=m["issue_date"], books=0.0, mydata=round(v, 2), rules=sorted(rules[("mydata_id", m["id"])]),
                         mark=m["mark"], other_month=False, explained=explained(None, m["id"])))
    for r in rows:
        # what the row does to the VAT payable (books less myDATA); the reverse charge has its own total
        r["effect"] = round((r["books"] - r["mydata"]) * (-1 if r["side"] == "in" else 1), 2)
        r["owner"] = owner(r["rules"][0]) if r["rules"] else "us"
    return sorted(rows, key=lambda r: -abs(r["effect"]))


def unexplained(month: str, rows: list[dict] | None = None) -> tuple[float, float]:
    """What is left of the month's VAT difference, and of the reverse charge, once the explained documents are set aside.
    Explaining the month's own finding (V01) accepts the whole difference."""
    if db.scalar("SELECT status FROM finding_state WHERE key = :k", k=f"V01-{month.replace('-', '')}") == "explained":
        return 0.0, 0.0
    left = [r for r in (explain(month) if rows is None else rows) if not r["explained"]]
    return (round(sum(r["effect"] for r in left if r["side"] != "rc"), 2), round(sum(r["effect"] for r in left if r["side"] == "rc"), 2))


# ---- the VAT return form ---------------------------------------------------------------------------------------------------
OUTPUT_CODES = {13.0: ("301", "331"), 6.0: ("302", "332"), 24.0: ("303", "333")}  # form 050 ΦΠΑ, 2024 edition, mainland rates


def vat_forms() -> dict[str, dict]:
    """The amounts of the periodic return (Φ2) per month, by the code of the form, from the books. Intra-EU purchases count on
    both sides. The credit carried over starts at zero in the first month of the data."""
    lines = db.q("""SELECT strftime('%Y-%m', f.TRNDATE) AS month, f.FINDOC, f.SOSOURCE, f.FPRMS, t.COUNTRY, l.VATPRC, i.VATPRC AS item_rate,
                           round(sum(l.LINEVAL), 2) AS net, round(sum(l.VATAMNT), 2) AS vat, round(sum(l.LINEVAL * i.VATPRC / 100), 2) AS own
                    FROM FINDOC f JOIN MTRLINES l ON l.FINDOC = f.FINDOC JOIN MTRL i ON i.MTRL = l.MTRL JOIN TRDR t ON t.TRDR = f.TRDR
                    WHERE f.SOSOURCE IN (1351, 1251) AND f.ISCANCEL = 0 GROUP BY f.FINDOC, l.VATPRC, i.VATPRC ORDER BY 1""")
    out: dict[str, dict] = {}
    for r in lines:
        c = out.setdefault(r["month"], defaultdict(float))
        sign = -1 if r["FPRMS"] in ("ΠΤΕ", "ΠΙΣ") else 1
        net, vat, home = sign * r["net"], sign * r["vat"], r["COUNTRY"] == "GR"
        if r["SOSOURCE"] == 1351 and not home:
            c["342" if r["COUNTRY"] in EU else "348"] += net
        elif r["SOSOURCE"] == 1351 and r["VATPRC"]:
            base, tax = OUTPUT_CODES[r["VATPRC"]]
            c[base] += net
            c[tax] += vat
        elif r["SOSOURCE"] == 1251 and not home:
            base, tax = OUTPUT_CODES[r["item_rate"]]
            for code, v in ((base, net), (tax, sign * r["own"]), ("364", net), ("384", sign * r["own"])):
                c[code] += v
        elif r["SOSOURCE"] == 1251 and r["VATPRC"]:
            c["361"] += net
            c["381"] += vat
    credit = 0.0
    for month in sorted(out):
        c = defaultdict(float, {k: round(v, 2) for k, v in out[month].items()})
        c["307"], c["337"] = (round(sum(c[x[i]] for x in OUTPUT_CODES.values()), 2) for i in (0, 1))
        c["367"], c["387"] = round(c["361"] + c["364"], 2), round(c["381"] + c["384"], 2)
        c["430"] = c["387"]
        balance = round(c["337"] - c["430"], 2)
        c["470"], c["480"], c["401"] = max(0.0, -balance), max(0.0, balance), credit
        c["511"] = round(max(0.0, balance - credit), 2)
        c["502"] = credit = round(max(0.0, credit - balance), 2)
        out[month] = c
    return out


def month_file(month: str) -> dict:
    zero = dict(month=month, out_books=0.0, in_books=0.0, rc_books=0.0, out_md=0.0, in_md=0.0, rc_md=0.0, payable_books=0.0,
                payable_md=0.0, diff=0.0, rc_diff=0.0)
    v = next((r for r in vat_months() if r["month"] == month), zero)
    rows = explain(month)
    fs = views.findings(month=month)
    blocking = [f for f in fs if f["area"] in ("sales", "purchases", "delivery") and f["severity"] != "low" and f["status"] != "explained"]
    deadline = vat_deadline(month)
    left, rc_left = unexplained(month, rows)
    forms = vat_forms()
    return dict(month=month, vat=v, left=left, rc_left=rc_left, form=forms.get(month), form_from=min(forms, default=month), rows=[r for r in rows if r["side"] != "rc"], rc_rows=[r for r in rows if r["side"] == "rc"],
                findings=fs, blocking=blocking, deadline=deadline, days_left=(deadline - views.as_of()).days,
                ready=abs(left) <= 1 and abs(rc_left) <= 1 and not blocking,
                closed=sum(1 for f in fs if f["status"] not in UNDECIDED), steps=_close_steps(month, left, rc_left, fs, blocking))


def _close_steps(month: str, left: float, rc_left: float, fs: list[dict], blocking: list[dict]) -> list[dict]:
    """The month's checklist. The steps marked `must` are exactly the conditions of `ready`; the others are worth closing
    but do not change the VAT return."""
    def count(area):
        return sum(1 for f in blocking if f["area"] == area)

    def waiting(*areas):
        return sum(1 for f in fs if f["area"] in areas and f["status"] in UNDECIDED)

    keys = {f["key"] for f in fs}
    to_approve = sum(1 for e in entries() if e["key"] in keys and not e["exported"] and e["status"] in UNDECIDED)
    steps = [dict(key=a, left=count(a), must=True, link=f"/findings?area={a}&month={month}") for a in ("sales", "purchases", "delivery")]
    steps += [dict(key="vat", amount=left, left=int(abs(left) > 1), must=True, link="#difference"),
              dict(key="rc", amount=rc_left, left=int(abs(rc_left) > 1), must=True, link="#reverse-charge"),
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
        if not t or f["status"] in ("fixed", "explained") or (f["rule"] in DOCUMENT_OF and f["received"]):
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
        g["ask_by"], g["late"] = _ask_by(g)
        g["vat"] = round(g["vat"], 2)
        for lang in ("el", "en"):
            g[f"subject_{lang}"], g[f"body_{lang}"] = _letter(g, co, lang)
        out.append(g)
    return sorted(out, key=lambda g: (g["days_left"] if g["days_left"] is not None else 999, -g["vat"]))


def _ask_by(g: dict) -> tuple[date, bool]:
    """The date to ask for, always ahead of today: three days before the next return these documents go into, or a week from
    now when that is too near or gone. And whether some of them belong to a return that has been filed."""
    today = views.as_of()
    ahead = [i["deadline"] for i in g["items"] if i["deadline"] >= today]
    by = min(ahead) - timedelta(days=3) if ahead else views._next_working(today + timedelta(days=7))
    if by <= today:
        by = max(min(ahead), today + timedelta(days=1))
    return by, len(ahead) < len(g["items"])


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
    by = f"{g['ask_by']:%d/%m/%Y}"
    if g["late"]:
        due = (f"\nΗ προθεσμία της δήλωσης ΦΠΑ έχει περάσει για παραστατικά της λίστας. Παρακαλούμε για την τακτοποίηση έως {by}, ώστε να "
               "προχωρήσουμε στην τροποποιητική δήλωση.\n" if el else
               f"\nThe VAT return deadline has passed for documents on this list. Please settle them by {by}, so that we can file the amending return.\n")
    else:
        due = (f"\nΧρειαζόμαστε την τακτοποίηση έως {by}, πριν από τη δήλωση ΦΠΑ της περιόδου.\n" if el else
               f"\nWe need this settled by {by}, before the VAT return of the period.\n")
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
           "vat": ("54.00.20.{:02d}", "ΦΠΑ εισροών {}%", "Input VAT {}%"), "unknown": ("—", "Να οριστεί", "To be chosen")}
# where a supplier's invoice goes, by the supplier's category; a category that is not here is merchandise
COST = {"": ("20.01.00", "Αγορές εμπορευμάτων", "Purchases of merchandise"),
        "Πρώτες ύλες": ("24.01.00", "Αγορές πρώτων υλών", "Purchases of raw materials"),
        "Συσκευασία": ("24.02.00", "Αγορές υλικών συσκευασίας", "Purchases of packaging materials"),
        "Μεταφορές": ("64.00.00", "Έξοδα μεταφορών", "Transport"), "Ενέργεια": ("62.00.00", "Ηλεκτρικό ρεύμα", "Electricity"),
        "Καύσιμα": ("64.08.00", "Καύσιμα και λιπαντικά", "Fuel and lubricants"), "Συντήρηση": ("62.07.00", "Επισκευές και συντηρήσεις", "Repairs and maintenance"),
        "Ποιοτικός έλεγχος": ("61.98.00", "Αμοιβές τρίτων, ποιοτικός έλεγχος", "Third-party fees, quality control"), "Ασφάλιστρα": ("62.05.00", "Ασφάλιστρα", "Insurance")}
RATES = (6, 13, 24)


def _rate(net: float, vat: float) -> int | None:
    """The one VAT rate of a document, or none when it mixes rates."""
    return next((r for r in RATES if abs(net * r / 100 - vat) <= 0.05), None)


def entries(key: str | None = None) -> list[dict]:
    """For each finding that an entry puts right, the entry: debit and credit lines that add up. The account codes follow the
    usual Greek chart; at installation they become the company's own. `wait` says what an entry lacks before it can be
    approved: the partner, or the document it stands on."""
    trader = {t["TRDR"]: t for t in db.q("SELECT TRDR, CODE, NAME, SODTYPE, TRDCATEGORY, AFM FROM TRDR")}
    txn = {t["id"]: t for t in db.q("SELECT id, account_id, bank_ref FROM bank_txn WHERE id IN (SELECT bank_txn_id FROM finding)")}
    md = {m["id"]: m for m in db.q("SELECT * FROM mydata_doc WHERE id IN (SELECT mydata_id FROM finding)")}
    out = []
    for f in views.findings(rules=ENTRY_RULES, key=key):
        t = trader.get(f["trdr"])
        a = abs(f["amount"] or 0.0)
        row = txn.get(f["bank_txn_id"]) or {}
        bank = row.get("account_id")

        def line(kind, debit=0.0, credit=0.0, n=None):
            rate = None
            if kind == "partner":
                code, el, en = (t["CODE"], t["NAME"], t["NAME"]) if t else ACCOUNT["unknown"]
            elif kind == "cost":
                code, el, en = COST.get(t["TRDCATEGORY"] if t else "", COST[""])
            elif kind == "vat" and n is None:
                code, el, en = "54.00.20", "ΦΠΑ εισροών, περισσότεροι συντελεστές", "Input VAT, several rates"
            else:
                code, el, en = (x.format(n or 0) for x in ACCOUNT[kind])
                rate = n if kind == "vat" else None
            return dict(account=code, el=el, en=en, debit=round(debit, 2), credit=round(credit, 2), rate=rate)

        r, m = f["rule"], None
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
            rate = _rate(m["net"], m["vat"])
            if r == "P01":
                kind = ("Τιμολόγιο αγοράς", "Purchase invoice")
                lines = [line("cost", debit=m["net"]), line("vat", debit=m["vat"], n=rate), line("partner", credit=m["total"])]
            else:
                kind = ("Πιστωτικό προμηθευτή", "Supplier credit note")
                lines = [line("partner", debit=m["total"]), line("cost", credit=m["net"]), line("vat", credit=m["vat"], n=rate)]
            lines = [x for x in lines if x["debit"] or x["credit"]]
        complete = all(x["account"] != "—" for x in lines)
        wait = "partner" if not complete else "document" if r in DOCUMENT_OF and not f["received"] else None
        out.append(dict(f, kind=kind, lines=lines, complete=complete, wait=wait, ready=not wait and not f["exported"],
                        total=round(sum(x["debit"] for x in lines), 2), number=f"{m['series']}-{m['aa']}" if m else None, mark=m["mark"] if m else None,
                        afm=t["AFM"] if t else None, bank_ref=row.get("bank_ref"), can_choose=PARTNER_OF.get(r), needs_document=r in DOCUMENT_OF))
    return out


def partners(sodtype: int) -> list[dict]:
    return db.q("SELECT TRDR, CODE, NAME, AFM FROM TRDR WHERE SODTYPE = :s AND ISACTIVE = 1 ORDER BY NAME", s=sodtype)


def _csv_lines(e: dict) -> list[dict]:
    """An entry as the export keeps it: everything the file needs, so that the file can be made again after the books change."""
    return [dict(entry=e["key"], date=str(e["ref_date"])[:10], kind=e["kind"], account=x["account"], name=[x["el"], x["en"]], debit=x["debit"],
                 credit=x["credit"], reference=e["number"] or e["fincode"] or e["bank_ref"] or "", mark=e["mark"] or "", tax_number=e["afm"] or "",
                 vat_rate=x["rate"] or "", text=[RULES[e["rule"]].el, RULES[e["rule"]].en]) for x in e["lines"]]


def entries_csv(lang: str, only_approved: bool = True, batch: str | None = None) -> str:
    """The approved entries that have not gone out yet, all proposed ones, or the file of an earlier export exactly as it was."""
    if batch:
        content = db.scalar("SELECT content FROM export_batch WHERE id = :b", b=batch)
        if content is None:
            raise KeyError(batch)
        lines = json.loads(content)
    else:
        lines = [x for e in entries() if not only_approved or (e["status"] == "approved" and e["ready"]) for x in _csv_lines(e)]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if lang == "el" else ",")
    w.writerow(["entry", "date", "type", "account", "account_name", "debit", "credit", "reference", "mark", "tax_number", "vat_rate", "text"])
    num = lambda v: "" if not v else f"{v:.2f}".replace(".", "," if lang == "el" else ".")  # noqa: E731
    i = int(lang == "en")
    for x in lines:
        w.writerow([x["entry"], x["date"], x["kind"][i], x["account"], x["name"][i], num(x["debit"]), num(x["credit"]), x["reference"], x["mark"],
                    x["tax_number"], x["vat_rate"], x["text"][i]])
    return buf.getvalue()


def export() -> str | None:
    """Closes the approved entries into one file and marks them, so that no entry goes to the ERP twice. None: nothing to export."""
    with db.write() as c:
        es = [e for e in entries() if e["status"] == "approved" and e["ready"]]
        if not es:
            return None
        batch = base = re.sub(r"\D", "", stamp())
        n = 1
        while db.scalar("SELECT 1 FROM export_batch WHERE id = :b", b=batch):
            n += 1
            batch = f"{base}-{n}"
        c.exec_driver_sql("INSERT INTO export_batch (id, entries, content) VALUES (?, ?, ?)",
                          (batch, len(es), json.dumps([x for e in es for x in _csv_lines(e)], ensure_ascii=False)))
        for e in es:
            c.exec_driver_sql("UPDATE finding_state SET exported = ? WHERE key = ?", (batch, e["key"]))
    return batch


def cancel_export(batch: str) -> int:
    """For a file that never reached the ERP: its entries are approved and waiting again."""
    with db.write() as c:
        c.exec_driver_sql("UPDATE finding_state SET exported = NULL WHERE exported = ?", (batch,))
        return c.exec_driver_sql("DELETE FROM export_batch WHERE id = ?", (batch,)).rowcount


def exports() -> list[dict]:
    rows = db.q("SELECT id, entries, content FROM export_batch ORDER BY id DESC")
    return [dict(id=r["id"], entries=r["entries"], date=f"{r['id'][:4]}-{r['id'][4:6]}-{r['id'][6:8]}", time=f"{r['id'][8:10]}:{r['id'][10:12]}",
                 total=round(sum(x["debit"] for x in json.loads(r["content"])), 2)) for r in rows]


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
                            vat_diff=m["left"], blocking=len(m["blocking"]), deadline=m["deadline"], days_left=m["days_left"],
                            chase=len(chase()), bank_unexplained=k["bank_unexplained"], overdue=k["overdue"],
                            next_due=due[0] if due else None, last_run=k["last_run"]))
    return out
