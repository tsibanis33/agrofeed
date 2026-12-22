"""What an accountant found while working a day with the pages (December 2026): one test for each point."""
import csv
import io
import re
import sqlite3
from datetime import timedelta

import pytest

from tally import db
from tally.config import settings
from tally.domain import recon, views, work


@pytest.fixture(autouse=True)
def clean(seeded, client):
    def wipe():
        client.cookies.clear()
        for cid in db.client_ids():
            with db.client(cid), db.write() as c:
                c.exec_driver_sql("DELETE FROM finding_state")
                c.exec_driver_sql("DELETE FROM export_batch")
    wipe()
    yield
    wipe()


def rows(client, url="/api/v1/entries.csv"):
    return list(csv.DictReader(io.StringIO(client.get(url).text.lstrip("\ufeff")), delimiter=";"))


def entry(rule, **kw):
    return next(e for e in work.entries() if e["rule"] == rule and all(e[k] == v for k, v in kw.items()))


# 1. two companies open in two tabs
def test_what_a_page_sends_goes_to_the_company_it_shows(client):
    page = client.get("/c/1/entries").text
    client.get("/c/2/")  # the other tab: the cookie now says 2
    assert client.cookies["client"] == "2"
    action = re.search(r'action="([^"]+/entries/approve)"', page)[1]
    r = client.post(action)
    assert r.status_code == 303 and r.headers["location"].startswith("/c/1/")
    approved = {}
    for cid in ("1", "2"):
        with db.client(cid):
            approved[cid] = db.scalar("SELECT count(*) FROM finding_state")
    assert approved["1"] > 0 and approved["2"] == 0


def test_every_address_on_a_page_names_the_company(client):
    client.cookies.set("client", "2")
    for path in ("/", "/findings", "/entries", "/c/2/vat", "/c/2/month/2026-11", "/chase", "/bank", "/receivables"):
        for url in re.findall(r'(?:href|action)="(/[^"]*)"', client.get(path).text):
            assert url.startswith(("/c/2/", "/static/", "/api/docs")), (path, url)
    assert client.get("/c/99/").status_code == 404 and client.get("/c/2").status_code == 200


# 2. one entry, one export
def test_an_entry_is_exported_once(client):
    client.post("/entries/approve")
    waiting = {r["entry"] for r in rows(client)}
    made = client.post("/entries/export").headers["location"].split("made=")[1]
    assert waiting and rows(client) == [] and {r["entry"] for r in rows(client, f"/api/v1/entries.csv?batch={made}")} == waiting
    assert client.post("/entries/export").headers["location"] == "/entries"  # pressed twice
    recon.run()
    client.post("/entries/approve")
    assert rows(client) == [] and len(work.exports()) == 1
    before = client.get(f"/api/v1/entries.csv?batch={made}").text
    with db.write() as c:  # booked in the ERP: the finding goes, the file stays as it was
        saved = db.q("SELECT * FROM finding")
        c.exec_driver_sql("DELETE FROM finding WHERE rule = 'B04'")
    assert client.get(f"/api/v1/entries.csv?batch={made}").text == before
    recon.run()
    assert len(db.q("SELECT 1 FROM finding")) == len(saved)
    client.post("/entries/cancel-export", data={"batch": made})
    assert {r["entry"] for r in rows(client)} == waiting and client.get(f"/api/v1/entries.csv?batch={made}").status_code == 404


# 3. no invoice in hand, no entry
@pytest.mark.parametrize("rule", ["P01", "P07"])
def test_an_entry_waits_for_its_document(client, rule):
    e = entry(rule)
    r = client.post("/findings/decide", json={"items": [{"key": e["key"], "status": "approved"}]})
    assert r.status_code == 409 and "παραληφθεί" in r.json()["why"] and entry(rule, key=e["key"])["status"] == "open"
    assert any(e["mark"] in g["body_el"] for g in work.chase())
    assert client.post(f"/finding/{e['key']}", data={"status": "approved", "received": ["0", "1"]}).status_code == 303
    assert e["key"] in {r["entry"] for r in rows(client)} and not any(e["mark"] in g["body_el"] for g in work.chase())
    r = client.post(f"/finding/{e['key']}", data={"status": "approved", "received": "0"})
    assert r.status_code == 409 and 'role="alert"' in r.text and entry(rule, key=e["key"])["received"]


# 4. an explained difference does not hold the month
def test_a_month_with_everything_explained_is_ready(client):
    month = next(v["month"] for v in reversed(recon.vat_months()) if abs(v["diff"]) > 1)
    assert not work.month_file(month)["ready"]
    keys = [f["key"] for f in views.findings(month=month) if f["area"] in ("sales", "purchases", "delivery")]
    client.post("/findings/decide", json={"items": [{"key": k, "status": "explained"} for k in keys]})
    m = work.month_file(month)
    assert m["left"] == 0 and m["ready"] == (abs(m["rc_left"]) <= 1) and "έτοιμο" in client.get(f"/month/{month}").text
    client.post("/findings/decide", json={"items": [{"key": keys[0], "status": "open"}]})
    assert not work.month_file(month)["ready"]


