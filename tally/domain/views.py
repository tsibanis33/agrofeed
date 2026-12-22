"""Read-side: every list and figure the pages, the API and the assistant server show. One function per question,
plain dicts out. Nothing here writes."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta

from .. import db
from ..config import settings
from .recon import d_, eur, vat_months, vat_words
from .rules import AREAS, RULES

KIND = {1351: "sale", 1151: "delivery", 1251: "purchase", 1381: "receipt", 1281: "payment", 1412: "ledger"}
KIND_LABEL = {"sale": ("Πώληση", "Sale"), "delivery": ("Δελτίο αποστολής", "Delivery note"), "purchase": ("Αγορά", "Purchase"),
              "receipt": ("Είσπραξη", "Receipt"), "payment": ("Πληρωμή", "Payment"), "ledger": ("Λογιστική εγγραφή", "Ledger entry")}

OPEN_SQL = """round(f.SUMAMNT - coalesce((SELECT sum(AMOUNT) FROM TRDTRNMATCH m WHERE m.INVDOC = f.FINDOC), 0), 2)"""


def as_of() -> date:
    return settings.as_of


def _like(q: str) -> str:
    """The search box as a LIKE pattern: capitals without accents, and % and _ taken literally."""
    return "%" + re.sub(r"([\\%_])", r"\\\1", db.fold(q.strip())) + "%"


def _any_like(*cols: str) -> str:
    return "(" + " OR ".join(f"fold({c}) LIKE :q ESCAPE '\\'" for c in cols) + ")"


def parse_amount(q: str) -> float | None:
    """An amount as people type it, Greek or English: 1.840,00, 1,840.00, 1840. None when it is not a number."""
    s = re.sub(r"[\s€]", "", q)
    if not re.fullmatch(r"-?\d[\d.,]*", s):
        return None
    m = re.fullmatch(r"(-?[\d.,]*?)(?:[.,](\d{1,2}))?", s)
    return float(re.sub(r"[.,]", "", m.group(1)) + "." + (m.group(2) or "0"))


# ---- findings ----------------------------------------------------------------------------------------------------------
def findings(area: str | None = None, rule: str | None = None, trdr: int | None = None, findoc: int | None = None,
             bank_txn_id: int | None = None, limit: int | None = None, month: str | None = None, key: str | None = None,
             rules: tuple[str, ...] = (), status: str | None = None) -> list[dict]:
    where, p = ["1=1"], {}
    if key:
        where.append("f.key = :key")
        p["key"] = key
    if rules:
        where.append("f.rule IN (" + ", ".join(f"'{r}'" for r in rules if r in RULES) + ")")
    if month:
        where.append("strftime('%Y-%m', f.ref_date) = :month")
        p["month"] = month
    if status:
        where.append("coalesce(s.status, 'open') = :status")
        p["status"] = status
    for k, v in (("area", area), ("rule", rule), ("trdr", trdr), ("findoc", findoc), ("bank_txn_id", bank_txn_id)):
        if v:
            where.append(f"{'coalesce(s.partner, f.trdr)' if k == 'trdr' else 'f.' + k} = :{k}")
            p[k] = v
    if not (key or findoc or bank_txn_id):  # in a list, one line for one cause
        where.append("f.cause IS NULL")
    sql = f"""SELECT f.*, t.NAME AS trader, t.CODE AS trader_code, d.FINCODE AS fincode,
                     coalesce(s.status, 'open') AS status, s.assignee, s.note, s.updated, s.partner, coalesce(s.received, 0) AS received, s.exported,
                     coalesce(s.again, 0) AS again
              FROM finding f LEFT JOIN finding_state s ON s.key = coalesce(f.cause, f.key)
              LEFT JOIN TRDR t ON t.TRDR = coalesce(s.partner, f.trdr) LEFT JOIN FINDOC d ON d.FINDOC = f.findoc
              WHERE {' AND '.join(where)}
              ORDER BY CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, f.ref_date DESC, f.id"""
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = db.q(sql, **p)
    for r in rows:
        r["suggested"], r["trdr"] = r["trdr"], r["partner"] or r["trdr"]
    return rows


def shows_in(key: str) -> list[dict]:
    """The documents a mistake made once shows on."""
    return db.q("""SELECT d.FINDOC, d.FINCODE, d.SUPINV, d.TRNDATE, d.SUMAMNT FROM finding f JOIN FINDOC d ON d.FINDOC = f.findoc
                   WHERE f.cause = :k ORDER BY d.TRNDATE DESC, d.FINDOC DESC""", k=key)


def finding_summary() -> list[dict]:
    rows = db.q("""SELECT area, rule, severity, count(*) AS n, round(sum(coalesce(abs(amount), 0)), 2) AS amount,
                          round(sum(vat_at_risk), 2) AS vat FROM finding WHERE cause IS NULL GROUP BY area, rule, severity""")
    for r in rows:
        r["el"], r["en"] = RULES[r["rule"]].el, RULES[r["rule"]].en
    order = list(RULES)
    return sorted(rows, key=lambda r: order.index(r["rule"]))


def by_area() -> dict[str, dict]:
    out = {a: dict(n=0, high=0, amount=0.0, vat=0.0, el=l[0], en=l[1]) for a, l in AREAS.items()}
    for r in finding_summary():
        a = out[r["area"]]
        a["n"] += r["n"]
        a["high"] += r["n"] if r["severity"] == "high" else 0
        a["amount"] += r["amount"]
        a["vat"] += r["vat"]
    return out


# ---- headline figures ----------------------------------------------------------------------------------------------------
def company() -> dict:
    return db.one("SELECT * FROM COMPANY") or dict(NAME=settings.company_name, NAME_EN=settings.company_name_en, AFM=settings.company_afm,
                                                    CITY=settings.company_city)


def kpis() -> dict:
    ao = as_of()
    k = {}
    k["as_of"] = ao
    k["year"] = ao.year
    ytd = f"{ao.year}-01-01"
    k["sales_ytd"] = db.scalar("""SELECT round(sum(CASE WHEN FPRMS='ΠΤΕ' THEN -NETAMNT ELSE NETAMNT END), 2) FROM FINDOC
                                  WHERE SOSOURCE=1351 AND ISCANCEL=0 AND TRNDATE >= :y""", y=ytd) or 0
    k["purchases_ytd"] = db.scalar("""SELECT round(sum(CASE WHEN FPRMS='ΠΙΣ' THEN -NETAMNT ELSE NETAMNT END), 2) FROM FINDOC
                                      WHERE SOSOURCE=1251 AND ISCANCEL=0 AND TRNDATE >= :y""", y=ytd) or 0
    k["docs_ytd"] = db.scalar("SELECT count(*) FROM FINDOC WHERE SOSOURCE IN (1351,1251,1151) AND TRNDATE >= :y", y=ytd)
    k["docs_all"] = db.scalar("SELECT count(*) FROM FINDOC WHERE SOSOURCE IN (1351,1251,1151)")
    k["mydata_docs"] = db.scalar("SELECT count(*) FROM mydata_doc")
    k["mydata_matched"] = db.scalar("SELECT count(*) FROM mydata_match")
    k["bank_lines"] = db.scalar("SELECT count(*) FROM bank_txn")
    k["bank_matched"] = db.scalar("SELECT count(DISTINCT bank_txn_id) FROM bank_match")
    k["bank_open"] = k["bank_lines"] - k["bank_matched"]
    k["findings"] = db.scalar("SELECT count(*) FROM finding WHERE cause IS NULL")
    k["findings_high"] = db.scalar("SELECT count(*) FROM finding WHERE severity='high' AND cause IS NULL")
    k["vat_at_risk"] = db.scalar("SELECT round(sum(vat_at_risk), 2) FROM finding WHERE area IN ('sales','purchases')") or 0
    for a in ("sales", "purchases"):
        k[f"vat_at_risk_{a}"] = db.scalar("SELECT round(sum(vat_at_risk), 2) FROM finding WHERE area = :a", a=a) or 0
    k["bank_unexplained"] = db.scalar("SELECT round(sum(abs(amount)), 2) FROM finding WHERE area='bank'") or 0
    rec = receivables()
    k["receivables"] = round(sum(r["balance"] for r in rec), 2)
    k["overdue"] = round(sum(r["overdue"] for r in rec), 2)
    k["overdue_90"] = round(sum(r["b90"] for r in rec), 2)
    for b in ("current", "b30", "b60"):  # the parts of the total, shown next to it
        k[f"receivables_{b}"] = round(sum(r[b] for r in rec), 2)
    k["over_limit"] = sum(1 for r in rec if r["limit"] and r["balance"] > r["limit"])
    pay = payables()
    k["payables"] = round(sum(r["balance"] for r in pay), 2)
    k["payables_overdue"] = round(sum(r["overdue"] for r in pay), 2)
    k["due_14"] = round(sum(r["due_14"] for r in pay), 2)
    k["cheques_portfolio"] = db.scalar("""SELECT round(sum(SUMAMNT), 2) FROM FINDOC
                                          WHERE CHEQUENO IS NOT NULL AND ISCANCEL = 0 AND CHEQUEDUE > :d""",
                                       d=ao.isoformat()) or 0
    k["cash"] = round(sum(a["balance"] for a in bank_accounts()), 2)
    k["last_run"] = db.one("SELECT * FROM run_log ORDER BY id DESC LIMIT 1")
    return k


# ---- documents ------------------------------------------------------------------------------------------------------------
def documents(kind: str, q: str | None = None, status: str | None = None, month: str | None = None, trdr: int | None = None,
              limit: int = 400) -> list[dict]:
    src = {"sales": (1351, 1151), "purchases": (1251,), "money": (1381, 1281, 1412)}[kind]
    where = [f"f.SOSOURCE IN ({','.join(map(str, src))})"]
    p: dict = {}
    if q:
        cond = _any_like("f.FINCODE", "t.NAME", "f.SUPINV", "f.MYDATA_MARK", "t.AFM")
        p["q"] = _like(q)
        if (number := re.fullmatch(r"\s*([^\W\d]+)[\s\-./]+(\d+)\s*", q)):  # "ΤΔΑ 1387" for ΤΔΑ-1387
            cond = f"({cond} OR fold(f.SUPINV) = :number)"
            p["number"] = db.fold(f"{number[1]}-{number[2]}")
        where.append(cond)
    if month:
        where.append("strftime('%Y-%m', f.TRNDATE) = :m")
        p["m"] = month
    if trdr:
        where.append("f.TRDR = :trdr")
        p["trdr"] = trdr
    if status == "issues":
        where.append("EXISTS (SELECT 1 FROM finding x WHERE x.findoc = f.FINDOC)")
    elif status == "nomark":
        where.append("NOT EXISTS (SELECT 1 FROM mydata_match mm WHERE mm.findoc = f.FINDOC) AND f.ISCANCEL = 0")
    elif status == "open":
        where.append(f"f.SOSOURCE IN (1351, 1251) AND f.FPRMS NOT IN ('ΠΤΕ','ΠΙΣ') AND f.ISCANCEL = 0 AND {OPEN_SQL} > 0.005")
    rows = db.q(f"""SELECT f.*, t.NAME AS trader, t.CODE AS trader_code, t.AFM AS afm, t.COUNTRY AS country,
                           (SELECT md.mark FROM mydata_match mm JOIN mydata_doc md ON md.id = mm.mydata_id WHERE mm.findoc = f.FINDOC) AS md_mark,
                           (SELECT group_concat(DISTINCT x.rule) FROM finding x WHERE x.findoc = f.FINDOC) AS rules,
                           CASE WHEN f.SOSOURCE IN (1351, 1251) AND f.FPRMS NOT IN ('ΠΤΕ','ΠΙΣ') THEN {OPEN_SQL} END AS open,
                           (SELECT count(*) FROM bank_match b WHERE b.findoc = f.FINDOC) AS bank_n
                    FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR
                    WHERE {' AND '.join(where)} ORDER BY f.TRNDATE DESC, f.FINDOC DESC LIMIT {int(limit)}""", **p)
    return rows


def doc_counts(kind: str) -> dict:
    src = {"sales": "1351,1151", "purchases": "1251"}[kind]
    r = db.one(f"""SELECT count(*) AS n,
                          sum(CASE WHEN EXISTS (SELECT 1 FROM finding x WHERE x.findoc = f.FINDOC) THEN 1 ELSE 0 END) AS issues,
                          sum(CASE WHEN NOT EXISTS (SELECT 1 FROM mydata_match mm WHERE mm.findoc = f.FINDOC) AND f.ISCANCEL = 0 THEN 1 ELSE 0 END) AS nomark,
                          sum(CASE WHEN f.SOSOURCE IN (1351,1251) AND f.FPRMS NOT IN ('ΠΤΕ','ΠΙΣ') AND f.ISCANCEL = 0 AND {OPEN_SQL} > 0.005 THEN 1 ELSE 0 END) AS open
                   FROM FINDOC f WHERE f.SOSOURCE IN ({src})""")
    return r or {}


def document(findoc: int) -> dict | None:
    d = db.one("""SELECT f.*, t.NAME AS trader, t.CODE AS trader_code, t.AFM AS afm, t.COUNTRY AS country, t.IBAN AS trader_iban,
                         r.FINCODE AS related_code
                  FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR LEFT JOIN FINDOC r ON r.FINDOC = f.FINDOCS
                  WHERE f.FINDOC = :id""", id=findoc)
    if not d:
        return None
    d["kind"] = KIND[d["SOSOURCE"]]
    d["lines"] = db.q("""SELECT l.*, m.CODE, m.NAME, m.NAME_EN, m.MTRUNIT FROM MTRLINES l JOIN MTRL m ON m.MTRL = l.MTRL
                         WHERE l.FINDOC = :id ORDER BY l.LINENUM""", id=findoc)
    d["mydata"] = db.one("""SELECT md.*, mm.how FROM mydata_match mm JOIN mydata_doc md ON md.id = mm.mydata_id WHERE mm.findoc = :id""",
                         id=findoc)
    d["settled_by"] = db.q("""SELECT m.AMOUNT, p.FINDOC, p.FINCODE, p.TRNDATE, p.PAYMODE, p.SOSOURCE FROM TRDTRNMATCH m
                              JOIN FINDOC p ON p.FINDOC = m.PAYDOC WHERE m.INVDOC = :id ORDER BY p.TRNDATE""", id=findoc)
    d["settles"] = db.q("""SELECT m.AMOUNT, i.FINDOC, i.FINCODE, i.TRNDATE, i.SUMAMNT FROM TRDTRNMATCH m
                           JOIN FINDOC i ON i.FINDOC = m.INVDOC WHERE m.PAYDOC = :id ORDER BY i.TRNDATE""", id=findoc)
    d["notes"] = db.q("SELECT FINDOC, FINCODE, TRNDATE, SUMAMNT, MYDATA_MARK FROM FINDOC WHERE SOSOURCE = 1151 AND FINDOCS = :id", id=findoc)
    d["bank"] = db.q("""SELECT t.*, b.how, b.diff, a.name AS account FROM bank_match b JOIN bank_txn t ON t.id = b.bank_txn_id
                        JOIN bank_account a ON a.id = t.account_id WHERE b.findoc = :id ORDER BY t.booked_on""", id=findoc)
    d["findings"] = findings(findoc=findoc)
    d["open"] = round(d["SUMAMNT"] - sum(x["AMOUNT"] for x in d["settled_by"]), 2) if d["SOSOURCE"] in (1351, 1251) else None
    return d


# ---- traders -------------------------------------------------------------------------------------------------------------
def receivables() -> list[dict]:
    ao = as_of()
    rows = db.q(f"""SELECT f.TRDR, f.FINDOC, f.DUEDATE, f.TRNDATE, {OPEN_SQL} AS open FROM FINDOC f
                    WHERE f.SOSOURCE = 1351 AND f.FPRMS <> 'ΠΤΕ' AND f.ISCANCEL = 0""")
    cust = {t["TRDR"]: t for t in db.q("SELECT * FROM TRDR WHERE SODTYPE = 13")}
    agg: dict[int, dict] = {}
    for r in rows:
        if r["open"] <= 0.005:
            continue
        t = cust[r["TRDR"]]
        a = agg.setdefault(r["TRDR"], dict(trdr=r["TRDR"], code=t["CODE"], name=t["NAME"], category=t["TRDCATEGORY"], terms=t["PAYMENTDAYS"],
                                           limit=t["CRDLIMIT"], paymode=t["PAYMODE"], balance=0.0, current=0.0, overdue=0.0, b30=0.0,
                                           b60=0.0, b90=0.0, invoices=0, oldest_due=None))
        late = (ao - d_(r["DUEDATE"])).days
        a["balance"] += r["open"]
        a["invoices"] += 1
        if late <= 0:
            a["current"] += r["open"]
        else:
            a["overdue"] += r["open"]
            a["b30" if late <= 30 else "b60" if late <= 60 else "b90"] += r["open"]
            a["oldest_due"] = min(a["oldest_due"] or d_(r["DUEDATE"]), d_(r["DUEDATE"]))
    cheques = {r["TRDR"]: r["s"] for r in db.q("""SELECT TRDR, round(sum(SUMAMNT), 2) AS s FROM FINDOC
                                                   WHERE CHEQUENO IS NOT NULL AND ISCANCEL = 0 AND CHEQUEDUE > :d GROUP BY TRDR""", d=ao.isoformat())}
    out = []
    for a in agg.values():
        for k in ("balance", "current", "overdue", "b30", "b60", "b90"):
            a[k] = round(a[k], 2)
        a["cheques"] = cheques.get(a["trdr"], 0.0)
        a["days_late"] = (ao - a["oldest_due"]).days if a["oldest_due"] else 0
        out.append(a)
    return sorted(out, key=lambda a: -a["overdue"])


def payables() -> list[dict]:
    ao = as_of()
    rows = db.q(f"""SELECT f.TRDR, f.FINDOC, f.FINCODE, f.SUPINV, f.DUEDATE, {OPEN_SQL} AS open FROM FINDOC f
                    WHERE f.SOSOURCE = 1251 AND f.FPRMS <> 'ΠΙΣ' AND f.ISCANCEL = 0""")
    sup = {t["TRDR"]: t for t in db.q("SELECT * FROM TRDR WHERE SODTYPE = 12")}
    agg: dict[int, dict] = {}
    for r in rows:
        if r["open"] <= 0.005:
            continue
        t = sup[r["TRDR"]]
        a = agg.setdefault(r["TRDR"], dict(trdr=r["TRDR"], code=t["CODE"], name=t["NAME"], category=t["TRDCATEGORY"], country=t["COUNTRY"],
                                           balance=0.0, overdue=0.0, due_7=0.0, due_8_14=0.0, due_14=0.0, due_30=0.0, later=0.0, invoices=0, next_due=None))
        days = (d_(r["DUEDATE"]) - ao).days
        a["balance"] += r["open"]
        a["invoices"] += 1
        if days < 0:
            a["overdue"] += r["open"]
        if 0 <= days <= 7:
            a["due_7"] += r["open"]
        if 7 < days <= 14:
            a["due_8_14"] += r["open"]
        if days <= 14:  # everything to pay by then, what is already late included
            a["due_14"] += r["open"]
        if 14 < days <= 30:
            a["due_30"] += r["open"]
        if days > 30:
            a["later"] += r["open"]
        if days >= 0:
            a["next_due"] = min(a["next_due"] or d_(r["DUEDATE"]), d_(r["DUEDATE"]))
    for a in agg.values():
        for k in ("balance", "overdue", "due_7", "due_8_14", "due_14", "due_30", "later"):
            a[k] = round(a[k], 2)
    return sorted(agg.values(), key=lambda a: -a["due_14"])


def partner(trdr: int) -> dict | None:
    t = db.one("SELECT * FROM TRDR WHERE TRDR = :id", id=trdr)
    if not t:
        return None
    customer = t["SODTYPE"] == 13
    t["role"] = "customer" if customer else "supplier"
    t["docs"] = db.q(f"""SELECT f.*, CASE WHEN f.SOSOURCE IN (1351,1251) AND f.FPRMS NOT IN ('ΠΤΕ','ΠΙΣ') THEN {OPEN_SQL} END AS open,
                                (SELECT group_concat(DISTINCT x.rule) FROM finding x WHERE x.findoc = f.FINDOC) AS rules
                         FROM FINDOC f WHERE f.TRDR = :id ORDER BY f.TRNDATE DESC, f.FINDOC DESC""", id=trdr)
    for d in t["docs"]:
        d["kind"] = KIND[d["SOSOURCE"]]
    ytd = f"{as_of().year}-01-01"
    inv = [d for d in t["docs"] if d["SOSOURCE"] in (1351, 1251) and not d["ISCANCEL"]]
    t["credits_ytd"] = round(sum(d["NETAMNT"] for d in inv if d["FPRMS"] in ("ΠΤΕ", "ΠΙΣ") and str(d["TRNDATE"]) >= ytd), 2)
    t["turnover_ytd"] = round(sum((-1 if d["FPRMS"] in ("ΠΤΕ", "ΠΙΣ") else 1) * d["NETAMNT"] for d in inv if str(d["TRNDATE"]) >= ytd), 2)
    t["balance"] = round(sum(d["open"] or 0 for d in inv if d["FPRMS"] not in ("ΠΤΕ", "ΠΙΣ")), 2)
    t["overdue"] = round(sum(d["open"] or 0 for d in inv if d["FPRMS"] not in ("ΠΤΕ", "ΠΙΣ") and d["DUEDATE"] and d_(d["DUEDATE"]) < as_of()), 2)
    t["findings"] = findings(trdr=trdr)
    t["afm_ok"] = None
    from .recon import afm_valid
    t["afm_ok"] = afm_valid(t["AFM"]) if t["COUNTRY"] == "GR" else None
    # paying habit: average days from due date to the receipt that settled it
    if customer:
        r = db.one("""SELECT round(avg(julianday(p.TRNDATE) - julianday(i.DUEDATE)), 0) AS late, count(*) AS n
                      FROM TRDTRNMATCH m JOIN FINDOC i ON i.FINDOC = m.INVDOC JOIN FINDOC p ON p.FINDOC = m.PAYDOC
                      WHERE i.TRDR = :id AND p.SOSOURCE = 1381""", id=trdr)
        t["avg_late"] = r["late"] if r and r["n"] >= 3 else None
    return t


def find_traders(q: str, limit: int = 12) -> list[dict]:
    from rapidfuzz import fuzz, process
    q = db.fold(q).strip()
    if not q:
        return []
    rows = db.q("SELECT TRDR, CODE, NAME, AFM, SODTYPE, CITY FROM TRDR")
    exact = [r for r in rows if q in (db.fold(r["AFM"]), r["CODE"])]
    if exact:
        return exact
    scored = process.extract(q, {r["TRDR"]: db.fold(r["NAME"]) for r in rows}, scorer=fuzz.WRatio, limit=limit)
    by = {r["TRDR"]: r for r in rows}
    return [dict(by[k], score=round(s)) for _n, s, k in scored if s >= 60]


def _squash(s: str) -> str:
    return re.sub(r"[^0-9A-ZΑ-Ω]", "", db.fold(s))


def find_elsewhere(q: str, limit: int = 6) -> tuple[list[dict], list[dict], list[dict]]:
    """What the sales and purchases lists do not hold: receipts and payments by number or cheque, documents only myDATA has
    (each with the finding about it), and bank lines by their text."""
    n = _squash(q)
    if len(n) < 3:
        return [], [], []
    money = db.q(f"""SELECT f.FINDOC, f.FINCODE, f.TRNDATE, f.SUMAMNT, f.CHEQUENO, t.NAME AS trader FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR
                     WHERE f.SOSOURCE IN (1381, 1281, 1412) AND ({_any_like('f.FINCODE', 'f.CHEQUENO')})
                     ORDER BY f.TRNDATE DESC, f.FINDOC DESC LIMIT {int(limit)}""", q=_like(q))
    only = [r for r in db.q("""SELECT m.series, m.aa, m.mark, m.issue_date, m.total, m.issuer_name, m.counter_name, m.direction, min(f.key) AS key
                               FROM mydata_doc m JOIN finding f ON f.mydata_id = m.id AND f.findoc IS NULL AND f.cause IS NULL
                               GROUP BY m.id ORDER BY m.issue_date DESC""")
            if n in _squash(f"{r['series']}{r['aa']}") or n in r["mark"]]
    lines = db.q(f"""SELECT id, booked_on, description, amount, account_id, reference FROM bank_txn
                     WHERE {_any_like('description', 'reference')} ORDER BY booked_on DESC LIMIT {int(limit)}""", q=_like(q))
    return money, only[:limit], lines


def find_amount(amount: float, limit: int = 6) -> tuple[list[dict], list[dict]]:
    """Documents and bank lines of exactly this amount, whatever the sign: what an accountant holding a figure asks."""
    docs = db.q(f"""SELECT f.FINDOC, f.FINCODE, f.TRNDATE, f.SUMAMNT, t.NAME AS trader FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR
                    WHERE abs(abs(f.SUMAMNT) - :a) < 0.005 ORDER BY f.TRNDATE DESC LIMIT {int(limit)}""", a=abs(amount))
    lines = db.q(f"""SELECT id, booked_on, description, amount, account_id FROM bank_txn
                     WHERE abs(abs(amount) - :a) < 0.005 ORDER BY booked_on DESC LIMIT {int(limit)}""", a=abs(amount))
    return docs, lines


# ---- bank -----------------------------------------------------------------------------------------------------------------
def bank_accounts() -> list[dict]:
    rows = db.q("""SELECT a.*, round(a.opening_balance + coalesce(sum(t.amount), 0), 2) AS balance, count(t.id) AS lines,
                          round(coalesce(sum(CASE WHEN t.amount > 0 THEN t.amount END), 0), 2) AS money_in,
                          round(coalesce(sum(CASE WHEN t.amount < 0 THEN -t.amount END), 0), 2) AS money_out,
                          max(t.booked_on) AS last_line,
                          sum(CASE WHEN t.id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM bank_match b WHERE b.bank_txn_id = t.id)
                                   AND NOT EXISTS (SELECT 1 FROM finding f WHERE f.bank_txn_id = t.id) THEN 1 ELSE 0 END) AS unexplained
                   FROM bank_account a LEFT JOIN bank_txn t ON t.account_id = a.id GROUP BY a.id ORDER BY a.id""")
    for r in rows:
        r["issues"] = db.scalar("""SELECT count(*) FROM finding f JOIN bank_txn t ON t.id = f.bank_txn_id WHERE t.account_id = :a""", a=r["id"])
    return rows


def bank_lines(account: int | None = None, status: str | None = None, q: str | None = None, month: str | None = None,
               limit: int = 500) -> list[dict]:
    where, p = ["1=1"], {}
    if account:
        where.append("t.account_id = :a")
        p["a"] = account
    if month:
        where.append("strftime('%Y-%m', t.booked_on) = :m")
        p["m"] = month
    if q:
        cond = _any_like("t.description", "t.reference", "t.counterparty")
        p["q"] = _like(q)
        if (amount := parse_amount(q)) is not None:
            cond = f"({cond} OR abs(abs(t.amount) - :amount) < 0.005)"
            p["amount"] = abs(amount)
        where.append(cond)
    if status == "issues":
        where.append("(EXISTS (SELECT 1 FROM finding f WHERE f.bank_txn_id = t.id) OR "
                     "(b.findoc IS NOT NULL AND EXISTS (SELECT 1 FROM finding f2 WHERE f2.findoc = b.findoc AND f2.area = 'bank')))")
    elif status == "matched":
        where.append("b.bank_txn_id IS NOT NULL")
    rows = db.q(f"""SELECT t.*, a.name AS account, b.how, b.diff, b.findoc, d.FINCODE AS fincode, d.TRDR AS trdr, tr.NAME AS trader,
                           (SELECT group_concat(DISTINCT f.rule) FROM finding f WHERE f.bank_txn_id = t.id) AS rules
                    FROM bank_txn t JOIN bank_account a ON a.id = t.account_id
                    LEFT JOIN bank_match b ON b.bank_txn_id = t.id LEFT JOIN FINDOC d ON d.FINDOC = b.findoc
                    LEFT JOIN TRDR tr ON tr.TRDR = d.TRDR
                    WHERE {' AND '.join(where)} ORDER BY t.booked_on DESC, t.id DESC LIMIT {int(limit)}""", **p)
    return rows


def bank_flows(months: int = 12) -> list[dict]:
    rows = db.q("""SELECT strftime('%Y-%m', booked_on) AS month,
                          round(sum(CASE WHEN amount > 0 AND (counterparty_iban IS NULL OR counterparty_iban NOT IN (SELECT iban FROM bank_account)) THEN amount ELSE 0 END), 2) AS money_in,
                          round(sum(CASE WHEN amount < 0 AND (counterparty_iban IS NULL OR counterparty_iban NOT IN (SELECT iban FROM bank_account)) THEN -amount ELSE 0 END), 2) AS money_out
                   FROM bank_txn GROUP BY 1 ORDER BY 1""")
    return rows[-months:]


# ---- VAT and obligations ------------------------------------------------------------------------------------------------------
def vat(months: int = 12) -> list[dict]:
    return vat_months()[-months:]


def _last_working(y: int, m: int) -> date:
    n = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    from ..synth.generate import working
    while not working(n):
        n -= timedelta(days=1)
    return n


def _next_working(d: date) -> date:
    from ..synth.generate import working
    while not working(d):
        d += timedelta(days=1)
    return d


def obligations() -> list[dict]:
    """The calendar of the next weeks, with what the data say about each one."""
    from .work import unexplained
    ao = as_of()
    prev = (ao.replace(day=1) - timedelta(days=1))
    pm = f"{prev:%m/%Y}"
    vm = {r["month"]: r for r in vat_months()}
    vrow = vm.get(f"{prev:%Y-%m}")
    out = []
    s08 = db.scalar("SELECT count(*) FROM finding WHERE rule = 'S08'")
    out.append(dict(due=date(ao.year, ao.month, 15) if ao.day <= 15 else _next_working(date(ao.year + (ao.month == 12), ao.month % 12 + 1, 15)),
                    el=f"Τιμολόγηση δελτίων αποστολής {pm}", en=f"Invoice the delivery notes of {pm}",
                    state="issue" if s08 else "ok",
                    note_el=f"{s08} δελτία χωρίς τιμολόγιο εκπρόθεσμα" if s08 else "Όλα τα δελτία έχουν τιμολόγιο",
                    note_en=f"{s08} delivery notes late for an invoice" if s08 else "Every delivery note is invoiced", link="/findings?rule=S08"))
    eu_sales = db.scalar("SELECT count(*) FROM FINDOC WHERE FPRMS='ΤΕΠ' AND strftime('%Y-%m', TRNDATE) = :m", m=f"{prev:%Y-%m}")
    out.append(dict(due=_next_working(date(ao.year, ao.month, 26)), el=f"Ανακεφαλαιωτικός πίνακας ενδοκοινοτικών (VIES) {pm}",
                    en=f"EU sales list (VIES) {pm}", state="issue" if db.scalar("SELECT count(*) FROM finding WHERE rule='C03'") else "ok",
                    note_el=f"{eu_sales} ενδοκοινοτικές παραδόσεις· έλεγχος ΑΦΜ ΕΕ πελατών", note_en=f"{eu_sales} intra-EU supplies; customers' EU VAT numbers checked",
                    link="/findings?rule=C03"))
    diff = vrow["diff"] if vrow else 0
    left = unexplained(f"{prev:%Y-%m}") if vrow else (0.0, 0.0)
    out.append(dict(due=_last_working(ao.year, ao.month), el=f"Περιοδική δήλωση ΦΠΑ (Φ2) {pm}", en=f"Periodic VAT return {pm}",
                    state="issue" if max(map(abs, left)) > 1 else "ok",
                    note_el=f"Κατά τα βιβλία {vat_words(vrow['payable_books'])}· διαφορά με myDATA {eur(diff)}" if vrow else "",
                    note_en=f"Per the books {vat_words(vrow['payable_books'], 'en')}; difference with myDATA {eur(diff, 'en')}" if vrow else "",
                    link=f"/month/{prev:%Y-%m}"))
    unclassified = db.scalar("SELECT count(*) FROM finding WHERE rule IN ('S06','P04')")
    out.append(dict(due=_last_working(ao.year, ao.month), el="Χαρακτηρισμοί εσόδων και εξόδων στο myDATA", en="Income and expense classifications in myDATA",
                    state="issue" if unclassified else "ok", note_el=f"{unclassified} παραστατικά χωρίς χαρακτηρισμό", note_en=f"{unclassified} documents not classified",
                    link="/findings"))  # S06 and P04: two areas
    # the tax withheld from wages is due at the end of the second month after they were paid (Law 4172/2013, art. 60)
    paid = f"{prev.replace(day=1) - timedelta(days=1):%m/%Y}"
    for el, en in ((f"ΑΠΔ e-ΕΦΚΑ μισθοδοσίας {pm}", f"Social security return, payroll of {pm}"),
                   (f"Απόδοση ΦΜΥ μισθοδοσίας {paid}", f"Tax withheld from the payroll of {paid}")):
        out.append(dict(due=_last_working(ao.year, ao.month), el=el, en=en, state="calendar", link=None,
                        note_el="Από το ημερολόγιο· η μισθοδοσία δεν είναι σε αυτό το demo", note_en="From the calendar; payroll is not in this demo"))
    return sorted(out, key=lambda o: o["due"])


def months_available() -> list[str]:
    return [r["m"] for r in db.q("SELECT DISTINCT strftime('%Y-%m', TRNDATE) AS m FROM FINDOC ORDER BY 1 DESC")]


def sales_by_month() -> list[dict]:
    return db.q("""SELECT strftime('%Y-%m', TRNDATE) AS month,
                          round(sum(CASE WHEN SOSOURCE=1351 AND FPRMS<>'ΠΤΕ' THEN NETAMNT WHEN SOSOURCE=1351 THEN -NETAMNT ELSE 0 END), 2) AS sales,
                          round(sum(CASE WHEN SOSOURCE=1251 AND FPRMS<>'ΠΙΣ' THEN NETAMNT WHEN SOSOURCE=1251 THEN -NETAMNT ELSE 0 END), 2) AS purchases
                   FROM FINDOC WHERE ISCANCEL = 0 AND SOSOURCE IN (1351, 1251) GROUP BY 1 ORDER BY 1""")


def table_counts() -> list[dict]:
    names = [("COMPANY", "src"), ("TRDR", "src"), ("MTRL", "src"), ("FINDOC", "src"), ("MTRLINES", "src"), ("TRDTRNMATCH", "src"),
             ("mydata_doc", "ext"), ("bank_account", "ext"), ("bank_txn", "ext"), ("mydata_match", "derived"), ("bank_match", "derived"),
             ("finding", "derived"), ("run_log", "derived")]
    return [dict(name=n, kind=k, rows=db.scalar(f"SELECT count(*) FROM {n}")) for n, k in names]


def by_trader_month_sales(year: int | None = None) -> list[dict]:
    y = year or as_of().year
    return db.q("""SELECT t.TRDR, t.NAME, t.TRDCATEGORY AS category,
                          round(sum(CASE WHEN f.FPRMS='ΠΤΕ' THEN -f.NETAMNT ELSE f.NETAMNT END), 2) AS net
                   FROM FINDOC f JOIN TRDR t ON t.TRDR = f.TRDR
                   WHERE f.SOSOURCE = 1351 AND f.ISCANCEL = 0 AND strftime('%Y', f.TRNDATE) = :y
                   GROUP BY t.TRDR ORDER BY net DESC""", y=str(y))


def sales_by_category(year: int | None = None) -> list[dict]:
    rows = by_trader_month_sales(year)
    agg = defaultdict(float)
    for r in rows:
        agg[r["category"]] += r["net"]
    return [dict(category=k, net=round(v, 2)) for k, v in sorted(agg.items(), key=lambda kv: -kv[1])]
