"""What the assistant can ask. Each tool is a plain function that returns text (Markdown tables), so the same
answer reaches an MCP client and the Assistant page of the web application. Read-only throughout."""
from __future__ import annotations

import re
import sqlite3
import time
from collections import defaultdict
from datetime import date, timedelta

from .. import db
from ..config import settings
from ..domain import views
from ..domain.rules import AREAS, RULES


# ---- formatting ----------------------------------------------------------------------------------------------------------
def eur(v) -> str:
    if v is None:
        return "-"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


PLAIN = {"QTY1", "qty", "VATPRC", "score"}  # numbers that are not money


def table(rows: list[dict], cols: list[tuple[str, str]], limit: int = 60) -> str:
    if not rows:
        return "(none)"
    head = "| " + " | ".join(h for _k, h in cols) + " |\n|" + "|".join("---" for _ in cols) + "|\n"
    body = []
    for r in rows[:limit]:
        cells = []
        for k, _h in cols:
            v = r.get(k)
            if isinstance(v, float):
                v = eur(v).removesuffix(" €") if k in PLAIN else eur(v)
            cells.append("" if v is None else str(v).replace("|", "/"))
        body.append("| " + " | ".join(cells) + " |")
    more = f"\n... and {len(rows) - limit} more (ask with a filter)" if len(rows) > limit else ""
    return head + "\n".join(body) + more


def header() -> str:
    return (f"Company: {settings.company_name} ({settings.company_name_en}). Data date: {settings.as_of:%d/%m/%Y} "
            f"(books, myDATA and bank statements as of that day).\n")


def _period(p: str | None) -> tuple[date, date, str]:
    ao = settings.as_of
    p = (p or "ytd").strip().lower()
    if p in ("ytd", "year", "this year"):
        return date(ao.year, 1, 1), ao, f"{ao.year} to {ao:%d/%m}"
    if p in ("last12", "12m", "last 12 months"):
        return ao - timedelta(days=365), ao, "the last 12 months"
    if p in ("month", "this month", "mtd"):
        return ao.replace(day=1), ao, f"{ao:%m/%Y} to {ao:%d/%m}"
    if p in ("last month", "previous month"):
        e = ao.replace(day=1) - timedelta(days=1)
        return e.replace(day=1), e, f"{e:%m/%Y}"
    if re.fullmatch(r"\d{4}", p):
        y = int(p)
        return date(y, 1, 1), min(date(y, 12, 31), ao), p
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})", p):
        y, mm = int(m.group(1)), int(m.group(2))
        e = (date(y + (mm == 12), mm % 12 + 1, 1) - timedelta(days=1))
        return date(y, mm, 1), min(e, ao), f"{mm:02d}/{y}"
    if m := re.fullmatch(r"(\d{4})-q([1-4])", p):
        y, qn = int(m.group(1)), int(m.group(2))
        s = date(y, 3 * qn - 2, 1)
        e = date(y + (qn == 4), (3 * qn) % 12 + 1, 1) - timedelta(days=1)
        return s, min(e, ao), f"Q{qn} {y}"
    raise ValueError(f"period '{p}' not understood: use ytd, last12, month, last month, YYYY, YYYY-MM or YYYY-Q1..Q4")


def _year_earlier(d: date) -> date:
    return d.replace(year=d.year - 1, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - 1)


def _trader(name: str, role: int | None = None) -> tuple[dict | None, str]:
    cands = views.find_traders(name)
    if role:
        cands = [c for c in cands if c["SODTYPE"] == role]
    if not cands:
        return None, f"No customer or supplier matches '{name}'. Try part of the name, the code (30.xxxx / 50.xxxx) or the tax number."
    top = cands[0]
    if len(cands) > 1 and cands[1].get("score", 0) >= top.get("score", 0) - 3 and top.get("score", 100) < 100:
        return None, ("Several match; ask the user which one:\n" +
                      table(cands[:6], [("CODE", "code"), ("NAME", "name"), ("AFM", "tax number"), ("CITY", "city")]))
    return top, ""


