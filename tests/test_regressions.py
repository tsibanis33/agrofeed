"""Bugs found in the test pass of December 2026: each one has a test that failed before its fix."""
import ast
import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tally import db
from tally.assistant import tools
from tally.domain import recon, views
from tally.synth.generate import generate

ROOT = Path(__file__).resolve().parents[1]
HUGE = "9" * 23


@pytest.fixture
def other_db(tmp_path):
    original = db.engine
    eng = db.make_engine(f"sqlite:///{tmp_path / 'other.db'}")
    db.use(eng)
    yield eng
    db.use(original)
    eng.dispose()


# ---- pages: input a browser or a stale link really sends --------------------------------------------------------------
def test_bank_filter_form_with_all_accounts(client):
    r = client.get("/bank?account=&month=&q=")
    assert r.status_code == 200 and "<html" in r.text


@pytest.mark.parametrize("path,code", [("/doc/abc", 404), (f"/doc/{HUGE}", 404), (f"/partner/{HUGE}", 404), ("/bank?account=abc", 400),
                                       (f"/bank?account={HUGE}", 400), ("/findings?rule=XXX", 404), ("/findings?area=foo", 404),
                                       ("/findings?month=abc", 200), ("/findings?month=2026-13", 200), ("/findings?rule=s01", 200)])
def test_bad_input_gets_a_page_not_a_crash(client, path, code):
    r = client.get(path)
    assert r.status_code == code and "<html" in r.text


def test_api_rejects_bad_input(client):
    assert client.get(f"/api/v1/documents/{HUGE}").status_code == 422
    assert client.get("/api/v1/documents?limit=-1").status_code == 422
    assert client.get("/api/v1/bank/lines?limit=-5").status_code == 422
    assert client.get("/api/v1/findings?rule=s01").json()


def test_no_data_is_503(client, other_db):
    assert client.get("/").status_code == 503
    r = client.get("/api/v1/summary")
    assert r.status_code == 503 and r.json()["detail"]


def test_language_links_keep_the_filters(client):
    page = client.get("/sales?status=issues&month=2026-11").text
    assert re.search(r'href="\?status=issues&amp;month=2026-11&amp;lang=en"', page)


def test_serious_rows_are_marked_in_the_list(client):
    assert 'class="is-blocked"' in client.get("/sales?status=issues").text


def test_links_keep_the_prefix_behind_a_proxy(client):
    from tally.web.app import app
    c = TestClient(app, root_path="/tally", follow_redirects=False)
    for path in ("/", "/findings", "/sales?status=issues", "/bank", "/vat"):
        bad = re.findall(r'(?:href|action|src)="(/(?!tally)[^"]*)', c.get("/tally" + path).text)
        assert not bad, (path, bad[:3])
    assert "http://testserver/tally/mcp/" in c.get("/tally/assistant").text


# ---- filters and search -----------------------------------------------------------------------------------------------
def test_bank_issues_respect_the_other_filters(seeded):
    assert {r["account_id"] for r in views.bank_lines(status="issues", account=3)} <= {3}
    assert all(str(r["booked_on"]).startswith("2026-12") for r in views.bank_lines(status="issues", month="2026-12"))
    assert views.bank_lines(status="issues", q="zzzzz") == []


def test_search_ignores_greek_case_and_accents(seeded):
    name = db.scalar("SELECT NAME FROM TRDR WHERE TRDR = (SELECT TRDR FROM FINDOC WHERE SOSOURCE = 1351 LIMIT 1)")
    word = name.split()[1]
    want = {d["FINDOC"] for d in views.documents("sales", word)}
    assert want
    for q in (word.lower(), word.upper(), recon.fold(word), recon.fold(word).lower()):
        assert {d["FINDOC"] for d in views.documents("sales", q)} == want, q
        assert name in [t["NAME"] for t in views.find_traders(q)], q
    assert views.documents("sales", "τδα-000123")


def test_search_wildcards_are_plain_text(seeded):
    assert views.documents("sales", "%") == [] and views.documents("sales", "_") == []
    assert views.find_traders("  ") == []


def test_bank_search_by_amount_as_shown(seeded):
    for q in ("1.840,00", "1840", "1,840.00"):
        assert 1840.0 in [r["amount"] for r in views.bank_lines(q=q)], q


# ---- CSV ----------------------------------------------------------------------------------------------------------------
def test_csv_follows_the_filter_and_the_language(client):
    import csv
    import io
    rows = list(csv.reader(io.StringIO(client.get("/api/v1/findings.csv?lang=el&rule=S02").text.lstrip("﻿")), delimiter=";"))
    assert len(rows) == 3 and all(r[0] == "S02" for r in rows[1:])
    assert all(re.fullmatch(r"-?\d+,\d{2}", r[5]) for r in rows[1:]), rows[1][5]
    en = list(csv.reader(io.StringIO(client.get("/api/v1/findings.csv?lang=en&rule=S02").text.lstrip("﻿"))))
    assert len(en) == 3 and re.fullmatch(r"-?\d+\.\d{2}", en[1][5])
    assert "findings.csv?lang=el&amp;area=bank" in client.get("/findings?area=bank&lang=el").text


def test_csv_text_cannot_become_a_formula():
    from tally.web.api import csv_text
    assert csv_text("=HYPERLINK(1)") == "'=HYPERLINK(1)" and csv_text("Σπανός") == "Σπανός" and csv_text(None) == ""