def test_accepting_the_months_own_finding_accepts_the_difference():
    f = views.findings(rule="V01")[0]
    month = str(f["ref_date"])[:7]
    work.set_state(f["key"], "explained", "", "Χρονικές διαφορές")
    m = work.month_file(month)
    assert (m["left"], m["rc_left"]) == (0, 0) and abs(m["vat"]["diff"]) + abs(m["vat"]["rc_diff"]) > 1


# 5. a letter never asks for a day that has gone
def test_letters_ask_for_a_day_ahead(monkeypatch):
    late = 0
    for day in (settings.as_of, settings.as_of + timedelta(days=15), settings.as_of + timedelta(days=16), settings.as_of + timedelta(days=60)):
        monkeypatch.setattr(settings, "as_of", day)
        for g in work.chase():
            assert g["ask_by"] > day and f"{g['ask_by']:%d/%m/%Y}" in g["body_el"] and f"{g['ask_by']:%d/%m/%Y}" in g["body_en"]
            assert ("τροποποιητική" in g["body_el"]) == g["late"] == (g["deadline"] < day)
            late += g["late"]
    assert late


# 6. cash: a payment is ours to add back, a receipt is not; "above 500", item (b)
def test_cash_received_and_cash_paid_are_not_the_same_finding():
    source = {f["rule"]: {db.scalar("SELECT SOSOURCE FROM FINDOC WHERE FINDOC = :d", d=x["findoc"]) for x in views.findings(rule=f["rule"])}
              for f in views.findings(rules=("C01", "C04"))}
    assert source == {"C01": {1281}, "C04": {1381}}
    assert "(β)" in work.RULES["C01"].basis_el and "άνω των 500" in work.RULES["C01"].el and "δεν επηρεάζεται" in work.RULES["C04"].action_el


# 7 and 8. accounts by kind and rate, and what the ERP needs to trace the invoice
def test_purchase_entries_say_what_was_bought_and_from_which_invoice(client):
    for e in work.entries():
        if e["wait"] == "document":
            client.post("/entries/received", data={"key": e["key"]})
    client.post("/entries/approve")
    es = {e["key"]: e for e in work.entries() if e["mark"]}
    seen = set()
    for r in (r for r in rows(client) if r["entry"] in es):
        e = es[r["entry"]]
        assert r["reference"] == e["number"] and r["mark"] == e["mark"] and r["tax_number"] == e["afm"]
        if r["account"].startswith("54."):
            seen.add(r["account"])
            net = sum(x["debit"] + x["credit"] for x in e["lines"] if x["account"][:2] in ("20", "24", "61", "62", "64"))
            assert r["account"] == f"54.00.20.{int(r['vat_rate']):02d}" and abs(net * int(r["vat_rate"]) / 100 - e["total"] + net) < 0.06
    assert len(seen) == 3
    cat = {t["TRDR"]: t["TRDCATEGORY"] for t in db.q("SELECT TRDR, TRDCATEGORY FROM TRDR")}
    assert {x["account"] for e in es.values() if cat[e["trdr"]] == "Συσκευασία" for x in e["lines"]} >= {"24.02.00"}


# 9. the customer of an unknown deposit can be chosen
def test_choose_the_customer_of_an_unknown_deposit(client):
    e = entry("B01", wait="partner")
    customer, supplier = (db.one("SELECT * FROM TRDR WHERE SODTYPE = :s ORDER BY TRDR LIMIT 1", s=s) for s in (13, 12))
    assert f'<option value="{customer["TRDR"]}"' in client.get(f"/finding/{e['key']}").text
    for bad in (supplier["TRDR"], 999999):
        assert client.post(f"/finding/{e['key']}", data={"status": "open", "partner": bad}).status_code == 409
    assert client.post(f"/finding/{e['key']}", data={"status": "approved", "partner": "0"}).status_code == 409
    assert client.post(f"/finding/{e['key']}", data={"status": "approved", "partner": customer["TRDR"]}).status_code == 303
    assert customer["CODE"] in {r["account"] for r in rows(client) if r["entry"] == e["key"]}
    assert e["key"] in {f["key"] for f in views.findings(trdr=customer["TRDR"])}
    client.post("/entries/export")
    r = client.post(f"/finding/{e['key']}", data={"status": "approved", "partner": "0"})
    assert r.status_code == 409 and "εξαχθεί" in r.text


def test_charges_need_no_customer(client):
    e = entry("B04")
    row = next(r for r in client.get("/entries").text.split("<tr") if f"/finding/{e['key']}\"" in r)
    assert "να οριστεί" not in row