# ---- tools ------------------------------------------------------------------------------------------------------------------
def daily_brief() -> str:
    """How things stand today: cash at the bank, what customers owe and what is overdue, what falls due to suppliers in the
    next 14 days, the findings of the reconciliation per area with the most serious ones, and the next deadlines."""
    k = views.kpis()
    out = [header()]
    out.append(f"CASH AT THE BANK (statements): {eur(k['cash'])}. Cheques received, not yet due: {eur(k['cheques_portfolio'])}.")
    out.append(f"RECEIVABLES (incl. VAT): {eur(k['receivables'])}, of which overdue {eur(k['overdue'])} "
               f"(more than 60 days late: {eur(k['overdue_90'])}). Customers over their credit limit: {k['over_limit']}.")
    out.append(f"PAYABLES (incl. VAT): {eur(k['payables'])}; due within 14 days: {eur(k['due_14'])}.")
    out.append(f"SALES {k['year']} (net, before VAT): {eur(k['sales_ytd'])}. PURCHASES and expenses: {eur(k['purchases_ytd'])}.")
    out.append(f"\nRECONCILIATION: {k['mydata_matched']} of {k['docs_all']} documents matched to myDATA; {k['bank_matched']} of "
               f"{k['bank_lines']} bank lines matched to the books. {k['findings']} findings, {k['findings_high']} serious. "
               f"VAT at risk on documents: {eur(k['vat_at_risk'])}.")
    rows = [dict(area=v["en"], n=v["n"], high=v["high"], vat=round(v["vat"], 2)) for v in views.by_area().values()]
    out.append(table(rows, [("area", "area"), ("n", "findings"), ("high", "serious"), ("vat", "VAT at risk")]))
    top = views.findings(limit=8)
    out.append("\nMOST SERIOUS:\n" + "\n".join(f"- [{f['rule']}] {f['msg_en']}" for f in top))
    out.append("\nNEXT DEADLINES:\n" + "\n".join(f"- {o['due']:%d/%m/%Y} {o['en']}: {o['note_en']}" for o in views.obligations()))
    out.append("\nDetails: tools findings, receivables, payables, bank, vat_return, mydata_status.")
    return "\n".join(out)


def findings(area: str | None = None, rule: str | None = None, partner: str | None = None, limit: int = 40) -> str:
    """The differences the reconciliation found, most serious first, each with what to do.
    area: sales, purchases, bank, compliance or vat. rule: a code such as S01 (see the list in the answer).
    partner: a customer or supplier name, code or tax number."""
    trdr = None
    if partner:
        t, msg = _trader(partner)
        if not t:
            return msg
        trdr = t["TRDR"]
    if area and area not in AREAS:
        return f"Unknown area '{area}'. Areas: {', '.join(AREAS)}."
    if rule and rule.upper() not in RULES:
        return f"Unknown rule '{rule}'. Rules: " + ", ".join(f"{c} {r.en}" for c, r in RULES.items())
    rows = views.findings(area=area, rule=rule.upper() if rule else None, trdr=trdr)
    out = [header(), f"{len(rows)} findings" + (f" in {area}" if area else "") + (f" for rule {rule.upper()}" if rule else "") + ":"]
    for f in rows[:limit]:
        out.append(f"- [{f['rule']} {f['severity']}] {f['msg_en']}  -> {f['action_en']}"
                   + (f" (document id {f['findoc']})" if f["findoc"] else ""))
    if len(rows) > limit:
        out.append(f"... {len(rows) - limit} more.")
    if not area and not rule:
        out.append("\nRules: " + "; ".join(f"{c} {r.en}" for c, r in RULES.items()))
    return "\n".join(out)


def sales(period: str = "ytd", by: str = "month") -> str:
    """Sales before VAT (credit notes deducted, cancelled documents left out) for a period, by month, customer, item or
    customer category. period: ytd, last12, month, last month, YYYY, YYYY-MM, YYYY-Q1..Q4."""
    s, e, label = _period(period)
    return _turnover(1351, "ΠΤΕ", s, e, label, by, "SALES")


def purchases(period: str = "ytd", by: str = "month") -> str:
    """Purchases and expenses before VAT (supplier credit notes deducted) for a period, by month, supplier, item or
    supplier category. period: ytd, last12, month, last month, YYYY, YYYY-MM, YYYY-Q1..Q4."""
    s, e, label = _period(period)
    return _turnover(1251, "ΠΙΣ", s, e, label, by, "PURCHASES")


