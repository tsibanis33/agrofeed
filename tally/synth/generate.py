"""The synthetic company: eighteen months of a feed mill's books, the tax authority's myDATA lists and three bank
statements, all consistent with each other, then a known set of mistakes planted on one side only.

Deterministic for a seed. Every planted mistake is written to the table `planted`, so the tests (and the badge on
the pages) can check that the reconciliation found each one."""
from __future__ import annotations

import random
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import text

from .. import db
from ..config import settings
from . import catalog as cat

HOLIDAYS = {(1, 1), (1, 6), (3, 25), (5, 1), (8, 15), (10, 28), (12, 25), (12, 26)}
# moving holidays (Clean Monday, Good Friday, Easter Monday, Whit Monday) for the years in range
MOVING = {date(2025, 6, 9), date(2026, 2, 23), date(2026, 4, 10), date(2026, 4, 13), date(2026, 6, 1)}


def bank_upper(s: str) -> str:
    """How banks print names: capitals without accents."""
    return "".join(c for c in unicodedata.normalize("NFD", s.upper()) if unicodedata.category(c) != "Mn")


def working(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in HOLIDAYS and d not in MOVING


def next_working(d: date) -> date:
    while not working(d):
        d += timedelta(days=1)
    return d


def month_end(d: date) -> date:
    n = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return n - timedelta(days=1)


def afm(rng: random.Random, valid: bool = True, first: str | None = None) -> str:
    """A Greek tax number with a correct (or deliberately wrong) check digit."""
    d = [int(first)] if first else [rng.choice([0, 0, 0, 8, 9, 1])]
    d += [rng.randint(0, 9) for _ in range(7)]
    check = sum(x * 2 ** (8 - i) for i, x in enumerate(d)) % 11 % 10
    if not valid:
        check = (check + rng.randint(1, 9)) % 10
    return "".join(map(str, d)) + str(check)


def afm_valid(v: str | None) -> bool:
    if not v or len(v) != 9 or not v.isdigit() or v == "000000000":
        return False
    d = list(map(int, v))
    return sum(x * 2 ** (8 - i) for i, x in enumerate(d[:8])) % 11 % 10 == d[8]


def iban(rng: random.Random, bank: str, country: str = "GR") -> str:
    body = bank + f"{rng.randint(0, 9999):04d}" + "".join(str(rng.randint(0, 9)) for _ in range(16))
    if country != "GR":
        body = "".join(str(rng.randint(0, 9)) for _ in range(18))
    num = "".join(str(int(c, 36)) for c in body + country + "00")
    check = 98 - int(num) % 97
    return f"{country}{check:02d}{body}"


@dataclass
class Gen:
    rng: random.Random
    as_of: date
    start: date
    trdr: list[dict] = field(default_factory=list)
    mtrl: list[dict] = field(default_factory=list)
    docs: list[dict] = field(default_factory=list)
    lines: list[dict] = field(default_factory=list)
    match: list[dict] = field(default_factory=list)
    md: list[dict] = field(default_factory=list)
    accounts: list[dict] = field(default_factory=list)
    bank: list[dict] = field(default_factory=list)
    planted: list[dict] = field(default_factory=list)
    receipts: list[dict] = field(default_factory=list)
    company: dict = field(default_factory=dict)
    seq: dict = field(default_factory=lambda: defaultdict(int))
    mark_no: int = 400001267300000

    # ---- helpers ------------------------------------------------------------------------------------------
    def nid(self, kind: str) -> int:
        self.seq[kind] += 1
        return self.seq[kind]

    def mark(self) -> str:
        self.mark_no += self.rng.randint(3, 900)
        return str(self.mark_no)

    def doc(self, sosource: int, series: str, trndate: date, trdr: int | None, **kw) -> dict:
        n = self.nid("series:" + series)
        d = dict(FINDOC=self.nid("findoc"), SOSOURCE=sosource, FPRMS=series, SERIES=series, FINCODE=f"{series}-{n:06d}",
                 TRNDATE=trndate, TRDR=trdr, NETAMNT=0.0, VATAMNT=0.0, SUMAMNT=0.0, ISCANCEL=0, FINDOCS=None, DUEDATE=None,
                 PAYMODE=None, BANKACC=None, CHEQUENO=None, CHEQUEDUE=None, SUPINV=None, COMMENTS=None, MYDATA_TYPE=None,
                 MYDATA_MARK=None, MYDATA_STATUS=None, MYDATA_CLASS=None, MYDATA_ERR=None, _num=n)
        d.update(kw)
        self.docs.append(d)
        return d

    def line(self, doc: dict, mtrl: dict, qty: float, price: float, vatprc: float) -> None:
        val = round(qty * price, 2)
        vat = round(val * vatprc / 100, 2)
        self.lines.append(dict(MTRLINES=self.nid("line"), FINDOC=doc["FINDOC"], LINENUM=sum(1 for _ in ()) + 1, MTRL=mtrl["MTRL"],
                               QTY1=qty, PRICE=price, LINEVAL=val, VATPRC=vatprc, VATAMNT=vat))
        doc["NETAMNT"] = round(doc["NETAMNT"] + val, 2)
        doc["VATAMNT"] = round(doc["VATAMNT"] + vat, 2)
        doc["SUMAMNT"] = round(doc["NETAMNT"] + doc["VATAMNT"], 2)

    def btx(self, acc: int, d: date, amount: float, desc: str, cp: str | None = None, cp_iban: str | None = None,
            ref: str | None = None, kind: str = "transfer") -> dict:
        t = dict(id=self.nid("btx"), account_id=acc, booked_on=d, amount=round(amount, 2), description=desc,
                 counterparty=cp, counterparty_iban=cp_iban, reference=ref, bank_ref=f"FT{d:%y%m%d}{self.rng.randint(10000, 99999)}",
                 kind=kind)
        self.bank.append(t)
        return t

    def plant(self, rule: str, **kw) -> None:
        self.planted.append(dict(id=len(self.planted) + 1, rule=rule, findoc=kw.get("findoc"), mydata_id=kw.get("mydata_id"),
                                 bank_txn_id=kw.get("bank_txn_id"), trdr=kw.get("trdr"), note=kw.get("note")))

    def days(self):
        d = self.start
        while d <= self.as_of:
            yield d
            d += timedelta(days=1)


def _company_name(rng, pattern, used):
    for _ in range(50):
        s = rng.choice(cat.SURNAMES)
        p = rng.choice(cat.PLACES)[0]
        name = pattern.format(s=s, f=rng.choice(cat.FIRST), p=p)
        if name not in used:
            used.add(name)
            return name
    raise RuntimeError("ran out of names")


def generate(seed: int | None = None, as_of: date | None = None, company: dict | None = None, size: float = 1.0) -> dict:
    """`company` (NAME, NAME_EN, AFM, CITY) and `size` make another, smaller company of the same trade."""
    seed = seed if seed is not None else settings.seed
    rng = random.Random(seed)
    rng2 = random.Random(seed + 1)  # for the later additions, so that the first company's story stays as it was
    company = company or dict(NAME=settings.company_name, NAME_EN=settings.company_name_en, AFM=settings.company_afm,
                              CITY=settings.company_city)
    g = Gen(rng=rng, as_of=as_of or settings.as_of, start=settings.start, company=company)
    used: set[str] = set()

    # ---- bank accounts: collections, payments, cheques ---------------------------------------------------------
    for i, (name, code, bal) in enumerate([("Όψεως εισπράξεων", "099", 420_000.0), ("Όψεως πληρωμών", "098", 96_000.0),
                                            ("Επιταγών", "097", 24_500.0)], 1):
        g.accounts.append(dict(id=i, name=name, iban=iban(rng, code), currency="EUR", opening_balance=bal,
                               opening_date=g.start - timedelta(days=1)))
    A_IN, A_OUT, A_CHQ = 1, 2, 3

    # ---- items -------------------------------------------------------------------------------------------------
    feeds = {}
    for code, el, en, price in cat.FEEDS:
        m = dict(MTRL=g.nid("mtrl"), CODE="ΖΩ-" + code, NAME=el, NAME_EN=en, MTRUNIT="ΤΝ", VATPRC=cat.FEED_VAT, MTRGROUP="Έτοιμη ζωοτροφή",
                 SODTYPE=51, PRICEW=price, PURPRICE=None)
        g.mtrl.append(m)
        feeds[code] = m
    raw = {}
    for key, _cat, _n, _c, vat, items, _f in cat.SUPPLIERS:
        for code, el, en, unit, price in items:
            if code in raw:
                continue
            group = {"TRN": "Υπηρεσία", "KWH": "Υπηρεσία", "SRV": "Υπηρεσία", "LAB": "Υπηρεσία", "INS": "Υπηρεσία",
                     "BAG": "Συσκευασία", "DSL": "Αναλώσιμο", "PMX": "Premix", "DCP": "Premix"}.get(code, "Πρώτη ύλη")
            m = dict(MTRL=g.nid("mtrl"), CODE="ΠΥ-" + code, NAME=el, NAME_EN=en, MTRUNIT=unit, VATPRC=cat.ITEM_VAT.get(code, float(vat)),
                     MTRGROUP=group, SODTYPE=52 if group == "Υπηρεσία" else 51, PRICEW=None, PURPRICE=price)
            g.mtrl.append(m)
            raw[code] = m

    # ---- customers ---------------------------------------------------------------------------------------------
    customers = []
    n_cust = max(14, round(68 * size))
    for i in range(n_cust):
        r, acc = rng.random(), 0.0
        for kind in cat.CUSTOMER_KINDS:
            acc += kind[2]
            if r <= acc:
                break
        catg, pattern, _share, tons, buys = kind
        place, irs = rng.choice(cat.PLACES)
        days = rng.choice([30, 60, 60, 90]) if catg != "Κατάστημα εφοδίων" else rng.choice([30, 60])
        behaviour = rng.choices(["ontime", "late", "slow", "cheque", "cash"], [46, 24, 5, 18, 7])[0]
        if catg in ("Πτηνοτροφία", "Χοιροτροφία", "Συνεταιρισμός") and behaviour == "cash":
            behaviour = "ontime"
        t = dict(TRDR=g.nid("trdr"), SODTYPE=13, CODE=f"30.{i + 1:04d}", NAME=_company_name(rng, pattern, used), AFM=afm(rng),
                 IRSDATA=irs, COUNTRY="GR", CITY=place, TRDCATEGORY=catg, PAYMENTDAYS=days,
                 CRDLIMIT=float(rng.choice([15, 25, 40, 60, 90, 120]) * 1000 if tons[1] > 10 else rng.choice([5, 8, 12]) * 1000),
                 IBAN=iban(rng, rng.choice(["011", "017", "014", "026"])) if rng.random() < 0.75 else None,
                 PAYMODE={"cheque": "Επιταγή", "cash": "Μετρητά"}.get(behaviour, "Έμβασμα"), ISACTIVE=1,
                 _tons=tons, _buys=buys, _beh=behaviour, _weight=rng.uniform(0.4, 1.6) * (3 if tons[1] > 10 else 1),
                 _monthly=catg == "Συνεταιρισμός", _start=g.start)
        customers.append(t)
        g.trdr.append(t)
    for name, country, city, vat in cat.FOREIGN_CUSTOMERS:
        t = dict(TRDR=g.nid("trdr"), SODTYPE=13, CODE=f"30.9{len(customers):03d}", NAME=name, AFM=vat, IRSDATA=None,
                 COUNTRY=country, CITY=city, TRDCATEGORY="Εξωτερικού (ΕΕ)", PAYMENTDAYS=30, CRDLIMIT=80_000.0,
                 IBAN=iban(rng, "", country), PAYMODE="Έμβασμα", ISACTIVE=1, _tons=(20, 26), _buys=["SHE", "DAI", "CON"],
                 _beh="ontime", _weight=0.35, _monthly=False, _start=g.start)
        customers.append(t)
        g.trdr.append(t)
    # C03: the Bulgarian customer's VAT number in the ERP is missing its country prefix and a digit
    bg = customers[-1]
    bg["AFM"] = "20451237"
    g.plant("C03", trdr=bg["TRDR"], note="intra-EU customer with a VAT number that cannot be valid")
    # C02 + S01: a new customer whose tax number was keyed wrong; every invoice to it is rejected by myDATA
    bad = dict(TRDR=g.nid("trdr"), SODTYPE=13, CODE=f"30.{n_cust + 1:04d}", NAME=_company_name(rng, "Πτηνοτροφική {s} {f} Ο.Ε.", used),
               AFM=afm(rng, valid=False), IRSDATA="Λάρισας", COUNTRY="GR", CITY="Λάρισα", TRDCATEGORY="Πτηνοτροφία",
               PAYMENTDAYS=60, CRDLIMIT=30_000.0, IBAN=None, PAYMODE="Έμβασμα", ISACTIVE=1, _tons=(8, 18), _buys=["BR2", "BR3"],
               _beh="ontime", _weight=6.0, _monthly=False, _start=g.as_of - timedelta(days=30))
    customers.append(bad)
    g.trdr.append(bad)
    g.plant("C02", trdr=bad["TRDR"], note="customer tax number with a wrong check digit")

    # ---- suppliers ---------------------------------------------------------------------------------------------
    suppliers = {}
    for i, (key, catg, pattern, country, vat, items, freq) in enumerate(cat.SUPPLIERS):
        place, irs = rng.choice(cat.PLACES)
        name = pattern if "{" not in pattern else _company_name(rng, pattern, used)
        foreign = country != "GR"
        t = dict(TRDR=g.nid("trdr"), SODTYPE=12, CODE=f"50.{i + 1:04d}", NAME=name,
                 AFM=(("NL" + "".join(str(rng.randint(0, 9)) for _ in range(9)) + "B01") if country == "NL"
                      else ("IT" + "".join(str(rng.randint(0, 9)) for _ in range(11))) if country == "IT" else afm(rng, first="0")),
                 IRSDATA=None if foreign else irs, COUNTRY=country, CITY={"NL": "Rotterdam", "IT": "Ravenna"}.get(country, place),
                 TRDCATEGORY=catg, PAYMENTDAYS={"harvest": 45, "soy": 30, "weekly": 30, "monthly": 60, "biweekly": 15,
                                                "rare": 30, "quarterly": 15}[freq],
                 CRDLIMIT=None, IBAN=iban(rng, rng.choice(["011", "017", "014", "026"]), "GR" if not foreign else country),
                 PAYMODE="Έμβασμα", EMAIL=f"logistirio@promitheftis-{i + 1:02d}.example", ISACTIVE=1, _key=key, _vat=vat, _items=items, _freq=freq, _real_afm=None)
        suppliers[key] = t
        g.trdr.append(t)
    # C02 + P08: the maintenance supplier's tax number has two digits swapped in the ERP
    maint = suppliers["maint"]
    real = maint["AFM"]
    maint["_real_afm"] = real
    swapped = real[:3] + real[4] + real[3] + real[5:]
    if swapped == real or afm_valid(swapped):
        swapped = real[:8] + str((int(real[8]) + 3) % 10)
    maint["AFM"] = swapped
    g.plant("C02", trdr=maint["TRDR"], note="supplier tax number with two digits swapped")

    # ---- sales -------------------------------------------------------------------------------------------------
    weights = [c["_weight"] for c in customers]
    pending_notes: dict[int, list[dict]] = defaultdict(list)
    sales: list[dict] = []
    for d in g.days():
        if not working(d):
            continue
        season = 1.0 + 0.12 * (d.month in (1, 2, 3, 11, 12)) - 0.1 * (d.month in (7, 8))
        price_idx = 1.06 + 0.04 * ((d - g.start).days / 365)
        today = rng.choices([3, 4, 5, 6, 7], [1, 3, 4, 3, 1])[0] if season > 0.95 else rng.choice([2, 3, 4, 5])
        for _ in range(today if size == 1.0 else max(1, round(today * size))):
            c = rng.choices(customers, weights)[0]
            if d < c["_start"]:
                continue
            lo, hi = c["_tons"]
            foreign = c["COUNTRY"] != "GR"
            series = "ΔΑ" if c["_monthly"] else ("ΤΕΠ" if foreign else "ΤΔΑ")
            if c["_monthly"]:
                doc = g.doc(1151, series, d, c["TRDR"], MYDATA_TYPE="9.3", _cust=c)
            else:
                doc = g.doc(1351, series, d, c["TRDR"], MYDATA_TYPE="1.2" if foreign else "1.1",
                            MYDATA_CLASS="E3_561_005" if foreign else "E3_561_001",
                            DUEDATE=d + timedelta(days=c["PAYMENTDAYS"]), PAYMODE=c["PAYMODE"], _cust=c)
            for code in rng.sample(c["_buys"], k=min(len(c["_buys"]), rng.choice([1, 1, 2]))):
                m = feeds[code]
                qty = round(rng.uniform(lo, hi) / (1 if code != "CON" else 3), 1 if code != "CON" else 2)
                price = round(m["PRICEW"] * price_idx * rng.uniform(0.96, 1.03), 2)
                g.line(doc, m, qty, price, 0.0 if foreign else m["VATPRC"])
            if c["_monthly"]:
                pending_notes[c["TRDR"]].append(doc)
            else:
                sales.append(doc)
        # monthly invoices for the delivery notes of the month, on the last working day
        if d == max(x for x in (month_end(d) - timedelta(days=k) for k in range(7)) if working(x)) or d == g.as_of:
            if d == g.as_of and d != month_end(d):
                continue
            for trdr, notes in list(pending_notes.items()):
                notes_m = [n for n in notes if n["TRNDATE"].month == d.month and n["TRNDATE"].year == d.year]
                if not notes_m:
                    continue
                c = next(x for x in customers if x["TRDR"] == trdr)
                inv = g.doc(1351, "ΤΙΜ", d, trdr, MYDATA_TYPE="1.1", MYDATA_CLASS="E3_561_001",
                            DUEDATE=d + timedelta(days=c["PAYMENTDAYS"]), PAYMODE=c["PAYMODE"], _cust=c,
                            COMMENTS="Δελτία: " + ", ".join(n["FINCODE"] for n in notes_m))
                for n in notes_m:
                    n["FINDOCS"] = inv["FINDOC"]
                    for ln in [x for x in g.lines if x["FINDOC"] == n["FINDOC"]]:
                        g.line(inv, next(m for m in g.mtrl if m["MTRL"] == ln["MTRL"]), ln["QTY1"], ln["PRICE"], ln["VATPRC"])
                    notes.remove(n)
                sales.append(inv)

    # credit limits: what a customer usually owes, with headroom; a few were never raised as the farm grew
    sold = defaultdict(float)
    for x in g.docs:
        if x["SOSOURCE"] in (1351, 1151) and x["FPRMS"] != "ΤΙΜ":
            sold[x["TRDR"]] += x["SUMAMNT"]
    months = max(1.0, (g.as_of - g.start).days / 30.4)
    for c in customers:
        usual = sold[c["TRDR"]] / months * (c["PAYMENTDAYS"] / 30 + 1)
        c["CRDLIMIT"] = float(max(5000, round(usual * (0.6 if rng.random() < 0.08 else 2.4), -4)))

    # S08: delivery notes of a past month left without an invoice (an invoice is due by the 15th of the next month)
    coop_notes = [n for n in g.docs if n["SOSOURCE"] == 1151 and n["FINDOCS"] is None]
    for n in coop_notes:  # still open at the data date: this month's notes are fine, older ones are late
        if n["TRNDATE"] < date(g.as_of.year, g.as_of.month, 1) - timedelta(days=0) and g.as_of.day > 15:
            g.plant("S08", findoc=n["FINDOC"], trdr=n["TRDR"], note="delivery note not invoiced by the 15th")
    late_invoice = [s for s in sales if s["FPRMS"] == "ΤΙΜ" and date(2026, 10, 1) <= s["TRNDATE"] <= date(2026, 10, 31)]
    if late_invoice:  # undo one October monthly invoice: its notes stay uninvoiced
        inv = late_invoice[0]
        sales.remove(inv)
        g.docs.remove(inv)
        g.lines = [ln for ln in g.lines if ln["FINDOC"] != inv["FINDOC"]]
        for n in g.docs:
            if n["SOSOURCE"] == 1151 and n["FINDOCS"] == inv["FINDOC"]:
                n["FINDOCS"] = None
                g.plant("S08", findoc=n["FINDOC"], trdr=n["TRDR"], note="delivery note not invoiced by the 15th")

    # D02: one monthly invoice bills more tonnes than its delivery notes carried (a quantity keyed again by hand)
    wrong_inv = None
    monthly = [s for s in sales if s["FPRMS"] == "ΤΙΜ" and s["TRNDATE"] >= settings.receipts_from]
    if monthly:
        inv = rng2.choice(monthly)
        ln = next(x for x in g.lines if x["FINDOC"] == inv["FINDOC"])
        more = round(rng2.uniform(1.0, 3.0), 1)
        ln["QTY1"] = round(ln["QTY1"] + more, 2)
        val = round(ln["QTY1"] * ln["PRICE"], 2)
        dv, dt = round(val - ln["LINEVAL"], 2), round(val * ln["VATPRC"] / 100 - ln["VATAMNT"], 2)
        ln["LINEVAL"], ln["VATAMNT"] = val, round(ln["VATAMNT"] + dt, 2)
        inv["NETAMNT"], inv["VATAMNT"] = round(inv["NETAMNT"] + dv, 2), round(inv["VATAMNT"] + dt, 2)
        inv["SUMAMNT"] = round(inv["NETAMNT"] + inv["VATAMNT"], 2)
        wrong_inv = inv["FINDOC"]
        g.plant("D02", findoc=inv["FINDOC"], trdr=inv["TRDR"])

    # credit notes: volume discounts and returns, linked to the invoice they correct
    credits = []
    for s in list(sales):
        if rng.random() < 0.03 and s["TRNDATE"] < g.as_of - timedelta(days=5):
            c = s["_cust"]
            cn = g.doc(1351, "ΠΤΕ", s["TRNDATE"] + timedelta(days=rng.randint(2, 20)), s["TRDR"], MYDATA_TYPE="5.1",
                       MYDATA_CLASS=s["MYDATA_CLASS"], FINDOCS=s["FINDOC"], _cust=c, COMMENTS="Έκπτωση όγκου / επιστροφή")
            if cn["TRNDATE"] > g.as_of:
                g.docs.remove(cn)
                continue
            ln = next(x for x in g.lines if x["FINDOC"] == s["FINDOC"])
            g.line(cn, next(m for m in g.mtrl if m["MTRL"] == ln["MTRL"]), round(ln["QTY1"] * rng.uniform(0.04, 0.15), 1) or min(0.5, ln["QTY1"]),
                   ln["PRICE"], ln["VATPRC"])
            credits.append(cn)
    # S09: a credit note that names no invoice
    orphan = credits[-3] if len(credits) >= 3 else credits[-1]
    orphan["FINDOCS"] = None
    g.plant("S09", findoc=orphan["FINDOC"], trdr=orphan["TRDR"])

    # ---- purchases ---------------------------------------------------------------------------------------------
    purchases: list[dict] = []
    sup_no: dict[str, int] = defaultdict(lambda: rng.randint(800, 6000))

    def buy(s: dict, d: date, scale: float = 1.0) -> dict:
        foreign = s["COUNTRY"] != "GR"
        sup_no[s["_key"]] += rng.randint(1, 40)
        supinv = (f"INV-{d.year}-{sup_no[s['_key']]:05d}" if foreign
                  else f"{rng.choice(['ΤΔΑ', 'ΤΙΜ', 'Α'])}-{sup_no[s['_key']]}")
        doc = g.doc(1251, "ΕΔΑ" if foreign else "ΑΓΟ", d, s["TRDR"], DUEDATE=d + timedelta(days=s["PAYMENTDAYS"]),
                    PAYMODE="Έμβασμα", SUPINV=supinv, MYDATA_TYPE="14.1" if foreign else "1.1",
                    MYDATA_CLASS="E3_102_001" if s["TRDCATEGORY"] not in ("Μεταφορές", "Ενέργεια", "Καύσιμα", "Συντήρηση",
                                                                         "Αναλύσεις", "Ασφάλιστρα", "Συσκευασία") else "E3_585_016",
                    _sup=s)
        for code, _el, _en, unit, price in rng.sample(s["_items"], k=min(len(s["_items"]), rng.choice([1, 1, 2]))):
            m = raw[code]
            qty = {"ΤΝ": rng.uniform(24, 120), "ΚΙΛ": rng.uniform(800, 2400), "ΤΕΜ": rng.uniform(5000, 20000) if code == "BAG" else rng.choice([1, 1, 2]),
                   "ΔΡΟΜ": rng.randint(4, 14), "KWh": rng.uniform(140_000, 260_000), "ΛΙΤ": rng.uniform(1500, 4500)}[unit] * scale
            if code in ("LAB",):
                qty = rng.randint(20, 60)
            if code == "SOY":
                qty = rng.uniform(120, 260)
            if code == "SOL":
                qty = rng.uniform(8, 24)
            qty = round(qty, 0 if unit in ("ΤΕΜ", "ΔΡΟΜ", "KWh", "ΛΙΤ") else 2)
            g.line(doc, m, qty, round(price * rng.uniform(0.95, 1.06), 4 if price < 5 else 2), 0.0 if foreign else m["VATPRC"])
        purchases.append(doc)
        return doc

    for d in g.days():
        if not working(d):
            continue
        for s in suppliers.values():
            f = s["_freq"]
            p = {"weekly": 0.2, "biweekly": 0.1, "monthly": 0.05, "rare": 0.012, "quarterly": 0.0,
                 "soy": 0.03, "harvest": 0.35 if d.month in (6, 7, 9, 10, 11) else 0.04}[f]
            if f == "quarterly" and d.day <= 3 and d.month in (1, 4, 7, 10) and not any(
                    x["TRDR"] == s["TRDR"] and x["TRNDATE"].month == d.month and x["TRNDATE"].year == d.year for x in purchases):
                buy(s, d)
            elif f == "monthly" and s["_key"] == "power" and d == next_working(date(d.year, d.month, 5)):
                buy(s, d)
            elif f != "quarterly" and s["_key"] != "power" and rng.random() < p:
                buy(s, d)

    # supplier credit notes (price differences, moisture penalties on grain)
    for p in list(purchases):
        if p["COUNTRY"] if False else False:
            pass
    for p in [x for x in purchases if x["_sup"]["_key"].startswith("grain") and rng.random() < 0.06]:
        s = p["_sup"]
        sup_no[s["_key"]] += 1
        cn = g.doc(1251, "ΠΙΣ", p["TRNDATE"] + timedelta(days=rng.randint(3, 25)), p["TRDR"], MYDATA_TYPE="5.1",
                   MYDATA_CLASS="E3_102_001", FINDOCS=p["FINDOC"], SUPINV=f"ΠΤ-{sup_no[s['_key']]}", _sup=s,
                   COMMENTS="Έκπτωση υγρασίας")
        if cn["TRNDATE"] > g.as_of:
            g.docs.remove(cn)
            continue
        ln = next(x for x in g.lines if x["FINDOC"] == p["FINDOC"])
        g.line(cn, next(m for m in g.mtrl if m["MTRL"] == ln["MTRL"]), round(ln["QTY1"] * 0.02, 2), ln["PRICE"], ln["VATPRC"])
        purchases.append(cn)

    # ---- myDATA, clean ------------------------------------------------------------------------------------------
    comp_afm = company["AFM"]
    rate_of = {m["MTRL"]: m["VATPRC"] for m in g.mtrl}

    def channel(d: date) -> str:
        return "provider" if d >= settings.einvoice_from else "erp"

    def own_vat(doc: dict) -> float:
        """The VAT the buyer accounts for on an intra-EU purchase: each line at its item's rate."""
        return round(sum(ln["LINEVAL"] * rate_of[ln["MTRL"]] / 100 for ln in g.lines if ln["FINDOC"] == doc["FINDOC"]), 2)

    def md_income(doc: dict) -> dict:
        c = doc["_cust"]
        m = dict(id=g.nid("md"), direction="income", mark=g.mark(), inv_type=doc["MYDATA_TYPE"], issuer_afm=comp_afm,
                 issuer_name=company["NAME"], counter_afm=c["AFM"], counter_name=c["NAME"], counter_country=c["COUNTRY"],
                 series=doc["SERIES"], aa=str(doc["_num"]), issue_date=doc["TRNDATE"], net=doc["NETAMNT"], vat=doc["VATAMNT"],
                 total=doc["SUMAMNT"], classified=1 if doc["MYDATA_TYPE"] != "9.3" else 0,
                 classification=doc["MYDATA_CLASS"], cancelled=0, related_mark=None, channel=channel(doc["TRNDATE"]))
        g.md.append(m)
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"] = m["mark"], "Εστάλη"
        doc["_md"] = m
        return m

    for doc in [x for x in g.docs if x["SOSOURCE"] in (1351, 1151)]:
        md_income(doc)
    for doc in [x for x in g.docs if x["SOSOURCE"] == 1351 and x["FPRMS"] == "ΠΤΕ" and x["FINDOCS"]]:
        rel = next(x for x in g.docs if x["FINDOC"] == doc["FINDOCS"])
        doc["_md"]["related_mark"] = rel.get("MYDATA_MARK")

    def md_expense(doc: dict, **over) -> dict:
        s = doc["_sup"]
        foreign = s["COUNTRY"] != "GR"
        m = dict(id=g.nid("md"), direction="expense", mark=g.mark(), inv_type=doc["MYDATA_TYPE"],
                 issuer_afm=s["_real_afm"] or s["AFM"], issuer_name=s["NAME"], counter_afm=comp_afm, counter_name=company["NAME"],
                 counter_country="GR", series=doc["SUPINV"].rsplit("-", 1)[0], aa=doc["SUPINV"].rsplit("-", 1)[1],
                 issue_date=doc["TRNDATE"],
                 net=doc["NETAMNT"], vat=doc["VATAMNT"] if not foreign else own_vat(doc),
                 total=doc["SUMAMNT"] if not foreign else doc["NETAMNT"], classified=1, classification=doc["MYDATA_CLASS"],
                 cancelled=0, related_mark=None, channel=None)
        m.update(over)
        g.md.append(m)
        doc["_md"] = m
        # the accountant imported the supplier's MARK for most documents; our own 14.1 always carries it
        if foreign or rng.random() < 0.6:
            doc["MYDATA_MARK"] = m["mark"]
        doc["MYDATA_STATUS"] = "Εστάλη" if foreign else "Χαρακτηρίστηκε"
        return m

    for doc in purchases:
        md_expense(doc)

    # ---- planted mistakes on sales and purchases (before payments, so that payments follow what the books say) ---
    recent = [s for s in sales if s["TRNDATE"] >= date(2026, 9, 1) and s["FPRMS"] == "ΤΔΑ" and s["TRDR"] != bad["TRDR"]]
    rng.shuffle(recent)

    def take(pool, k=1):
        out = []
        while pool and len(out) < k:
            out.append(pool.pop())
        return out

    # S01: the invalid-tax-number customer, every invoice rejected
    for doc in [s for s in sales if s["TRDR"] == bad["TRDR"]]:
        g.md.remove(doc["_md"])
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"] = None, "Σφάλμα"
        doc["MYDATA_ERR"] = "Μη έγκυρος ΑΦΜ λήπτη (counterpart vatNumber)"
        doc["_md"] = None
        g.plant("S01", findoc=doc["FINDOC"], trdr=doc["TRDR"], note="rejected by myDATA: invalid counterpart VAT")
    # S01 also: two invoices whose transmission failed on a connection timeout and were never resent
    for doc in take(recent, 2):
        g.md.remove(doc["_md"])
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"], doc["MYDATA_ERR"], doc["_md"] = None, "Σφάλμα", "Λήξη χρόνου σύνδεσης (timeout)", None
        g.plant("S01", findoc=doc["FINDOC"], trdr=doc["TRDR"], note="transmission failed, never resent")
    # S02: invoice edited in the ERP after it was sent: myDATA holds the old amounts
    for doc in take(recent, 2):
        m = doc["_md"]
        delta = round(rng.choice([-1, 1]) * rng.uniform(150, 900), 2)
        m["net"] = round(m["net"] + delta, 2)
        m["vat"] = round(m["net"] * doc["VATAMNT"] / doc["NETAMNT"], 2)
        m["total"] = round(m["net"] + m["vat"], 2)
        g.plant("S02", findoc=doc["FINDOC"], mydata_id=m["id"], note="edited after transmission")
    # S03: cancelled in the ERP, still valid in myDATA (no cancellation sent)
    for doc in take([s for s in recent if s["TRNDATE"] >= g.as_of - timedelta(days=40)], 2):
        recent.remove(doc) if doc in recent else None
        doc["ISCANCEL"] = 1
        g.plant("S03", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"], note="cancelled in the books only")
    # S05: sent and accepted, but the MARK never came back into the ERP
    for doc in take(recent, 2):
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"] = None, "Σε αναμονή"
        g.plant("S05", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"])
    # S06: income classification not sent
    for doc in take(recent, 3):
        doc["_md"]["classified"], doc["_md"]["classification"] = 0, None
        g.plant("S06", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"])
    # S07: digital delivery note not transmitted
    notes = [n for n in g.docs if n["SOSOURCE"] == 1151 and n["TRNDATE"] >= date(2026, 11, 1) and n.get("_md")]
    rng.shuffle(notes)
    for n in notes[:2]:
        g.md.remove(n["_md"])
        n["MYDATA_MARK"], n["MYDATA_STATUS"], n["MYDATA_ERR"], n["_md"] = None, "Δεν εστάλη", None, None
        g.plant("S07", findoc=n["FINDOC"], trdr=n["TRDR"])
    # S04: in myDATA, not in the books (deleted from the ERP after it was transmitted)
    c = rng.choice([x for x in customers if x["COUNTRY"] == "GR" and not x["_monthly"] and x is not bad])
    ghost_no = g.nid("series:ΤΔΑ")
    net = round(rng.uniform(3000, 9000), 2)
    m = dict(id=g.nid("md"), direction="income", mark=g.mark(), inv_type="1.1", issuer_afm=comp_afm, issuer_name=company["NAME"],
             counter_afm=c["AFM"], counter_name=c["NAME"], counter_country="GR", series="ΤΔΑ", aa=str(ghost_no),
             issue_date=g.as_of - timedelta(days=33), net=net, vat=round(net * cat.FEED_VAT / 100, 2), total=round(net * (1 + cat.FEED_VAT / 100), 2),
             classified=1, classification="E3_561_001", cancelled=0, related_mark=None, channel="provider")
    g.md.append(m)
    g.plant("S04", mydata_id=m["id"], trdr=c["TRDR"])
    # S11: the provider's connection was down for a morning; two invoices went out from the ERP and were never reissued
    for doc in take([s for s in recent if s.get("_md") and not s["ISCANCEL"]], 2):
        recent.remove(doc)
        doc["_md"]["channel"] = "erp"
        g.plant("S11", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"], trdr=doc["TRDR"])

    # ---- delivery notes: what the customers confirmed on receipt (recorded since the company got ready for phase B) ---
    by_doc = defaultdict(list)
    for ln in g.lines:
        by_doc[ln["FINDOC"]].append(ln)
    sent = [n for n in g.docs if n["SOSOURCE"] == 1151 and n.get("_md") and n["TRNDATE"] >= settings.receipts_from
            and n["TRNDATE"] <= g.as_of - timedelta(days=settings.receipt_grace_days + 2)]
    rng2.shuffle(sent)
    untouched = [n for n in sent if n["FINDOCS"] != wrong_inv]
    silent = take(untouched, 2)  # D03: nobody confirmed the receipt
    short = take([n for n in untouched if n["FINDOCS"]], 1) + take([n for n in untouched if not n["FINDOCS"]], 1)  # D01
    for n in silent:
        g.plant("D03", findoc=n["FINDOC"], trdr=n["TRDR"])
    for n in sent:
        if n in silent:
            continue
        for i, ln in enumerate(by_doc[n["FINDOC"]], 1):
            less = round(rng2.uniform(0.3, 1.2), 1) if n in short and i == 1 else 0.0
            g.receipts.append(dict(id=g.nid("receipt"), mark=n["_md"]["mark"], linenum=i, qty=round(ln["QTY1"] - min(less, ln["QTY1"] / 2), 2),
                                   received_on=n["TRNDATE"] + timedelta(days=rng2.choice([0, 0, 1]))))
        if n in short:
            g.plant("D01", findoc=n["FINDOC"], trdr=n["TRDR"])

    precent = [p for p in purchases if p["TRNDATE"] >= date(2026, 9, 1) and p["FPRMS"] == "ΑΓΟ" and p["_sup"]["_key"] != "maint"]
    rng.shuffle(precent)
    # P02: booked, but the supplier never transmitted it
    for doc in take(precent, 2):
        g.md.remove(doc["_md"])
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"], doc["_md"] = None, "Χωρίς MARK", None
        g.plant("P02", findoc=doc["FINDOC"], trdr=doc["TRDR"])
    # P03: the supplier transmitted other amounts than the invoice in the books
    for doc in take(precent, 2):
        m = doc["_md"]
        m["vat"] = round(m["vat"] + rng.choice([-1, 1]) * rng.uniform(40, 260), 2)
        m["total"] = round(m["net"] + m["vat"], 2)
        g.plant("P03", findoc=doc["FINDOC"], mydata_id=m["id"], trdr=doc["TRDR"])
    # P04: booked but not classified in myDATA
    for doc in take(precent, 5):
        doc["_md"]["classified"], doc["_md"]["classification"] = 0, None
        doc["MYDATA_STATUS"] = "Εκκρεμεί χαρακτηρισμός"
        g.plant("P04", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"], trdr=doc["TRDR"])
    # P05: one supplier invoice booked twice
    src = take(precent, 1)[0]
    dup = g.doc(1251, "ΑΓΟ", src["TRNDATE"] + timedelta(days=6), src["TRDR"], DUEDATE=src["DUEDATE"] + timedelta(days=6),
                PAYMODE="Έμβασμα", SUPINV=src["SUPINV"], MYDATA_TYPE="1.1", MYDATA_CLASS=src["MYDATA_CLASS"],
                MYDATA_STATUS="Χωρίς MARK", _sup=src["_sup"], _nopay=True)
    for ln in [x for x in g.lines if x["FINDOC"] == src["FINDOC"]]:
        g.line(dup, next(m for m in g.mtrl if m["MTRL"] == ln["MTRL"]), ln["QTY1"], ln["PRICE"], ln["VATPRC"])
    purchases.append(dup)
    g.plant("P05", findoc=dup["FINDOC"], trdr=dup["TRDR"], note=f"same supplier invoice as {src['FINCODE']}")
    # P06: our own intra-EU acquisition (14.1) never transmitted
    eu = [p for p in purchases if p["FPRMS"] == "ΕΔΑ" and p["TRNDATE"] >= date(2026, 10, 1)]
    if eu:
        doc = eu[-1]
        g.md.remove(doc["_md"])
        doc["MYDATA_MARK"], doc["MYDATA_STATUS"], doc["_md"] = None, "Δεν εστάλη", None
        g.plant("P06", findoc=doc["FINDOC"], trdr=doc["TRDR"])
    # P01: in myDATA, never booked (one large grain invoice, one transport, one diesel, one sacks)
    for key in ("grain1", "truck1", "diesel", "sacks"):
        s = suppliers[key]
        sup_no[key] += 3
        code, _el, _en, unit, price = s["_items"][0]
        qty = {"ΤΝ": 96.0, "ΔΡΟΜ": 9, "ΛΙΤ": 3200, "ΤΕΜ": 12000}[unit]
        net = round(qty * price, 2)
        m = dict(id=g.nid("md"), direction="expense", mark=g.mark(), inv_type="1.1", issuer_afm=s["AFM"], issuer_name=s["NAME"],
                 counter_afm=comp_afm, counter_name=company["NAME"], counter_country="GR", series="ΤΔΑ", aa=str(sup_no[key]),
                 issue_date=g.as_of - timedelta(days=rng.randint(12, 40)), net=net, vat=round(net * raw[code]["VATPRC"] / 100, 2),
                 total=round(net * (1 + raw[code]["VATPRC"] / 100), 2), classified=0, classification=None, cancelled=0,
                 related_mark=None, channel=None)
        g.md.append(m)
        g.plant("P01", mydata_id=m["id"], trdr=s["TRDR"])
    # P07: a supplier credit note in myDATA that the books do not have
    s = suppliers["grain2"]
    net = round(rng.uniform(600, 1800), 2)
    m = dict(id=g.nid("md"), direction="expense", mark=g.mark(), inv_type="5.1", issuer_afm=s["AFM"], issuer_name=s["NAME"],
             counter_afm=comp_afm, counter_name=company["NAME"], counter_country="GR", series="ΠΤ", aa=str(sup_no["grain2"] + 7),
             issue_date=g.as_of - timedelta(days=21), net=net, vat=round(net * 0.13, 2), total=round(net * 1.13, 2), classified=0,
             classification=None, cancelled=0, related_mark=None, channel=None)
    g.md.append(m)
    g.plant("P07", mydata_id=m["id"], trdr=s["TRDR"])
    # P08: the maintenance supplier's invoices, booked under the swapped tax number
    for doc in [p for p in purchases if p["TRDR"] == maint["TRDR"]]:
        g.plant("P08", findoc=doc["FINDOC"], mydata_id=doc["_md"]["id"], trdr=maint["TRDR"])

    # ---- collections ----------------------------------------------------------------------------------------------
    cust_by = {c["TRDR"]: c for c in customers}
    open_inv: dict[int, list[dict]] = defaultdict(list)
    for s in sorted([x for x in g.docs if x["SOSOURCE"] == 1351 and x["ISCANCEL"] == 0], key=lambda x: x["TRNDATE"]):
        if s["FPRMS"] == "ΠΤΕ":
            if s["FINDOCS"]:
                g.match.append(dict(ID=g.nid("match"), PAYDOC=s["FINDOC"], INVDOC=s["FINDOCS"], AMOUNT=s["SUMAMNT"]))
            continue
        s["_open"] = s["SUMAMNT"] - sum(x["AMOUNT"] for x in g.match if x["INVDOC"] == s["FINDOC"])
        open_inv[s["TRDR"]].append(s)
    # credit notes may come after; recompute opens after all credit matches
    credit_by_inv = defaultdict(float)
    for x in g.match:
        credit_by_inv[x["INVDOC"]] += x["AMOUNT"]
    for lst in open_inv.values():
        for s in lst:
            s["_open"] = round(s["SUMAMNT"] - credit_by_inv[s["FINDOC"]], 2)

    cheques_out = []
    for trdr, invs in open_inv.items():
        c = cust_by[trdr]
        beh = c["_beh"]
        # group invoices into payment batches: by month of issue
        batches: dict[tuple, list[dict]] = defaultdict(list)
        for s in invs:
            batches[(s["TRNDATE"].year, s["TRNDATE"].month)].append(s)
        for (y, mth), group in sorted(batches.items()):
            due = max(s["DUEDATE"] for s in group)
            delay = {"ontime": rng.randint(-5, 6), "late": rng.randint(10, 45), "slow": rng.randint(40, 120),
                     "cheque": rng.randint(-3, 10), "cash": rng.randint(0, 20)}[beh]
            payday = due + timedelta(days=delay)
            if not working(payday):
                payday = next_working(payday)
            if payday > g.as_of:
                continue
            amount = round(sum(s["_open"] for s in group), 2)
            if amount <= 0:
                continue
            partial = beh in ("late", "slow") and rng.random() < 0.15
            if partial:
                amount = round(amount * rng.choice([0.4, 0.5, 0.6]), -1)
            if beh == "cash" and amount >= settings.cash_limit:
                mode = "Έμβασμα"  # cash only for small amounts, like the law says
            else:
                mode = {"cheque": "Επιταγή", "cash": "Μετρητά"}.get(beh, "Έμβασμα")
            if c["COUNTRY"] != "GR":
                mode = "Έμβασμα"
            book = payday + timedelta(days=rng.choice([0, 0, 1, 1, 2]))
            if not working(book):
                book = next_working(book)
            if book > g.as_of:
                book = payday
            kw = dict(SUMAMNT=amount, NETAMNT=amount, PAYMODE=mode, _cust=c)
            if mode == "Επιταγή":
                chq_due = payday + timedelta(days=rng.choice([30, 45, 60, 90]))
                kw.update(BANKACC=A_CHQ, CHEQUENO=f"{rng.randint(10_000_000, 99_999_999)}", CHEQUEDUE=chq_due)
                book = payday
            elif mode == "Έμβασμα":
                kw.update(BANKACC=A_IN)
            col = g.doc(1381, "ΕΙΣ", book, trdr, **kw)
            # allocate FIFO
            left = amount
            for s in group:
                take_amt = round(min(left, s["_open"]), 2)
                if take_amt <= 0:
                    break
                g.match.append(dict(ID=g.nid("match"), PAYDOC=col["FINDOC"], INVDOC=s["FINDOC"], AMOUNT=take_amt))
                s["_open"] = round(s["_open"] - take_amt, 2)
                left = round(left - take_amt, 2)
            if mode == "Έμβασμα":
                ref = rng.choices([group[0]["FINCODE"], c["CODE"], "", f"ΕΞΟΦΛΗΣΗ {group[0]['FINCODE']}"], [3, 2, 3, 2])[0]
                col["_btx"] = g.btx(A_IN, payday, amount, f"ΕΙΣΕΡΧ. ΕΜΒΑΣΜΑ {bank_upper(c['NAME'])}", bank_upper(c["NAME"]),
                                    c["IBAN"] or iban(rng, "011", c["COUNTRY"]), ref or None)
            elif mode == "Επιταγή":
                cheques_out.append(col)

    # cheques reach the bank on their due date
    for col in cheques_out:
        if col["CHEQUEDUE"] <= g.as_of:
            d = col["CHEQUEDUE"] if working(col["CHEQUEDUE"]) else next_working(col["CHEQUEDUE"])
            if d <= g.as_of:
                col["_btx"] = g.btx(A_CHQ, d, col["SUMAMNT"], f"ΚΑΤΑΘΕΣΗ ΕΠΙΤΑΓΗΣ ΑΡ. {col['CHEQUENO']}", None, None,
                                    col["CHEQUENO"], kind="cheque")

    # ---- payments to suppliers --------------------------------------------------------------------------------------
    pay_open: dict[int, list[dict]] = defaultdict(list)
    for p in sorted([x for x in purchases if not x.get("_nopay")], key=lambda x: x["TRNDATE"]):
        if p["FPRMS"] == "ΠΙΣ":
            g.match.append(dict(ID=g.nid("match"), PAYDOC=p["FINDOC"], INVDOC=p["FINDOCS"], AMOUNT=p["SUMAMNT"]))
            continue
        pay_open[p["TRDR"]].append(p)
    pcredit = defaultdict(float)
    for x in g.match:
        pcredit[x["INVDOC"]] += x["AMOUNT"]
    sup_by = {s["TRDR"]: s for s in suppliers.values()}
    for trdr, invs in pay_open.items():
        s = sup_by[trdr]
        for p in invs:
            p["_open"] = round(p["SUMAMNT"] - pcredit[p["FINDOC"]], 2)
        batches = defaultdict(list)
        for p in invs:
            batches[(p["DUEDATE"].year, p["DUEDATE"].month, p["DUEDATE"].day > 15)].append(p)
        for _k, group in sorted(batches.items()):
            payday = next_working(max(p["DUEDATE"] for p in group) + timedelta(days=rng.randint(-2, 4)))
            if payday > g.as_of:
                continue
            amount = round(sum(p["_open"] for p in group), 2)
            if amount <= 0:
                continue
            mode = "Μετρητά" if s["_key"] == "diesel" and amount < settings.cash_limit else "Έμβασμα"
            pay = g.doc(1281, "ΠΛΗ", payday, trdr, SUMAMNT=amount, NETAMNT=amount, PAYMODE=mode,
                        BANKACC=A_OUT if mode == "Έμβασμα" else None, _sup=s)
            for p in group:
                g.match.append(dict(ID=g.nid("match"), PAYDOC=pay["FINDOC"], INVDOC=p["FINDOC"], AMOUNT=p["_open"]))
                p["_open"] = 0.0
            if mode == "Έμβασμα":
                ref = " ".join(p["SUPINV"] for p in group[:3])
                pay["_btx"] = g.btx(A_OUT, payday, -amount, f"ΕΞΕΡΧ. ΕΜΒΑΣΜΑ ΠΡΟΣ {bank_upper(s['NAME'])}", bank_upper(s["NAME"]), s["IBAN"], ref)
                g.btx(A_OUT, payday, -(1.2 if s["COUNTRY"] == "GR" else 2.5), "ΠΡΟΜΗΘΕΙΑ ΕΜΒΑΣΜΑΤΟΣ", None, None, pay["_btx"]["bank_ref"], kind="fee")

    # ---- payroll, social security, VAT, rent of silo, own transfers, fees ---------------------------------------------
    d = date(g.start.year, g.start.month, 1)
    while d <= g.as_of:
        me = month_end(d)
        pay_d = next_working(me - timedelta(days=2)) if me - timedelta(days=2) <= g.as_of else None
        if pay_d and pay_d <= g.as_of:
            amt = round(rng.uniform(61_000, 66_000) * (1.5 if d.month == 12 else 1), 2)
            gl = g.doc(1412, "ΓΕΝ", pay_d, None, SUMAMNT=-amt, NETAMNT=-amt, BANKACC=A_OUT, PAYMODE="Έμβασμα",
                       COMMENTS="Μισθοδοσία μηνός")
            gl["_btx"] = g.btx(A_OUT, pay_d, -amt, "ΜΑΖΙΚΗ ΠΛΗΡΩΜΗ ΜΙΣΘΟΔΟΣΙΑΣ", None, None, f"ΜΙΣΘ {d:%m/%Y}", kind="payroll")
        efka_d = next_working(month_end(me + timedelta(days=1)) - timedelta(days=3))
        if efka_d <= g.as_of:
            amt = round(rng.uniform(27_000, 30_000), 2)
            gl = g.doc(1412, "ΓΕΝ", efka_d, None, SUMAMNT=-amt, NETAMNT=-amt, BANKACC=A_OUT, PAYMODE="Έμβασμα",
                       COMMENTS=f"Εισφορές e-ΕΦΚΑ {d:%m/%Y}")
            gl["_btx"] = g.btx(A_OUT, efka_d, -amt, "ΠΛΗΡΩΜΗ e-ΕΦΚΑ ΡΦ", None, None, f"RF{rng.randint(10**18, 10**19 - 1)}", kind="tax")
        # monthly account fees and the ERP entry that books them
        fee_d = me if me <= g.as_of else None
        if fee_d:
            fee_d = fee_d if working(fee_d) else next_working(fee_d - timedelta(days=3))
            for acc in g.accounts:
                g.btx(acc["id"], fee_d, -rng.choice([8.0, 12.0, 15.0]), "ΣΥΝΔΡΟΜΗ ΔΙΑΧΕΙΡΙΣΗΣ ΛΟΓΑΡΙΑΣΜΟΥ", None, None, None, kind="fee")
            if d.month in (3, 6, 9, 12):
                t = g.btx(A_IN, fee_d, round(rng.uniform(15, 60), 2), "ΠΙΣΤΩΤΙΚΟΙ ΤΟΚΟΙ", None, None, None, kind="interest")
                g.doc(1412, "ΓΕΝ", fee_d, None, SUMAMNT=t["amount"], NETAMNT=t["amount"], BANKACC=A_IN, COMMENTS=f"Πιστωτικοί τόκοι {d.month:02d}/{d.year}")
        d = me + timedelta(days=1)

    # VAT payments: computed from the books, paid on the last working day of the next month
    vat_by_month = defaultdict(float)
    for x in g.docs:
        if x["ISCANCEL"]:
            continue
        if x["SOSOURCE"] == 1351:
            vat_by_month[(x["TRNDATE"].year, x["TRNDATE"].month)] += -x["VATAMNT"] if x["FPRMS"] == "ΠΤΕ" else x["VATAMNT"]
        elif x["SOSOURCE"] == 1251:
            vat_by_month[(x["TRNDATE"].year, x["TRNDATE"].month)] -= -x["VATAMNT"] if x["FPRMS"] == "ΠΙΣ" else x["VATAMNT"]
    carry = 0.0
    for (y, mth), v in sorted(vat_by_month.items()):
        due = month_end(month_end(date(y, mth, 1)) + timedelta(days=1))
        while not working(due):
            due -= timedelta(days=1)
        v = round(v + carry, 2)
        if v <= 0:
            carry = v
            continue
        carry = 0.0
        if due <= g.as_of:
            gl = g.doc(1412, "ΓΕΝ", due, None, SUMAMNT=-v, NETAMNT=-v, BANKACC=A_OUT, PAYMODE="Έμβασμα", COMMENTS=f"Καταβολή ΦΠΑ {mth:02d}/{y}")
            gl["_btx"] = g.btx(A_OUT, due, -v, "ΠΛΗΡΩΜΗ ΦΟΡΟΥ ΑΑΔΕ ΡΦ", None, None, f"RF{rng.randint(10**18, 10**19 - 1)}", kind="tax")

    # own transfers: keep the payments account above a floor, sweep the cheques account into collections monthly
    _fund_and_sweep(g, A_IN, A_OUT, A_CHQ)

    # ---- planted mistakes on the bank side ---------------------------------------------------------------------------
    cols = [x for x in g.docs if x["SOSOURCE"] == 1381 and x.get("_btx") and x["TRNDATE"] >= date(2026, 8, 1) and x["PAYMODE"] == "Έμβασμα"]
    rng.shuffle(cols)
    # B03: the customer's bank kept a fee: less arrived than the ERP receipt says
    for col in cols[:2]:
        t = col["_btx"]
        t["amount"] = round(t["amount"] - rng.choice([7.5, 12.0, 15.0, 20.0]), 2)
        g.plant("B03", findoc=col["FINDOC"], bank_txn_id=t["id"], trdr=col["TRDR"])
    # B02: a receipt in the ERP that never arrived at the bank
    for col in [c for c in cols[2:] if c["TRNDATE"] <= g.as_of - timedelta(days=7)][:2]:
        g.bank.remove(col["_btx"])
        col["_btx"] = None
        g.plant("B02", findoc=col["FINDOC"], trdr=col["TRDR"])
    # B01: money in the bank that the books do not have: oldest open invoices of a late payer, paid in one transfer
    candidates = [c for c in customers if c["_beh"] in ("late", "slow") and c["IBAN"] and c["COUNTRY"] == "GR"]
    rng.shuffle(candidates)
    n_b01 = 0
    for c in candidates:
        opens = sorted([s for s in open_inv[c["TRDR"]] if s["_open"] > 0 and s["DUEDATE"] < g.as_of], key=lambda s: s["TRNDATE"])
        if not opens:
            continue
        chosen = opens[: rng.choice([1, 2])]
        amt = round(sum(s["_open"] for s in chosen), 2)
        t = g.btx(A_IN, next_working(g.as_of - timedelta(days=rng.randint(3, 12))), amt, f"ΕΙΣΕΡΧ. ΕΜΒΑΣΜΑ {bank_upper(c['NAME'])}",
                  bank_upper(c["NAME"]), c["IBAN"], rng.choice([None, "ΕΞΟΦΛΗΣΗ"]))
        g.plant("B01", bank_txn_id=t["id"], trdr=c["TRDR"], note="suggest: " + ", ".join(s["FINCODE"] for s in chosen))
        n_b01 += 1
        if n_b01 == 3:
            break
    # B01 also: a deposit that names nobody (unknown payer)
    t = g.btx(A_IN, next_working(g.as_of - timedelta(days=6)), 1840.0, "ΚΑΤΑΘΕΣΗ ΜΕΤΡΗΤΩΝ ΣΕ ΚΑΤΑΣΤΗΜΑ", None, None, None, kind="deposit")
    g.plant("B01", bank_txn_id=t["id"], note="cash deposited at a branch, payer unknown")
    # B05: a supplier paid twice
    pays = [x for x in g.docs if x["SOSOURCE"] == 1281 and x.get("_btx") and x["TRNDATE"] >= date(2026, 9, 1)]
    p = rng.choice(pays)
    t0 = p["_btx"]
    t = g.btx(A_OUT, next_working(t0["booked_on"] + timedelta(days=3)), t0["amount"], t0["description"], t0["counterparty"],
              t0["counterparty_iban"], t0["reference"])
    g.btx(A_OUT, t["booked_on"], -1.2, "ΠΡΟΜΗΘΕΙΑ ΕΜΒΑΣΜΑΤΟΣ", None, None, t["bank_ref"], kind="fee")
    g.plant("B05", findoc=p["FINDOC"], bank_txn_id=t["id"], trdr=p["TRDR"])
    # B06: a cheque returned unpaid; the books still count it as collected
    deposited = [x for x in cheques_out if x.get("_btx") and x["CHEQUEDUE"] >= date(2026, 9, 1)]
    col = rng.choice(deposited)
    t = g.btx(A_CHQ, next_working(col["_btx"]["booked_on"] + timedelta(days=2)), -col["SUMAMNT"],
              f"ΕΠΙΣΤΡΟΦΗ ΑΠΛΗΡΩΤΗΣ ΕΠΙΤΑΓΗΣ ΑΡ. {col['CHEQUENO']}", None, None, col["CHEQUENO"], kind="cheque_return")
    g.plant("B06", findoc=col["FINDOC"], bank_txn_id=t["id"], trdr=col["TRDR"])
    # B07: a down payment to a grain merchant, on the bank, not in the books
    s = suppliers["grain3"]
    t = g.btx(A_OUT, next_working(g.as_of - timedelta(days=9)), -25_000.0, f"ΕΞΕΡΧ. ΕΜΒΑΣΜΑ ΠΡΟΣ {bank_upper(s['NAME'])}", bank_upper(s["NAME"]),
              s["IBAN"], "ΠΡΟΚΑΤΑΒΟΛΗ ΚΑΛΑΜΠΟΚΙ")
    g.btx(A_OUT, t["booked_on"], -1.2, "ΠΡΟΜΗΘΕΙΑ ΕΜΒΑΣΜΑΤΟΣ", None, None, t["bank_ref"], kind="fee")
    g.plant("B07", bank_txn_id=t["id"], trdr=s["TRDR"])
    # C04 and C01: cash above the limit, one collection and one payment
    c = rng.choice([x for x in customers if x["_beh"] == "cash"] or customers[:5])
    opens = [s for s in open_inv[c["TRDR"]] if s["_open"] > settings.cash_limit]
    if not opens:
        opens = [s for s in open_inv[c["TRDR"]] if s["_open"] > 0] or [s for lst in open_inv.values() for s in lst if s["_open"] >= 600]
    s0 = opens[0]
    amt = max(round(s0["_open"], 2), 620.0) if s0["_open"] >= settings.cash_limit else 620.0
    amt = min(amt, s0["_open"]) if s0["_open"] >= settings.cash_limit else s0["_open"]
    col = g.doc(1381, "ΕΙΣ", next_working(g.as_of - timedelta(days=15)), s0["TRDR"], SUMAMNT=amt, NETAMNT=amt, PAYMODE="Μετρητά",
                _cust=cust_by[s0["TRDR"]])
    g.match.append(dict(ID=g.nid("match"), PAYDOC=col["FINDOC"], INVDOC=s0["FINDOC"], AMOUNT=amt))
    s0["_open"] = round(s0["_open"] - amt, 2)
    g.plant("C04", findoc=col["FINDOC"], trdr=col["TRDR"])
    sd = suppliers["diesel"]
    opens = [p for p in pay_open[sd["TRDR"]] if p.get("_open", 0) > settings.cash_limit] or \
        [p for k, lst in pay_open.items() for p in lst if p.get("_open", 0) > settings.cash_limit and sup_by[k]["COUNTRY"] == "GR"]
    if opens:
        p0 = opens[0]
        sd = sup_by[p0["TRDR"]]
        pay = g.doc(1281, "ΠΛΗ", next_working(g.as_of - timedelta(days=4)), sd["TRDR"], SUMAMNT=p0["_open"], NETAMNT=p0["_open"],
                    PAYMODE="Μετρητά", _sup=sd)
        g.match.append(dict(ID=g.nid("match"), PAYDOC=pay["FINDOC"], INVDOC=p0["FINDOC"], AMOUNT=p0["_open"]))
        p0["_open"] = 0.0
        g.plant("C01", findoc=pay["FINDOC"], trdr=sd["TRDR"])

    # bank charges booked once a month per account, from the statement
    fees = defaultdict(float)
    for t in g.bank:
        if t["kind"] == "fee":
            fees[(t["account_id"], t["booked_on"].year, t["booked_on"].month)] += t["amount"]
    for (acc, y, mth), v in sorted(fees.items()):
        me = month_end(date(y, mth, 1))
        if me > g.as_of:
            continue  # the current month's charges are booked when the month closes
        g.doc(1412, "ΓΕΝ", min(me, g.as_of), None, SUMAMNT=round(v, 2), NETAMNT=round(v, 2), BANKACC=acc,
              COMMENTS=f"Τραπεζικά έξοδα {mth:02d}/{y}", _fees=(acc, y, mth))

    # B04: bank charges of two months never booked
    fee_docs = [x for x in g.docs if x.get("_fees") and x["_fees"][1:] in ((2026, 9), (2026, 10)) and x["_fees"][0] == A_OUT]
    for x in fee_docs:
        g.docs.remove(x)
        g.plant("B04", note=f"bank charges {x['_fees'][2]:02d}/{x['_fees'][1]} account {x['_fees'][0]} not booked")

    # ---- write --------------------------------------------------------------------------------------------------------
    for i, ln in enumerate(g.lines):
        ln["LINENUM"] = None
    line_no = defaultdict(int)
    for ln in g.lines:
        line_no[ln["FINDOC"]] += 1
        ln["LINENUM"] = line_no[ln["FINDOC"]]
    _write(g)
    return {"customers": len(customers), "suppliers": len(suppliers), "documents": len(g.docs), "lines": len(g.lines),
            "mydata": len(g.md), "bank_lines": len(g.bank), "planted": len(g.planted)}


def _fund_and_sweep(g: Gen, a_in: int, a_out: int, a_chq: int) -> None:
    """Walk the payments account day by day; when it would fall under the floor, move money from collections that
    morning. The cheques account is emptied into collections on the first working day of each month."""
    floor, top = 60_000.0, 180_000.0
    acc = {a["id"]: a for a in g.accounts}
    by_day: dict[date, float] = defaultdict(float)
    for t in g.bank:
        if t["account_id"] == a_out:
            by_day[t["booked_on"]] += t["amount"]
    bal = acc[a_out]["opening_balance"]
    d = g.start
    while d <= g.as_of:
        out = by_day.get(d, 0.0)
        if working(d) and bal + out < floor:
            amt = float(-(-(top - (bal + out)) // 10_000) * 10_000)
            ref = "ΜΕΤΑΦΟΡΑ"
            g.btx(a_in, d, -amt, f"ΜΕΤΑΦΟΡΑ ΣΕ ΛΟΓ. {acc[a_out]['iban'][-6:]}", bank_upper(g.company["NAME"]), acc[a_out]["iban"], ref, kind="own")
            g.btx(a_out, d, amt, f"ΜΕΤΑΦΟΡΑ ΑΠΟ ΛΟΓ. {acc[a_in]['iban'][-6:]}", bank_upper(g.company["NAME"]), acc[a_in]["iban"], ref, kind="own")
            bal += amt
        bal += out
        d += timedelta(days=1)
    bal = acc[a_chq]["opening_balance"]
    chq = sorted([t for t in g.bank if t["account_id"] == a_chq], key=lambda t: t["booked_on"])
    d = date(g.start.year, g.start.month, 1)
    i = 0
    while d <= g.as_of:
        sweep_d = next_working(d)
        while i < len(chq) and chq[i]["booked_on"] < sweep_d:
            bal += chq[i]["amount"]
            i += 1
        if sweep_d <= g.as_of and bal > 25_000:
            amt = round(bal - 20_000, 2)
            g.btx(a_chq, sweep_d, -amt, f"ΜΕΤΑΦΟΡΑ ΣΕ ΛΟΓ. {acc[a_in]['iban'][-6:]}", bank_upper(g.company["NAME"]), acc[a_in]["iban"], "ΜΕΤΑΦΟΡΑ", kind="own")
            g.btx(a_in, sweep_d, amt, f"ΜΕΤΑΦΟΡΑ ΑΠΟ ΛΟΓ. {acc[a_chq]['iban'][-6:]}", bank_upper(g.company["NAME"]), acc[a_chq]["iban"], "ΜΕΤΑΦΟΡΑ", kind="own")
            bal -= amt
        d = month_end(d) + timedelta(days=1)


def _clean(rows: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]


def _write(g: Gen) -> None:
    for t in g.trdr:
        t.setdefault("EMAIL", f"info@pelatis-{t['TRDR']:03d}.example")
    tables = [
        ("COMPANY", [dict(COMPANY=1, NAME=g.company["NAME"], NAME_EN=g.company["NAME_EN"], AFM=g.company["AFM"], IRSDATA="ΦΑΕ " + g.company["CITY"],
                          CITY=g.company["CITY"])]),
        ("TRDR", _clean(g.trdr)), ("MTRL", _clean(g.mtrl)), ("FINDOC", _clean(sorted(g.docs, key=lambda x: x["FINDOC"]))),
        ("MTRLINES", _clean(g.lines)), ("TRDTRNMATCH", _clean(g.match)), ("mydata_doc", _clean(g.md)), ("delivery_receipt", g.receipts),
        ("bank_account", g.accounts), ("bank_txn", sorted(g.bank, key=lambda t: (t["booked_on"], t["id"]))), ("planted", g.planted),
    ]
    with db.write() as conn:
        db.create_schema()
        for name, rows in tables:
            if not rows:
                continue
            cols = list(rows[0].keys())
            conn.execute(text(f"INSERT INTO {name} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"), rows)
