"""Every page answers in both languages; documents, partners and findings open from the lists."""
import re

import pytest

from tally import db

PAGES = ["/", "/overview", "/sales", "/sales?status=issues", "/purchases", "/purchases?status=nomark", "/bank", "/triple",
         "/triple?status=all", "/triple?at=bank-missing&kind=sales", "/triple?at=nonsense&status=nonsense",
         "/bank?status=open", "/receivables", "/receivables?tab=suppliers", "/vat", "/findings", "/findings?area=bank",
         "/search?q=ΣΠΑΝ", "/assistant", "/assistant?tool=daily_brief", "/assistant?tool=vat_return&arg=2026-11",
         "/how-it-works", "/assumptions", "/made-to-fit", "/api/docs"]


@pytest.mark.parametrize("lang", ["el", "en"])
@pytest.mark.parametrize("path", PAGES)
def test_page_answers(client, path, lang):
    sep = "&" if "?" in path else "?"
    r = client.get(f"{path}{sep}lang={lang}")
    assert r.status_code == 200, (path, r.text[:300])


def test_language_toggle_changes_the_interface(client):
    el = client.get("/findings?lang=el").text
    en = client.get("/findings?lang=en").text
    assert "Ευρήματα" in el and "Findings" in en


def test_document_partner_and_finding_links_open(client):
    f = db.one("SELECT findoc, trdr FROM finding WHERE findoc IS NOT NULL LIMIT 1")
    assert client.get(f"/doc/{f['findoc']}?lang=en").status_code == 200
    assert client.get(f"/partner/{f['trdr']}?lang=en").status_code == 200
    page = client.get("/findings?lang=en").text
    links = set(re.findall(r'href="(/c/1/(?:doc|partner)/\d+)', page))
    assert links
    for href in list(links)[:15]:
        assert client.get(href).status_code == 200, href


def test_unknown_document_is_a_404_page(client):
    r = client.get("/doc/999999")
    assert r.status_code == 404
    assert "<html" in r.text.lower()


def test_rerun_keeps_the_same_findings(client):
    before = db.q("SELECT rule, findoc, bank_txn_id FROM finding ORDER BY rule, findoc, bank_txn_id")
    r = client.post("/run")
    assert r.status_code in (200, 303)
    after = db.q("SELECT rule, findoc, bank_txn_id FROM finding ORDER BY rule, findoc, bank_txn_id")
    assert before == after