def _turnover(src: int, credit: str, s: date, e: date, label: str, by: str, title: str) -> str:
    sign = f"CASE WHEN f.FPRMS = '{credit}' THEN -1 ELSE 1 END"
    group = {"month": "strftime('%Y-%m', f.TRNDATE)", "customer": "t.NAME", "supplier": "t.NAME", "category": "t.TRDCATEGORY",
             "item": "m.NAME"}.get(by)
    if not group:
        return "by must be month, customer, supplier, category or item."
    if by == "item":
        rows = db.q(f"""SELECT {group} AS k, round(sum({sign} * l.QTY1), 1) AS qty, m.MTRUNIT AS unit, round(sum({sign} * l.LINEVAL), 2) AS net
                        FROM MTRLINES l JOIN FINDOC f ON f.FINDOC = l.FINDOC JOIN MTRL m ON m.MTRL = l.MTRL
                        WHERE f.SOSOURCE = :src AND f.ISCANCEL = 0 AND f.TRNDATE BETWEEN :s AND :e GROUP BY 1 ORDER BY net DESC""",
                    src=src, s=s.isoformat(), e=e.isoformat())
        cols = [("k", "item"), ("qty", "quantity"), ("unit", "unit"), ("net", "net")]
    else:
        rows = db.q(f"""SELECT {group} AS k, count(*) AS docs, round(sum({sign} * f.NETAMNT), 2) AS net, round(sum({sign} * f.VATAMNT), 2) AS vat
                        FROM FINDOC f JOIN TRDR t ON t.TRDR = f.TRDR
                        WHERE f.SOSOURCE = :src AND f.ISCANCEL = 0 AND f.TRNDATE BETWEEN :s AND :e GROUP BY 1
                        ORDER BY {'1' if by == 'month' else 'net DESC'}""", src=src, s=s.isoformat(), e=e.isoformat())
        cols = [("k", by), ("docs", "documents"), ("net", "net"), ("vat", "VAT")]
    total = round(sum(r["net"] for r in rows), 2)
    py = db.scalar(f"""SELECT round(sum({sign} * f.NETAMNT), 2) FROM FINDOC f WHERE f.SOSOURCE = :src AND f.ISCANCEL = 0
                       AND f.TRNDATE BETWEEN :s AND :e""", src=src, s=_year_earlier(s).isoformat(), e=_year_earlier(e).isoformat())
    cmp = f" Same days a year earlier: {eur(py)} ({(total / py - 1) * 100:+.1f} %)." if py else " No data for the same days a year earlier."
    return header() + f"{title} {label}, before VAT: {eur(total)}.{cmp}\n" + table(rows, cols)


def mydata_status(direction: str = "both", month: str | None = None) -> str:
    """The books against myDATA: how many documents match, which are missing on either side, where amounts differ and what
    is not classified. direction: income, expense or both. month: YYYY-MM (default: all)."""
    if direction not in ("income", "expense", "both"):
        return "direction must be income, expense or both."
    out = [header()]
    for dirn, srcs, areas in (("income", "1351,1151", "sales"), ("expense", "1251", "purchases")):
        if direction not in ("both", dirn):
            continue
        mf = " AND strftime('%Y-%m', f.TRNDATE) = :m" if month else ""
        p = {"m": month} if month else {}
        books = db.scalar(f"SELECT count(*) FROM FINDOC f WHERE f.SOSOURCE IN ({srcs}) AND f.ISCANCEL = 0{mf}", **p)
        matched = db.scalar(f"""SELECT count(*) FROM FINDOC f JOIN mydata_match mm ON mm.findoc = f.FINDOC
                                WHERE f.SOSOURCE IN ({srcs}) AND f.ISCANCEL = 0{mf}""", **p)
        mm = " AND strftime('%Y-%m', issue_date) = :m" if month else ""
        mdn = db.scalar(f"SELECT count(*) FROM mydata_doc WHERE direction = :d{mm}", d=dirn, **p)
        out.append(f"{dirn.upper()} ({'sales, delivery notes' if dirn == 'income' else 'purchases, expenses, intra-EU acquisitions'}): "
                   f"{books} documents in the books, {mdn} in myDATA, {matched} matched.")
        fs = [f for f in views.findings(area=areas) if not month or (f["ref_date"] and str(f["ref_date"])[:7] == month)]
        by = defaultdict(list)
        for f in fs:
            by[f["rule"]].append(f)
        for rule, lst in by.items():
            out.append(f"  {rule} {RULES[rule].en}: {len(lst)}, VAT at risk {eur(sum(x['vat_at_risk'] for x in lst))}")
            for f in lst[:6]:
                out.append(f"    - {f['msg_en']}")
    return "\n".join(out)


