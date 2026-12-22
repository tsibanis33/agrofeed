"""The three places every invoice should show in: the books, myDATA and the bank. One row per document with the state of
each, and rows for what myDATA or the bank holds and the books do not. Read only: it puts side by side what the
reconciliation already matched and found, and adds no checks of its own.

The bank knows no invoices. It is reached through the receipts and payments that settled the invoice, so money that is not
expected yet (not due, a cheque still in the portfolio) waits, and what never goes through a bank (cash, credit notes) is
left out."""
from __future__ import annotations

from collections import defaultdict

from .. import db
from .recon import d_
from .views import as_of

# the state of one place. na: nothing is expected there
STATES = ("missing", "diff", "wait", "ok", "na")
# the findings that say a place is missing or differs; the rest (classification, deliveries, ...) are not about the three
RULES = ("S01", "S02", "S03", "S04", "S10", "P01", "P02", "P03", "P05", "P06", "P07", "B01", "B02", "B03", "B05", "B06", "B07")
# what a row can be filtered by, besides its own status: one state of one of the two links
LINKS = {"mydata": ("ok", "diff", "missing", "nobooks"), "bank": ("ok", "diff", "missing", "nobooks", "wait")}
VIEWS = ("problem", "missing", "diff", "wait", "ok", "all")
CREDIT = ("ΠΤΕ", "ΠΙΣ")


def _place(state: str, amount: float | None = None, why: str | None = None, gap: float = 0.0) -> dict:
    """amount: what this place holds. gap: the money behind the state, for the totals of the link."""
    return dict(state=state, amount=None if amount is None else round(amount, 2), why=why, gap=round(gap, 2))


def _mydata(d: dict, rules: set[str]) -> dict:
    total = d["SUMAMNT"]
    if "P05" in rules:  # myDATA holds the invoice once, and it belongs to the first entry
        return _place("diff", None, "twice", total)
    if d["mydata_id"] is None:
        return _place("missing", None, None, total)
    if "S03" in rules:
        return _place("diff", d["md_total"], "live", d["md_total"])
    if "S10" in rules:
        return _place("diff", 0.0, "md_cancelled", total)
    if rules & {"S02", "P03"}:
        return _place("diff", d["md_total"], "amount", abs(total - d["md_total"]))
    return _place("ok", d["md_total"], None, total)


def _bank(d: dict, parts: list[dict], unbanked: set[int]) -> dict:
    """The worst of what settled the invoice and of what is still open on it."""
    if d["ISCANCEL"]:
        return _place("na")
    if d["FPRMS"] in CREDIT:
        return _place("na", None, "credit")
    seen: dict[str, float] = defaultdict(float)  # state -> money
    why: dict[str, str | None] = {}
    at_bank = 0.0

    def add(state: str, reason: str | None, money: float) -> None:
        seen[state] += money
        why.setdefault(state, reason)

    for p in parts:
        money = p["AMOUNT"]
        if p["SOSOURCE"] in (1351, 1251):
            add("na", "offset", money)
        elif not p["BANKACC"]:
            add("na", "cash", money)
        elif p["returned"]:
            add("diff", "returned", money)
        elif p["matched"]:
            short = -p["diff"] * money / p["SUMAMNT"]  # one receipt can settle several invoices: each carries its share
            at_bank += money - short
            if short > 0:
                add("diff", "short", short)
            else:
                add("ok", None, money)
        elif p["PAYDOC"] in unbanked:
            add("missing", "nobank", money)
        else:
            add("wait", "cheque" if p["CHEQUENO"] else "recent", money)
    left = round(d["SUMAMNT"] - sum(p["AMOUNT"] for p in parts), 2)
    if left > 0.005:
        late = d["DUEDATE"] and d_(d["DUEDATE"]) < as_of()
        add("missing" if late else "wait", "overdue" if late else "notdue", left)
    state = next((s for s in STATES if s in seen), "na")
    return _place(state, at_bank or None, why.get(state), seen.get(state, 0.0))


