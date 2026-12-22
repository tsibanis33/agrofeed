"""What follows a finding: the month's file, the letters to suppliers, the entries, the delivery notes, a supplier's
statement, the decisions people record, and several companies side by side."""
import csv
import io

import pytest

from tally import db
from tally.config import settings
from tally.domain import views, work
from tally.domain.recon import run, vat_months


@pytest.fixture(autouse=True)
def _first_company_in_greek(client):
    """The client is shared by all tests and keeps cookies: start and end with none."""
    client.cookies.clear()
    yield
    client.cookies.clear()


def test_vat_sits_on_the_items_and_the_reverse_charge_follows_them(seeded):
    rate = {r["CODE"]: r["VATPRC"] for r in db.q("SELECT CODE, VATPRC FROM MTRL")}
    assert (rate["ΕΜ-PAS"], rate["ΔΑ-KWH"], rate["ΕΠ-DET"], rate["ΔΑ-INS"]) == (13.0, 6.0, 24.0, 0.0)
    assert db.scalar("""SELECT count(*) FROM MTRLINES l JOIN MTRL m ON m.MTRL = l.MTRL JOIN FINDOC f ON f.FINDOC = l.FINDOC
                        JOIN TRDR t ON t.TRDR = f.TRDR
                        WHERE f.SOSOURCE IN (1351, 1251) AND l.VATPRC <> CASE t.COUNTRY WHEN 'GR' THEN m.VATPRC ELSE 0 END""") == 0
    own = db.scalar("""SELECT sum(l.LINEVAL * m.VATPRC / 100) FROM MTRLINES l JOIN MTRL m ON m.MTRL = l.MTRL JOIN FINDOC f ON f.FINDOC = l.FINDOC
                       JOIN TRDR t ON t.TRDR = f.TRDR WHERE f.SOSOURCE = 1251 AND t.COUNTRY <> 'GR' AND f.ISCANCEL = 0""")
    assert own > 0 and abs(sum(r["rc_books"] for r in vat_months()) - own) < 0.5


def test_an_invoice_sent_from_the_erp_counts_only_after_the_provider_became_mandatory(seeded):
    found = {f["findoc"] for f in views.findings(rule="S11")}
    assert found and found == {p["findoc"] for p in db.q("SELECT findoc FROM planted WHERE rule = 'S11'")}
    early = db.scalar("SELECT count(*) FROM mydata_doc WHERE channel = 'erp' AND issue_date <= :d", d=settings.einvoice_erp_until.isoformat())
    assert early > 100  # the year before: sent from the ERP, and rightly so


def test_delivery_notes_loaded_received_invoiced(seeded, client):
    d = work.deliveries()
    assert d["notes"] >= d["confirmed"] > 0
    rules = {f["rule"] for f in views.findings(area="delivery")}
    assert rules == {p["rule"] for p in db.q("SELECT rule FROM planted WHERE rule LIKE 'D%'")} != set()
    for f in views.findings(rule="D01"):
        rows = [r for r in d["rows"] if r["FINDOC"] == f["findoc"] and r["diff"]]
        assert rows and abs(sum(r["diff"] * r["PRICE"] for r in rows) - f["amount"]) < 0.02
    assert client.get("/deliveries").status_code == 200


def test_the_rows_of_a_month_add_up_to_its_vat_difference(seeded):
    months = vat_months()
    assert any(abs(v["diff"]) > 1 for v in months)
    for v in months:
        m = work.month_file(v["month"])
        assert abs(sum(r["effect"] for r in m["rows"]) - v["diff"]) < 0.02, v["month"]
        assert abs(sum(r["effect"] for r in m["rc_rows"]) - v["rc_diff"]) < 0.02, v["month"]
        assert (m["left"], m["rc_left"]) == (v["diff"], v["rc_diff"])  # nothing explained yet
        assert m["ready"] == (abs(m["left"]) <= 1 and abs(m["rc_left"]) <= 1 and not m["blocking"])
    assert any(work.month_file(v["month"])["ready"] for v in months)  # the quiet months of the year before


def test_the_return_is_due_on_the_last_working_day_of_the_next_month():
    assert str(work.vat_deadline("2026-11")) == "2026-12-31" and str(work.vat_deadline("2026-12")) == "2027-01-29"
    assert str(work.vat_deadline("2026-04")) == "2026-05-29"  # the 30th and 31st fall on a weekend


@pytest.mark.parametrize("path", ["/month/2026-13", "/month/abc", "/month/1999-01", "/finding/nothing", "/finding/S01-d999999",
                                  "/api/v1/month/2026-1.csv"])
def test_wrong_addresses_are_not_found(client, path):
    assert client.get(path).status_code in (404, 422)