def bank(view: str = "balances", account: str | None = None, month: str | None = None) -> str:
    """The bank statements and how they reconcile with the books. view: balances (each account, with lines the books do not
    explain), unmatched (statement lines with no entry in the books, and entries with no statement line), movements (the
    lines of an account, newest first; give month YYYY-MM to narrow). account: part of the account name or IBAN."""
    accs = views.bank_accounts()
    acc = None
    if account:
        acc = next((a for a in accs if account.lower() in a["name"].lower() or account.replace(" ", "") in a["iban"]), None)
        if not acc:
            return "No such account. Accounts:\n" + table(accs, [("name", "account"), ("iban", "IBAN")])
    out = [header()]
    if view == "balances":
        out.append(table(accs, [("name", "account"), ("iban", "IBAN"), ("balance", "balance"), ("lines", "lines"), ("last_line", "last line"),
                                ("issues", "findings")]))
        out.append(f"Total: {eur(sum(a['balance'] for a in accs))}. These are the banks' figures; the books' receipts and payments "
                   "are compared with them line by line.")
        fl = views.bank_flows(6)
        out.append("\nMoney in and out per month (own transfers left out):\n" + table(fl, [("month", "month"), ("money_in", "in"), ("money_out", "out")]))
    elif view == "unmatched":
        fs = views.findings(area="bank")
        out.append(f"{len(fs)} bank findings:")
        out += [f"- [{f['rule']}] {f['msg_en']} -> {f['action_en']}" for f in fs]
    elif view == "movements":
        rows = views.bank_lines(acc["id"] if acc else None, None, None, month, 80)
        out.append(table(rows, [("booked_on", "date"), ("account", "account"), ("amount", "amount"), ("description", "description"),
                                ("reference", "reference"), ("fincode", "matched to"), ("rules", "finding")], 80))
    else:
        return "view must be balances, unmatched or movements."
    return "\n".join(out)


def receivables(customer: str | None = None, overdue_only: bool = False, limit: int = 25) -> str:
    """What customers owe (incl. VAT), aged by due date: current, 1-30, 31-60, over 60 days late; cheques received not yet
    due; credit limit. customer: one customer's name, code or tax number for their open invoices."""
    if customer:
        t, msg = _trader(customer, 13)
        if not t:
            return msg
        return partner_card(t["CODE"])
    rows = views.receivables()
    if overdue_only:
        rows = [r for r in rows if r["overdue"] > 0]
    out = [header(), f"Receivables {eur(sum(r['balance'] for r in rows))}, overdue {eur(sum(r['overdue'] for r in rows))} "
                     f"from {sum(1 for r in rows if r['overdue'] > 0)} customers. Largest overdue first:"]
    for r in rows:
        r["over"] = "OVER LIMIT" if r["limit"] and r["balance"] > r["limit"] else ""
    out.append(table(rows, [("code", "code"), ("name", "customer"), ("balance", "owes"), ("overdue", "overdue"), ("b30", "1-30 d"),
                            ("b60", "31-60 d"), ("b90", ">60 d"), ("cheques", "cheques held"), ("limit", "limit"), ("over", "")], limit))
    return "\n".join(out)


