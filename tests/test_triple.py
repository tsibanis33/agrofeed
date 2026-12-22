"""Books, myDATA and bank side by side: every planted mistake shows in the right place, and what is only not due yet does not."""
import re

import pytest

from tally import db
from tally.domain import triple

# rule -> (place, its state) on the row that carries the finding
EXPECTED = {"S01": ("mydata", "missing"), "P02": ("mydata", "missing"), "P06": ("mydata", "missing"),
            "S02": ("mydata", "diff"), "S03": ("mydata", "diff"), "S10": ("mydata", "diff"), "P03": ("mydata", "diff"), "P05": ("mydata", "diff"),
            "S04": ("books", "missing"), "P01": ("books", "missing"), "P07": ("books", "missing"),
            "B01": ("books", "missing"), "B05": ("books", "missing"), "B07": ("books", "missing"), "B02": ("bank", "missing"),
            "B03": ("bank", "diff"), "B06": ("bank", "diff")}


@pytest.fixture(params=["1", "2"])
def company(seeded, request):
    with db.client(request.param):
        yield request.param


def test_every_finding_about_the_three_places_shows_where_it_belongs(company):
    assert set(EXPECTED) == set(triple.RULES)
    shown = {}
    for r in triple.rows():
        for rule, key in r["findings"]:
            shown.setdefault((rule, key), []).append(r)
    for f in db.q("SELECT rule, key FROM finding"):
        if f["rule"] not in EXPECTED:
            continue
        place, state = EXPECTED[f["rule"]]
        rows = shown.get((f["rule"], f["key"]))
        assert rows, f
        for r in rows:
            # an invoice can also be overdue for the rest, which is worse than a cheque that came back
            assert r[place]["state"] == state or (place == "bank" and r["bank"]["state"] == "missing"), (f, r)
            assert r["status"] in ("missing", "diff"), (f, r)


def test_nothing_is_called_a_problem_without_a_reason(company):
    for r in triple.rows():
        if r["status"] in ("missing", "diff"):
            assert r["findings"] or r["bank"]["why"] == "overdue", r
        else:
            assert not r["findings"], r


def test_what_is_not_due_waits(company):
    due = {d["FINDOC"]: str(d["DUEDATE"])[:10] for d in db.q("SELECT FINDOC, DUEDATE FROM FINDOC")}
    today = triple.as_of().isoformat()
    rows = triple.rows()
    assert {"overdue", "notdue"} <= {r["bank"]["why"] for r in rows}
    for r in rows:
        if r["bank"]["why"] == "overdue":
            assert due[r["findoc"]] < today
        if r["bank"]["why"] == "notdue":
            assert due[r["findoc"]] >= today


def test_every_document_is_there_once_and_the_totals_add_up(company):
    rows = triple.rows()
    docs = [r["findoc"] for r in rows if r["findoc"]]
    assert len(docs) == len(set(docs))
    live = {d["FINDOC"] for d in db.q("SELECT FINDOC FROM FINDOC WHERE SOSOURCE IN (1351, 1251) AND ISCANCEL = 0")}
    assert live <= set(docs)
    c = triple.triple()["counts"]
    assert c["missing"] + c["diff"] == c["problem"]
    assert c["problem"] + c["wait"] + c["ok"] == c["all"] == len(rows)
    for place, states in triple.LINKS.items():
        for s in states:
            x = triple.triple(at=f"{place}-{s}")
            assert len(x["rows"]) == x["links"][place][s]["n"], (place, s)


def test_the_filters_narrow_the_rows(company):
    everything = triple.triple("all")["rows"]
    sales, purchases = (triple.triple("all", kind=k)["rows"] for k in ("sales", "purchases"))
    assert sales and purchases and len(sales) + len(purchases) == len(everything)
    assert all(f"{r['date']:%Y-%m}" == "2026-11" for r in triple.triple("all", month="2026-11")["rows"])
    one = next(r for r in everything if r["findoc"] and r["mark"])
    assert one["findoc"] in {r["findoc"] for r in triple.triple("all", q=one["mark"])["rows"]}
    assert not triple.triple("all", q="nothing like this")["rows"]


def test_the_page_opens_on_the_problems_and_links_to_them(client):
    page = client.get("/triple?lang=en").text
    n = triple.triple()["counts"]["problem"]
    assert page.count('<td class="stage">') == 3 * n
    links = set(re.findall(r'href="(/c/1/(?:doc|finding|partner)/[^"]+)"', page))
    assert links
    for href in sorted(links)[::12]:
        assert client.get(href).status_code == 200, href
    at = client.get("/triple?at=mydata-missing&lang=en").text
    assert at.count('<td class="stage">') == 3 * triple.triple()["links"]["mydata"]["missing"]["n"]