def test_a_decision_stays_when_the_reconciliation_runs_again(seeded, client):
    f = views.findings(rule="P02")[0]
    month = str(f["ref_date"])[:7]
    r = client.post(f"/finding/{f['key']}", data={"status": "explained", "assignee": "Μαρία", "note": "=Ο προμηθευτής το έστειλε 2/12"})
    assert r.status_code == 303
    run()
    g = views.findings(key=f["key"])[0]
    assert (g["status"], g["assignee"]) == ("explained", "Μαρία") and g["id"] is not None
    assert f["key"] not in {x["key"] for x in work.month_file(month)["blocking"]}
    page = client.get(f"/finding/{f['key']}").text
    assert "Μαρία" in page and 'value="explained" checked' in page
    text = client.get(f"/api/v1/month/{month}.csv").text
    assert "explained;Μαρία;'=Ο προμηθευτής" in text  # a note that looks like a formula stays text in Excel
    client.post(f"/finding/{f['key']}", data={"status": "open", "assignee": "", "note": ""})
    assert views.findings(key=f["key"])[0]["status"] == "open" and db.scalar("SELECT count(*) FROM finding_state") == 0


def test_finding_keys_are_unique_and_stable(seeded):
    keys = [r["key"] for r in db.q("SELECT key FROM finding")]
    assert len(keys) == len(set(keys))
    run()
    assert sorted(keys) == sorted(r["key"] for r in db.q("SELECT key FROM finding"))


def test_every_entry_balances_and_only_approved_ones_are_exported(seeded, client):
    es = work.entries()
    assert {e["rule"] for e in es} >= {"B01", "B04", "B06", "B07", "P01", "P07"}
    for e in es:
        assert abs(sum(x["debit"] for x in e["lines"]) - sum(x["credit"] for x in e["lines"])) < 0.005, e["key"]
    assert len(client.get("/api/v1/entries.csv").text.splitlines()) == 1
    assert client.post("/entries/approve").status_code == 303
    es = work.entries()
    assert {e["key"] for e in es if e["status"] == "approved"} == {e["key"] for e in es if not e["wait"]}
    assert {e["wait"] for e in es} == {None, "partner", "document"}
    rows = list(csv.DictReader(io.StringIO(client.get("/api/v1/entries.csv").text.lstrip("\ufeff")), delimiter=";"))
    assert {r["entry"] for r in rows} == {e["key"] for e in es if not e["wait"]}
    total = lambda k: sum(float(r[k].replace(",", ".") or 0) for r in rows)  # noqa: E731
    assert abs(total("debit") - total("credit")) < 0.005 and "—" not in {r["account"] for r in rows}
    body = client.get("/entries").text.split("<tbody>")[1]
    assert body.count("Εγκρίθηκε") == len(rows and {r["entry"] for r in rows}) and "ελλιπής" in body and "λείπει το παραστατικό" in body
    with db.write() as c:
        c.exec_driver_sql("DELETE FROM finding_state")


def test_letters_to_suppliers_name_every_document_and_a_date(seeded, client):
    groups = work.chase()
    assert groups and {r for g in groups for r in g["rules"]} <= set(work.CHASE)
    for g in groups:
        for i in g["items"]:
            assert i["number"] in g["body_el"] and i["number"] in g["body_en"]
        assert ("έως" in g["body_el"]) == bool(g["deadline"])
        assert g["body_en"].startswith("Good morning") and g["body_el"].startswith("Καλημέρα")
        if g["deadline"]:
            assert g["deadline"] == min(work.vat_deadline(str(i["ref_date"])[:7]) for i in g["items"])
    page = client.get("/chase").text
    assert all(g["name"] in page for g in groups) and "mailto:logistirio@" in page


def test_a_supplier_statement_against_the_books(seeded, client):
    trdr = db.scalar("SELECT TRDR FROM TRDR WHERE SODTYPE = 12 AND COUNTRY = 'GR' ORDER BY TRDR LIMIT 1")
    for lang in ("el", "en"):
        res = work.compare_statement(trdr, work.parse_statement(work.sample_statement(trdr, lang).encode()))
        assert {r["what"] for r in res["rows"]} == {"theirs", "ours", "amount"}
        assert abs(sum(r["diff"] for r in res["rows"]) - res["diff"]) < 0.02 and res["matched"] > 5
    page = client.post(f"/partner/{trdr}/statement", data={"sample": "1"})
    assert page.status_code == 200 and "Δεν είναι στα βιβλία μας" in page.text
    sample = client.get(f"/partner/{trdr}/statement.csv").content
    up = client.post(f"/partner/{trdr}/statement", files={"file": ("k.csv", sample, "text/csv")})
    assert up.status_code == 200 and "1.860,00" in up.text


@pytest.mark.parametrize("data, message", [(b"\xff\xfe\x00\x01" * 40, "CSV"), (b"a;b\n1;2\n", "στήλες"), (b"", "κινήσεις"),
                                           ("Ημερομηνία;Ποσό\n".encode(), "κινήσεις"), (b"x" * 2_000_100, "2 MB")])
def test_a_file_that_is_not_a_statement_is_refused_with_the_reason(client, data, message):
    trdr = db.scalar("SELECT TRDR FROM TRDR WHERE SODTYPE = 12 ORDER BY TRDR LIMIT 1")
    r = client.post(f"/partner/{trdr}/statement", files={"file": ("k.csv", data, "text/csv")})
    assert r.status_code == 400 and message in r.text