def payables(days: int = 14) -> str:
    """What is owed to suppliers (incl. VAT) and what falls due in the next `days` days, per supplier."""
    if not 0 <= days <= 3650:
        return "days must be between 0 and 3650."
    rows = views.payables()
    ao = settings.as_of
    due = db.q(f"""SELECT f.FINCODE, f.SUPINV, f.DUEDATE, t.NAME, {views.OPEN_SQL} AS open FROM FINDOC f JOIN TRDR t ON t.TRDR = f.TRDR
                   WHERE f.SOSOURCE = 1251 AND f.FPRMS <> 'ΠΙΣ' AND f.ISCANCEL = 0 AND f.DUEDATE <= :d ORDER BY f.DUEDATE""",
               d=(ao + timedelta(days=days)).isoformat())
    due = [d for d in due if d["open"] > 0.005]
    out = [header(), f"Payables {eur(sum(r['balance'] for r in rows))}. Due by {ao + timedelta(days=days):%d/%m/%Y}: "
                     f"{eur(sum(d['open'] for d in due))} in {len(due)} invoices."]
    out.append(table(due, [("DUEDATE", "due"), ("NAME", "supplier"), ("SUPINV", "their invoice"), ("FINCODE", "our entry"), ("open", "open")], 40))
    out.append("\nPer supplier:\n" + table(rows, [("code", "code"), ("name", "supplier"), ("balance", "owed"), ("due_7", "next 7 d"),
                                                  ("due_14", "next 14 d"), ("due_30", "15-30 d"), ("later", "later")], 20))
    return "\n".join(out)


def partner_card(name: str) -> str:
    """Everything about one customer or supplier: details, tax number check, turnover this year, balance and overdue, open
    invoices, paying habit, recent documents and every finding about them. name: name in any spelling, code or tax number."""
    t, msg = _trader(name)
    if not t:
        return msg
    p = views.partner(t["TRDR"])
    role = "Customer" if p["SODTYPE"] == 13 else "Supplier"
    out = [header(), f"{role} {p['CODE']} {p['NAME']}, {p['CITY']} ({p['COUNTRY']}). Tax number {p['AFM']}"
                     + ("" if p["afm_ok"] is None else (" (valid)" if p["afm_ok"] else " (FAILS THE CHECK DIGIT)"))
                     + f". Category: {p['TRDCATEGORY']}. Terms: {p['PAYMENTDAYS']} days, pays by {p['PAYMODE']}."
                     + (f" Credit limit {eur(p['CRDLIMIT'])}." if p["CRDLIMIT"] else "")]
    out.append(f"Turnover {settings.as_of.year} before VAT: {eur(p['turnover_ytd'])}. Open balance: {eur(p['balance'])}, overdue {eur(p['overdue'])}.")
    if p.get("avg_late") is not None:
        out.append(f"Pays on average {int(p['avg_late'])} days {'after' if p['avg_late'] >= 0 else 'before'} the due date.")
    opens = [d for d in p["docs"] if d["open"] and d["open"] > 0.005 and not d["ISCANCEL"]]
    if opens:
        out.append("\nOpen invoices:\n" + table(opens, [("FINCODE", "document"), ("TRNDATE", "date"), ("DUEDATE", "due"), ("SUMAMNT", "total"),
                                                       ("open", "open"), ("rules", "findings")]))
    out.append("\nLast documents:\n" + table(p["docs"][:12], [("FINCODE", "document"), ("TRNDATE", "date"), ("SUMAMNT", "total"),
                                                              ("PAYMODE", "paid by"), ("MYDATA_MARK", "MARK"), ("rules", "findings")]))
    if p["findings"]:
        out.append("\nFindings:\n" + "\n".join(f"- [{f['rule']}] {f['msg_en']}" for f in p["findings"]))
    return "\n".join(out)