# 10. one mistake, one finding
def test_a_wrong_supplier_tax_number_is_one_finding(client):
    fs = views.findings(rule="P08")
    planted = db.q("SELECT DISTINCT trdr FROM planted WHERE rule = 'P08'")
    assert len(fs) == len(planted) == 1
    n = db.scalar("SELECT count(*) FROM planted WHERE rule = 'P08'")
    assert len(views.shows_in(fs[0]["key"])) == n > 1 and fs[0]["trdr"] not in {f["trdr"] for f in views.findings(rule="C02")}
    assert views.kpis()["findings"] == len(views.findings()) == sum(a["n"] for a in views.by_area().values())
    child = db.one("SELECT key FROM finding WHERE cause = :k AND findoc IS NOT NULL", k=fs[0]["key"])["key"]
    assert client.get(f"/finding/{child}").headers["location"].endswith(fs[0]["key"])
    client.post("/findings/decide", json={"items": [{"key": fs[0]["key"], "status": "fixed"}]})
    assert views.findings(key=child)[0]["status"] == "fixed"


# 11. what a decision means
def test_approval_is_for_entries_and_a_fix_that_did_not_hold_shows(client):
    f = views.findings(rule="P05")[0]
    r = client.post("/findings/decide", json={"items": [{"key": f["key"], "status": "approved"}]})
    assert r.status_code == 409 and 'value="approved"' not in client.get(f"/finding/{f['key']}?panel=1").text
    for status in ("waiting", "fixed"):
        assert client.post("/findings/decide", json={"items": [{"key": f["key"], "status": status}]}).status_code == 200
    assert not views.findings(key=f["key"])[0]["again"]
    recon.run()
    assert views.findings(key=f["key"])[0]["again"] and "βρέθηκε ξανά" in client.get("/findings?rule=P05").text


# 12. the columns add up
def test_what_is_owed_to_a_supplier_adds_up_across_the_row():
    ps = views.payables()
    for p in ps:
        assert abs(p["overdue"] + p["due_7"] + p["due_8_14"] + p["due_30"] + p["later"] - p["balance"]) < 0.02, p["name"]
        assert abs(p["overdue"] + p["due_7"] + p["due_8_14"] - p["due_14"]) < 0.02
    assert any(p["due_8_14"] for p in ps)


# 13. cheques and what only myDATA has
def test_search_finds_cheques_and_documents_only_in_mydata(client):
    d = db.one("SELECT FINDOC, CHEQUENO FROM FINDOC WHERE CHEQUENO IS NOT NULL ORDER BY FINDOC DESC LIMIT 1")
    assert f"/doc/{d['FINDOC']}" in {x["href"] for x in client.get("/quick", params={"q": d["CHEQUENO"]}).json()}
    e = entry("P01")
    for q in (e["number"], e["number"].replace("-", " "), e["number"].split("-")[1], e["mark"]):
        assert f"/finding/{e['key']}" in {x["href"] for x in client.get("/quick", params={"q": q}).json()}, q
        assert f"/finding/{e['key']}" in client.get("/search", params={"q": q}).text, q


# 14. the return as the form has it
def test_the_form_agrees_with_the_books_and_carries_the_credit():
    forms, credit = work.vat_forms(), 0.0
    months = {v["month"]: v for v in recon.vat_months()}
    assert set(forms) == set(months)
    for month in sorted(forms):
        c, v = forms[month], months[month]
        assert abs(c["337"] - c["387"] - v["payable_books"]) < 0.02, month
        assert abs(c["384"] - v["rc_books"]) < 0.02 and abs(c["381"] - v["in_books"]) < 0.02
        assert c["401"] == credit and not (c["470"] and c["480"]) and not (c["502"] and c["511"])
        assert abs(c["511"] - c["502"] - (c["480"] - c["470"] - c["401"])) < 0.01
        credit = c["502"]
    assert any(c["401"] > 0 for c in forms.values())  # a credit did pass to the next month


def test_a_credit_is_not_called_payable(client):
    v = next(v for v in reversed(recon.vat_months()) if v["payable_books"] < 0)
    page = client.get(f"/month/{v['month']}").text
    assert "Πιστωτικό υπόλοιπο, βιβλία" in page and "Προς απόδοση, βιβλία" not in page
    assert "προς απόδοση -" not in " ".join(f["msg_el"] for f in views.findings(rule="V01")) + str(views.obligations())


def test_payroll_tax_is_of_the_month_before_the_social_security_return():
    texts = " ".join(o["el"] for o in views.obligations())
    assert "ΑΠΔ e-ΕΦΚΑ μισθοδοσίας 11/2026" in texts and "ΦΜΥ μισθοδοσίας 10/2026" in texts


# databases made before these columns existed
def test_an_older_database_keeps_its_decisions(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""CREATE TABLE finding_state (key TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'open', assignee TEXT, note TEXT, updated TEXT);
                         CREATE TABLE finding (id INTEGER PRIMARY KEY, key TEXT NOT NULL);
                         INSERT INTO finding_state VALUES ('P02-d1', 'explained', 'Μαρία', 'σημείωση', '2026-12-01 10:00');""")
    old.close()
    original, eng = db.engine, db.make_engine(f"sqlite:///{path}")
    db.use(eng)
    try:
        assert db.one("SELECT * FROM finding_state") == dict(key="P02-d1", status="explained", assignee="Μαρία", note="σημείωση", updated="2026-12-01 10:00",
                                                             partner=None, received=None, exported=None, again=None)
        assert db.q("SELECT cause FROM finding") == [] and work.exports() == []
    finally:
        db.use(original)
        eng.dispose()