def rows() -> list[dict]:
    """Every row, latest first."""
    found: dict[tuple, list[tuple[str, str]]] = defaultdict(list)
    for f in db.q(f"""SELECT rule, key, findoc, mydata_id, bank_txn_id FROM finding
                      WHERE rule IN ({', '.join(f"'{r}'" for r in RULES)}) ORDER BY id"""):
        # a second payment points at the first one's entry, which is in order: it belongs to the bank line
        at = ("txn", f["bank_txn_id"]) if f["rule"] in ("B01", "B05", "B07") else ("doc", f["findoc"]) if f["findoc"] else ("md", f["mydata_id"])
        found[at].append((f["rule"], f["key"]))
    unbanked = {k[1] for k, v in found.items() if k[0] == "doc" and any(r == "B02" for r, _ in v)}

    parts: dict[int, list[dict]] = defaultdict(list)
    for p in db.q("""SELECT m.INVDOC, m.PAYDOC, m.AMOUNT, p.SOSOURCE, p.BANKACC, p.CHEQUENO, p.SUMAMNT, count(b.bank_txn_id) AS matched,
                            coalesce(sum(b.how = 'cheque_returned'), 0) AS returned, coalesce(sum(b.diff), 0) AS diff
                     FROM TRDTRNMATCH m JOIN FINDOC p ON p.FINDOC = m.PAYDOC LEFT JOIN bank_match b ON b.findoc = p.FINDOC
                     GROUP BY m.ID ORDER BY m.ID"""):
        parts[p["INVDOC"]].append(p)

    out = []
    for d in db.q("""SELECT f.FINDOC, f.SOSOURCE, f.FPRMS, f.FINCODE, f.SUPINV, f.TRNDATE, f.DUEDATE, f.SUMAMNT, f.ISCANCEL, f.TRDR, t.NAME, t.AFM,
                            coalesce(md.mark, f.MYDATA_MARK) AS mark, md.id AS mydata_id, md.total AS md_total
                     FROM FINDOC f LEFT JOIN TRDR t ON t.TRDR = f.TRDR LEFT JOIN mydata_match mm ON mm.findoc = f.FINDOC
                     LEFT JOIN mydata_doc md ON md.id = mm.mydata_id WHERE f.SOSOURCE IN (1351, 1251)"""):
        own = found.get(("doc", d["FINDOC"]), [])
        rules = {r for r, _ in own}
        if d["ISCANCEL"] and "S03" not in rules:
            continue  # cancelled everywhere it was: nothing to follow
        settled = parts.get(d["FINDOC"], [])
        paid = [x for pay in dict.fromkeys(p["PAYDOC"] for p in settled if p["SOSOURCE"] in (1381, 1281)) for x in found.get(("doc", pay), [])]
        out.append(dict(kind="sales" if d["SOSOURCE"] == 1351 else "purchases", date=d_(d["TRNDATE"]), findoc=d["FINDOC"], bank_txn_id=None,
                        code=d["FINCODE"], supinv=d["SUPINV"], trdr=d["TRDR"], name=d["NAME"], afm=d["AFM"], mark=d["mark"], text=None,
                        books=_place("diff" if d["ISCANCEL"] else "ok", d["SUMAMNT"], "cancelled" if d["ISCANCEL"] else None, d["SUMAMNT"]),
                        mydata=_mydata(d, rules), bank=_bank(d, settled, unbanked), findings=own + paid))
    for m in db.q("""SELECT * FROM mydata_doc md WHERE cancelled = 0 AND inv_type NOT LIKE '9%'
                     AND NOT EXISTS (SELECT 1 FROM mydata_match mm WHERE mm.mydata_id = md.id)"""):
        side = "counter" if m["direction"] == "income" else "issuer"
        out.append(dict(kind="sales" if m["direction"] == "income" else "purchases", date=d_(m["issue_date"]), findoc=None, bank_txn_id=None,
                        code="-".join(x for x in (m["series"], m["aa"]) if x), supinv=None, trdr=None, name=m[f"{side}_name"], afm=m[f"{side}_afm"],
                        mark=m["mark"], text=None, books=_place("missing", gap=m["total"]), mydata=_place("ok", m["total"], gap=m["total"]),
                        bank=_place("na"), findings=found.get(("md", m["id"]), [])))
    for t in db.q("SELECT * FROM bank_txn t WHERE NOT EXISTS (SELECT 1 FROM bank_match b WHERE b.bank_txn_id = t.id)"):
        own, money = found.get(("txn", t["id"]), []), abs(t["amount"])
        out.append(dict(kind="sales" if t["amount"] > 0 else "purchases", date=d_(t["booked_on"]), findoc=None, bank_txn_id=t["id"],
                        code=None, supinv=None, trdr=None, name=t["counterparty"], afm=None, mark=None, text=t["description"],
                        books=_place("missing", gap=money), mydata=_place("na"),
                        bank=_place("ok", money, "paid_twice" if any(r == "B05" for r, _ in own) else None, money), findings=own))
    for r in out:
        states = {r[p]["state"] for p in ("books", "mydata", "bank")}
        r["status"] = next((s for s in ("missing", "diff", "wait") if s in states), "ok")
        r["link"] = {p: "nobooks" if r["books"]["state"] == "missing" and r[p]["state"] == "ok" else r[p]["state"] for p in LINKS}
    return sorted(out, key=lambda r: (r["date"], r["findoc"] or 0), reverse=True)


def triple(view: str = "problem", at: str | None = None, kind: str | None = None, month: str | None = None, q: str | None = None) -> dict:
    """The rows of one view, and the totals of every view and link over the same kind, month and search. `at` is one state of
    one link, such as "mydata-missing", and takes the place of the view."""
    todo = rows()
    if kind:
        todo = [r for r in todo if r["kind"] == kind]
    if month:
        todo = [r for r in todo if f"{r['date']:%Y-%m}" == month]
    if q and q.strip():
        want = db.fold(q.strip())
        todo = [r for r in todo if any(want in db.fold(r[k]) for k in ("code", "supinv", "name", "afm", "mark", "text"))]
    links = {p: {s: dict(n=0, amount=0.0) for s in states} for p, states in LINKS.items()}
    for r in todo:
        for p in LINKS:
            if (cell := links[p].get(r["link"][p])) is not None:
                cell["n"] += 1
                cell["amount"] = round(cell["amount"] + r[p]["gap"], 2)
    places = {p: sum(1 for r in todo if r[p]["state"] == "ok" or r[p]["amount"]) for p in ("books", "mydata", "bank")}
    counts = {v: sum(1 for r in todo if _in_view(r, v)) for v in VIEWS}
    if at:
        place, state = at.split("-")
        shown = [r for r in todo if r["link"][place] == state]
    else:
        shown = [r for r in todo if _in_view(r, view)]
    return dict(rows=shown, links=links, places=places, counts=counts)


def _in_view(r: dict, view: str) -> bool:
    return view == "all" or r["status"] == view or (view == "problem" and r["status"] in ("missing", "diff"))