def document(code: str) -> str:
    """One document in full: lines, myDATA record and MARK, what settled it (or what it settles), the bank lines matched to
    it and its findings. code: the document code (e.g. ΤΔΑ-000123, ΑΓΟ-000045), the supplier's invoice number, a MARK, or the id."""
    code = code.strip()
    row = db.one("""SELECT FINDOC FROM FINDOC WHERE FINCODE = :c OR SUPINV = :c OR MYDATA_MARK = :c OR CAST(FINDOC AS TEXT) = :c
                    ORDER BY FINDOC LIMIT 1""", c=code)
    if not row:
        md = db.one("SELECT * FROM mydata_doc WHERE mark = :c", c=code)
        if md:
            return header() + f"MARK {code} is in myDATA ({md['direction']}, type {md['inv_type']}, {md['series']}-{md['aa']} of {md['issue_date']}, " \
                              f"{md['issuer_name']} -> {md['counter_name']}, total {eur(md['total'])}) but no document in the books carries it."
        return f"No document '{code}'. Codes look like ΤΔΑ-000123 (sales), ΑΓΟ-000045 (purchases), ΕΙΣ-… (receipts), ΠΛΗ-… (payments)."
    d = views.document(row["FINDOC"])
    out = [header(), f"{views.KIND_LABEL[d['kind']][1]} {d['FINCODE']} of {d['TRNDATE']}, {d['trader'] or d['COMMENTS'] or ''}"
                     f"{' (CANCELLED)' if d['ISCANCEL'] else ''}. Net {eur(d['NETAMNT'])}, VAT {eur(d['VATAMNT'])}, total {eur(d['SUMAMNT'])}."]
    if d["SUPINV"]:
        out.append(f"Supplier's invoice number: {d['SUPINV']}.")
    if d["DUEDATE"]:
        out.append(f"Due {d['DUEDATE']}. Open: {eur(d['open'])}." if d["open"] is not None else f"Due {d['DUEDATE']}.")
    if d["lines"]:
        out.append(table(d["lines"], [("NAME", "item"), ("QTY1", "qty"), ("MTRUNIT", "unit"), ("PRICE", "price"), ("LINEVAL", "net"),
                                      ("VATPRC", "VAT %")]))
    if d["MYDATA_TYPE"]:
        m = d["mydata"]
        out.append(f"myDATA: type {d['MYDATA_TYPE']}, status in ERP '{d['MYDATA_STATUS']}', MARK in ERP {d['MYDATA_MARK'] or '-'}. "
                   + (f"Found in myDATA (by {m['how']}): MARK {m['mark']}, net {eur(m['net'])}, VAT {eur(m['vat'])}, "
                      f"classified {'yes' if m['classified'] else 'NO'}." if m else "NOT FOUND in myDATA."))
    if d["settled_by"]:
        out.append("Settled by:\n" + table(d["settled_by"], [("FINCODE", "document"), ("TRNDATE", "date"), ("PAYMODE", "how"), ("AMOUNT", "amount")]))
    if d["settles"]:
        out.append("Settles:\n" + table(d["settles"], [("FINCODE", "invoice"), ("TRNDATE", "date"), ("AMOUNT", "amount")]))
    if d["bank"]:
        out.append("Bank:\n" + table(d["bank"], [("booked_on", "date"), ("account", "account"), ("amount", "amount"), ("description", "description"),
                                                 ("how", "matched by")]))
    elif d["SOSOURCE"] in (1381, 1281) and d["BANKACC"]:
        out.append("No bank line matched.")
    if d["findings"]:
        out.append("Findings:\n" + "\n".join(f"- [{f['rule']}] {f['msg_en']} -> {f['action_en']}" for f in d["findings"]))
    return "\n".join(out)


def vat_return(month: str | None = None) -> str:
    """The periodic VAT return of a month as the books and myDATA show it: output VAT, input VAT, reverse charge on intra-EU
    acquisitions, payable, and the documents that explain any difference. month: YYYY-MM (default: last month)."""
    ao = settings.as_of
    month = month or f"{(ao.replace(day=1) - timedelta(days=1)):%Y-%m}"
    rows = {r["month"]: r for r in views.vat(24)}
    r = rows.get(month)
    if not r:
        return f"No data for {month}. Months available: {', '.join(sorted(rows))}."
    out = [header(), f"VAT {month}:",
           table([dict(k="Output VAT (sales)", b=r["out_books"], m=r["out_md"]), dict(k="Input VAT (domestic purchases)", b=r["in_books"], m=r["in_md"]),
                  dict(k="Reverse charge, intra-EU (both sides)", b=r["rc_books"], m=r["rc_md"]),
                  dict(k="Payable", b=r["payable_books"], m=r["payable_md"])],
                 [("k", ""), ("b", "books"), ("m", "myDATA")]),
           f"Difference in payable: {eur(r['diff'])}." + (f" Reverse charge difference: {eur(r['rc_diff'])}." if abs(r["rc_diff"]) > 1 else "")]
    fs = [f for f in views.findings() if f["area"] in ("sales", "purchases") and f["ref_date"] and str(f["ref_date"])[:7] == month and f["vat_at_risk"]]
    if fs:
        out.append("Documents behind the difference:\n" + "\n".join(f"- [{f['rule']}] {f['msg_en']}" for f in fs))
    out.append("This is an indication for the accountant, not the return itself: the return also carries adjustments, the credit "
               "carried forward and items outside these documents.")
    return "\n".join(out)