# ---- assistant ------------------------------------------------------------------------------------------------------------
def test_quantities_and_percentages_are_not_euros(seeded):
    row = next(ln for ln in tools.sales("2026-11", "item").splitlines() if "| ΤΝ |" in ln)
    assert "€" not in row.split("|")[2] and "€" in row.split("|")[4]
    code = db.scalar("SELECT FINCODE FROM FINDOC WHERE SOSOURCE = 1351 LIMIT 1")
    line = next(ln for ln in tools.document(code).splitlines() if "| ΤΝ |" in ln)
    assert "€" not in line.split("|")[2] and "€" not in line.split("|")[6]


def test_run_sql_returns_plain_values(seeded):
    out = tools.run_sql("SELECT 3.5 AS qty, 1 AS a, 2 AS a, ';' AS s")
    assert out.splitlines()[-1] == "| 3.5 | 1 | 2 | ; |"


def test_run_sql_stops_a_runaway_query(seeded, monkeypatch):
    monkeypatch.setattr(tools, "SQL_SECONDS", 0.3)
    out = tools.run_sql("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n")
    assert "too long" in out
    assert "3507" in tools.run_sql("SELECT count(*) FROM FINDOC") or "|" in tools.run_sql("SELECT count(*) FROM FINDOC")


def test_assistant_arguments(seeded):
    assert "02/2024" in tools.sales("2024-02")  # 29 February has no day a year earlier
    assert "income, expense or both" in tools.mydata_status("foo")
    assert "days must be" in tools.payables(10**9) and "days must be" in tools.payables(-5)


def test_code_parses_on_the_oldest_supported_python():
    """An f-string expression may not hold a backslash before 3.12; pyproject promises 3.11."""
    for f in (ROOT / "tally").rglob("*.py"):
        src = f.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.FormattedValue):
                assert "\\" not in (ast.get_source_segment(src, node.value) or ""), f"{f.name}:{node.lineno}"


# ---- reconciliation ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("seed", [118, 125, 131, 172])
def test_short_receipt_found_by_name_alone(other_db, seed):
    """No IBAN, no reference, booked a day or more apart: the date penalty used to hide the B03."""
    generate(seed=seed)
    assert recon.run()["missed"] == []


@pytest.mark.parametrize("seed", [100, 110, 125])
def test_no_invoice_is_settled_for_more_than_its_total(other_db, seed):
    generate(seed=seed)
    assert db.q("""SELECT i.FINCODE FROM TRDTRNMATCH m JOIN FINDOC i ON i.FINDOC = m.INVDOC GROUP BY i.FINDOC
                   HAVING round(sum(m.AMOUNT) - i.SUMAMNT, 2) > 0.01""") == []


def _clean_doc(source: int, direction: str) -> dict:
    return db.one("""SELECT f.FINDOC, mm.mydata_id FROM FINDOC f JOIN mydata_match mm ON mm.findoc = f.FINDOC
                     JOIN mydata_doc d ON d.id = mm.mydata_id AND d.direction = :d JOIN TRDR t ON t.TRDR = f.TRDR AND t.COUNTRY = 'GR'
                     WHERE f.SOSOURCE = :s AND f.ISCANCEL = 0 AND f.FINDOC NOT IN (SELECT findoc FROM finding WHERE findoc IS NOT NULL)
                     ORDER BY f.FINDOC LIMIT 1""", s=source, d=direction)


def _exec(sql, **p):
    with db.engine.begin() as c:
        c.execute(text(sql), p)


def test_cancelled_in_mydata_only(other_db):
    generate(seed=1)
    recon.run()
    sale, purchase = _clean_doc(1351, "income"), _clean_doc(1251, "expense")
    for d in (sale, purchase):
        _exec("UPDATE mydata_doc SET cancelled = 1 WHERE id = :i", i=d["mydata_id"])
    recon.run()
    assert [f["rule"] for f in views.findings(findoc=sale["FINDOC"])] == ["S10"]
    assert [f["rule"] for f in views.findings(findoc=purchase["FINDOC"])] == ["P02"]


def test_cancelled_on_both_sides_is_no_finding(other_db):
    generate(seed=1)
    recon.run()
    d = _clean_doc(1351, "income")
    _exec("UPDATE mydata_doc SET cancelled = 1, classified = 0 WHERE id = :i", i=d["mydata_id"])
    _exec("UPDATE FINDOC SET ISCANCEL = 1 WHERE FINDOC = :i", i=d["FINDOC"])
    recon.run()
    assert views.findings(findoc=d["FINDOC"]) == []


def test_purchases_without_a_supplier_number(other_db):
    generate(seed=1)
    _exec("UPDATE FINDOC SET SUPINV = NULL, MYDATA_MARK = NULL WHERE FINDOC IN "
          "(SELECT FINDOC FROM FINDOC WHERE SOSOURCE = 1251 AND FPRMS = 'ΑΓΟ' ORDER BY TRDR, FINDOC LIMIT 2)")
    before = db.scalar("SELECT count(*) FROM planted WHERE rule = 'P05'")
    recon.run()
    assert db.scalar("SELECT count(*) FROM finding WHERE rule = 'P05'") == before


# ---- rebuild while people read -------------------------------------------------------------------------------------------
def test_new_data_while_pages_are_read(client, other_db):
    generate(seed=1)
    recon.run()
    codes, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            codes.append(client.get("/receivables").status_code)
            codes.append(200 if client.get("/api/v1/summary").json()["findings"] > 0 else 0)

    readers = [threading.Thread(target=read) for _ in range(2)]
    writers = [threading.Thread(target=lambda s=s: codes.append(client.post("/new-data", data={"seed": s}).status_code)) for s in (2, 3)]
    for t in readers + writers:
        t.start()
    for t in writers:
        t.join()
    stop.set()
    for t in readers:
        t.join()
    assert set(codes) == {200, 303}