def test_statements_as_suppliers_send_them():
    greek = "Ημ/νία;Αρ. Παραστατικού;Αιτιολογία;Χρέωση;Πίστωση\n01/10/2026;ΤΔΑ 15;Τιμολόγιο;1.240,50;\n05/10/26;;Είσπραξη;;1.000,00\n".encode("cp1253")
    assert [(str(r["date"]), r["number"], r["amount"]) for r in work.parse_statement(greek)] == [("2026-10-01", "ΤΔΑ 15", 1240.5), ("2026-10-05", "", -1000.0)]
    english = b"Date,Doc,Amount\n2026-10-01,INV-7,\"1,240.50\"\n2026-10-03,CN-1,-40.00\n"
    assert [r["amount"] for r in work.parse_statement(english)] == [1240.5, -40.0]


def test_a_customer_has_no_statement_to_compare(client):
    customer = db.scalar("SELECT TRDR FROM TRDR WHERE SODTYPE = 13 ORDER BY TRDR LIMIT 1")
    assert client.post(f"/partner/{customer}/statement", data={"sample": "1"}).status_code == 404
    assert "statement" not in client.get(f"/partner/{customer}").text


def test_several_companies_each_in_its_own_database(seeded, client):
    rows = work.clients()
    assert [r["id"] for r in rows] == ["1", "2"] and rows[0]["name"] != rows[1]["name"] and rows[0]["findings"] != rows[1]["findings"]
    page = client.get("/clients").text
    assert rows[0]["name"] in page and rows[1]["name"] in page
    first = client.get("/api/v1/summary").json()
    second = client.get("/api/v1/summary", params={"client": "2"}).json()
    assert first["findings"] == rows[0]["findings"] and second["findings"] == rows[1]["findings"]
    r = client.get("/", params={"client": "2"})
    assert rows[1]["name"] in r.text and "client=2" in r.headers["set-cookie"]
    assert rows[1]["name"] in client.get("/findings").text  # the cookie keeps the company
    assert rows[0]["name"] in client.get("/", params={"client": "99"}).text  # an unknown one is the first
    client.cookies.clear()
    assert db.current_client() == "1" and rows[0]["name"] in client.get("/").text


def test_new_data_for_one_company_leaves_the_other_alone(seeded, client):
    before = db.scalar("SELECT count(*) FROM FINDOC")
    client.cookies.set("client", "2")
    try:
        assert client.post("/new-data", data={"seed": "11"}).status_code == 303
        with db.client("2"):
            name = views.company()["NAME"]
            assert db.scalar("SELECT count(*) FROM planted") > 0
        assert name == work.clients()[1]["name"]
    finally:
        client.cookies.clear()
    assert db.scalar("SELECT count(*) FROM FINDOC") == before


def test_several_decisions_and_back(client):
    fs = views.findings(rule="S01")[:2]
    keys = [f["key"] for f in fs]
    r = client.post("/findings/decide", json={"items": [{"key": keys[0], "note": "κρατήστε το"}]})
    assert r.status_code == 200
    r = client.post("/findings/decide", json={"items": [{"key": k, "status": "fixed"} for k in keys]}).json()
    assert [a["status"] for a in r["after"]] == ["fixed"] * 2
    assert views.findings(key=keys[0])[0]["note"] == "κρατήστε το"  # what is not sent stays
    client.post("/findings/decide", json={"items": r["before"]})
    assert [views.findings(key=k)[0]["status"] for k in keys] == ["open"] * 2
    client.post("/findings/decide", json={"items": [{"key": keys[0], "note": ""}]})


def test_a_wrong_key_changes_nothing(client):
    k = views.findings(rule="S01")[0]["key"]
    r = client.post("/findings/decide", json={"items": [{"key": k, "status": "fixed"}, {"key": "S01-nope", "status": "fixed"}]})
    assert r.status_code == 404 and views.findings(key=k)[0]["status"] == "open"


def test_the_checklist_says_the_same_as_ready(seeded):
    for m in [r["month"] for r in views.vat(12)]:
        f = work.month_file(m)
        must = [s for s in f["steps"] if s["must"]]
        assert f["ready"] == (not any(s["left"] for s in must)), m
        assert sum(s["left"] for s in must if s["key"] not in ("vat", "rc")) == len(f["blocking"]), m


def test_quick_search(client):
    d = views.documents("sales", limit=1)[0]
    amount = f"{d['SUMAMNT']:.2f}".replace(".", ",")
    for q in (d["FINCODE"], amount):
        assert any(x["href"] == f"/doc/{d['FINDOC']}" for x in client.get("/quick", params={"q": q}).json()), q
    assert client.get("/quick", params={"q": "x"}).json() == []


def test_excel_of_every_filter(client):
    for q in ("area=delivery", "status=open", "area=bank&status=approved"):
        assert client.get(f"/api/v1/findings.csv?{q}").status_code == 200, q