def obligations() -> str:
    """The deadlines of the coming weeks (invoicing of delivery notes, EU sales list, VAT return, myDATA classifications,
    payroll returns) with what the data say about each."""
    return header() + "\n".join(f"- {o['due']:%d/%m/%Y} {o['en']} [{o['state']}]: {o['note_en']}" for o in views.obligations())


def find_partner(name: str) -> str:
    """Customers and suppliers whose name, code or tax number fits; use before SQL to turn a name into a code."""
    rows = views.find_traders(name)
    for r in rows:
        r["role"] = "customer" if r["SODTYPE"] == 13 else "supplier"
    return table(rows, [("CODE", "code"), ("NAME", "name"), ("role", "role"), ("AFM", "tax number"), ("CITY", "city"), ("score", "match")])


SCHEMA_NOTES = """Tables (SQLite). ERP copy, in the ERP's own names:
- TRDR: customers (SODTYPE 13) and suppliers (12): CODE, NAME, AFM (tax number), COUNTRY, TRDCATEGORY, PAYMENTDAYS, CRDLIMIT, IBAN, PAYMODE.
- MTRL: items: CODE, NAME, NAME_EN, MTRUNIT, VATPRC, MTRGROUP.
- FINDOC: documents. SOSOURCE 1351 sales (FPRMS ΤΔΑ invoice-delivery note, ΤΙΜ monthly invoice, ΤΕΠ intra-EU, ΠΤΕ credit note),
  1151 delivery notes (ΔΑ; FINDOCS = the invoice that billed it), 1251 purchases (ΑΓΟ domestic, ΕΔΑ intra-EU, ΠΙΣ supplier credit),
  1381 receipts, 1281 payments, 1412 ledger entries touching a bank (SUMAMNT signed). Columns: FINCODE, TRNDATE, TRDR, NETAMNT, VATAMNT,
  SUMAMNT, ISCANCEL, FINDOCS (related), DUEDATE, PAYMODE, BANKACC, CHEQUENO, CHEQUEDUE, SUPINV (supplier's number),
  MYDATA_TYPE, MYDATA_MARK, MYDATA_STATUS, MYDATA_CLASS, MYDATA_ERR.
- MTRLINES: FINDOC, MTRL, QTY1, PRICE, LINEVAL, VATPRC, VATAMNT.
- TRDTRNMATCH: PAYDOC (receipt, payment or credit note) settles INVDOC by AMOUNT. Open = SUMAMNT - sum(AMOUNT).
Outside sources: mydata_doc (direction income/expense, mark, inv_type, issuer/counter afm and name, series, aa, issue_date, net, vat,
total, classified, cancelled); bank_account (name, iban, opening_balance); bank_txn (account_id, booked_on, amount (+in/-out),
description, counterparty, counterparty_iban, reference).
Derived: mydata_match (findoc, mydata_id, how), bank_match (bank_txn_id, findoc, how, diff), finding (area, rule, severity, ref_date,
trdr, findoc, mydata_id, bank_txn_id, amount, vat_at_risk, msg_el, msg_en, action_el, action_en).
Rules: credit notes (ΠΤΕ, ΠΙΣ) subtract; leave out ISCANCEL = 1; dates are ISO text (use strftime)."""


def schema() -> str:
    """The tables and columns, with the rules that prevent wrong totals. Read before run_sql."""
    return SCHEMA_NOTES


_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


SQL_SECONDS = 5.0


def run_sql(query: str, limit: int = 200) -> str:
    """A read-only SELECT on the database for what the other tools do not cover. Read `schema` first. One statement;
    anything that would write is refused by the database itself."""
    q = query.strip().rstrip(";")
    limit = max(1, min(limit, 2000))
    raw = db.current_engine().raw_connection()
    try:
        conn = raw.driver_connection
        stop = time.monotonic() + SQL_SECONDS
        conn.set_progress_handler(lambda: time.monotonic() > stop, 10_000)
        conn.set_authorizer(lambda action, *_a: sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY)
        try:
            cur = conn.execute(q)
            cols = [c[0] for c in cur.description or []]
            rows = cur.fetchmany(limit + 1)
        except sqlite3.DatabaseError as e:
            if "interrupted" in str(e):
                return f"The query took too long (over {SQL_SECONDS:g} seconds) and was stopped. Narrow it or aggregate."
            return f"The database refused the query: {e}. Only SELECT is allowed; check names against `schema`."
        finally:
            conn.set_authorizer(None)
            conn.set_progress_handler(None, 0)
    finally:
        raw.close()
    # values as they are: the column may hold tonnes or percent, and two columns may share a name
    return table([{str(i): str(v) if isinstance(v, float) else v for i, v in enumerate(r)} for r in rows],
                 [(str(i), c) for i, c in enumerate(cols)], limit)


TOOLS = [daily_brief, findings, sales, purchases, mydata_status, bank, receivables, payables, partner_card, document, vat_return,
         obligations, find_partner, schema, run_sql]

# for the Assistant page: one argument each, typed in a box
TOOL_CARDS = [
    ("daily_brief", None, "Πώς είμαστε σήμερα", "How things stand today"),
    ("findings", "area", "Ευρήματα (sales, purchases, bank, compliance, vat)", "Findings (sales, purchases, bank, compliance, vat)"),
    ("mydata_status", "direction", "Βιβλία ↔ myDATA (income, expense, both)", "Books ↔ myDATA (income, expense, both)"),
    ("bank", "view", "Τράπεζα (balances, unmatched, movements)", "Bank (balances, unmatched, movements)"),
    ("receivables", None, "Απαιτήσεις και ληξιπρόθεσμα", "Receivables and overdue"),
    ("payables", None, "Υποχρεώσεις 14 ημερών", "Payables, next 14 days"),
    ("vat_return", "month", "ΦΠΑ μήνα (YYYY-MM)", "VAT of a month (YYYY-MM)"),
    ("obligations", None, "Προθεσμίες", "Deadlines"),
    ("sales", "period", "Πωλήσεις (ytd, last12, YYYY-MM)", "Sales (ytd, last12, YYYY-MM)"),
    ("purchases", "period", "Αγορές (ytd, last12, YYYY-MM)", "Purchases (ytd, last12, YYYY-MM)"),
    ("partner_card", "name", "Καρτέλα πελάτη / προμηθευτή", "Customer / supplier card"),
    ("document", "code", "Ένα παραστατικό (κωδικός ή MARK)", "One document (code or MARK)"),
]

EXAMPLES = [
    ("Πόσος ΦΠΑ κινδυνεύει τον Νοέμβριο και από ποια τιμολόγια;", "How much VAT is at risk in November, and from which invoices?"),
    ("Ποια τιμολόγια αγορών είναι στο myDATA αλλά όχι στα βιβλία μας;", "Which purchase invoices are in myDATA but not in our books?"),
    ("Ποιοι πελάτες χρωστούν πάνω από 60 ημέρες και πόσα;", "Which customers are more than 60 days late, and by how much?"),
    ("Ήρθαν χρήματα στην τράπεζα που δεν έχουμε καταχωρήσει; Σε ποια τιμολόγια ανήκουν;",
     "Did money arrive that we have not booked? Which invoices does it belong to?"),
    ("Τι πρέπει να πληρώσουμε τις επόμενες δύο εβδομάδες;", "What do we have to pay in the next two weeks?"),
    ("Δείξε μου την καρτέλα του μεγαλύτερου πελάτη πουλερικών.", "Show me the card of the largest poultry customer."),
    ("Σύγκρινε τις πωλήσεις του 2026 με τις ίδιες ημέρες του 2025 ανά κατηγορία πελάτη.",
     "Compare 2026 sales with the same days of 2025 by customer category."),
]


def run_tool(name: str, arg: str | None) -> str:
    fn = {f.__name__: f for f in TOOLS}.get(name)
    if not fn:
        return f"No tool {name}."
    card = next((c for c in TOOL_CARDS if c[0] == name), None)
    try:
        if card and card[1] and arg:
            key = card[1]
            return fn(**{key: arg})
        return fn()
    except (ValueError, TypeError) as e:
        return f"{name}: {e}"
