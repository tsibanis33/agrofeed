"""Every area, figure and column explains itself, in both languages, and the sums shown add up."""
import html
import re

import pytest

from tally.web.tips import TIPS

PAGES = ["/", "/overview", "/sales", "/purchases", "/bank", "/triple", "/receivables", "/receivables?tab=suppliers", "/vat", "/findings",
         "/doc/1", "/partner/1", "/search?q=1", "/month/2026-11", "/month/2026-12", "/chase", "/entries", "/deliveries", "/clients",
         "/finding/S01"]
AMOUNT = r"-?€?-?[\d.,]+(?: €)?"


def _value(s: str, lang: str) -> float:
    s = re.sub(r"[€\s]", "", s)
    return float(s.replace(".", "").replace(",", ".") if lang == "el" else s.replace(",", ""))


def _get(client, path: str, lang: str):
    """The page; "/finding/S01" stands for the first finding of that rule, a supplier's partner page for its statement."""
    if path.startswith("/finding/"):
        from tally.domain import views
        path = "/finding/" + views.findings(rule=path.rsplit("/", 1)[1])[0]["key"]
    return client.get(path, params={"lang": lang})


def _tips(page: str) -> list[str]:
    return [html.unescape(t) for t in re.findall(r'data-tip="([^"]*)"', page)]


def test_every_description_is_in_both_languages():
    for key, (el, en) in TIPS.items():
        assert re.search(r"[α-ω]", el) and not re.search(r"[α-ωά-ώ]", en) and en.strip(), key


@pytest.mark.parametrize("lang", ["el", "en"])
def test_nothing_on_the_pages_is_left_without_a_description(client, lang):
    extra = [f"/doc/{d}" for d in (200, 1500, 3000)]
    for path in PAGES + extra:
        r = _get(client, path, lang)
        if path in extra and r.status_code == 404:
            continue
        assert r.status_code == 200, path
        for rx in (r"<th\b[^>]*>(.*?)</th>", r"<dt\b[^>]*>(.*?)</dt>", r'<div class="k">(.*?)</div>', r"<h2>(.*?)</h2>"):
            for cell in re.findall(rx, r.text, re.S):
                assert "data-tip" in cell, (path, cell)
        assert all(t.strip() and "Undefined" not in t for t in _tips(r.text)), path
    from tally import db
    supplier = db.scalar("SELECT TRDR FROM TRDR WHERE SODTYPE = 12 ORDER BY TRDR LIMIT 1")
    for path, post in ((f"/partner/{supplier}", None), (f"/partner/{supplier}/statement", {"sample": "1"})):
        r = client.post(path, params={"lang": lang}, data=post) if post else client.get(path, params={"lang": lang})
        assert r.status_code == 200, path
        for rx in (r"<th\b[^>]*>(.*?)</th>", r'<div class="k">(.*?)</div>', r"<h2>(.*?)</h2>"):
            for cell in re.findall(rx, r.text, re.S):
                assert "data-tip" in cell, (path, cell)


def test_every_description_is_used():
    from pathlib import Path
    src = "".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parents[1] / "tally" / "web" / "templates").rglob("*.html"))
    built = ("nav_", "area_", "sev_", "tab_")  # put together from a name in the templates
    unused = [k for k in TIPS if not k.startswith(built) and f"'{k}'" not in src]
    assert not unused


@pytest.mark.parametrize("lang", ["el", "en"])
def test_the_sums_shown_add_up(client, lang):
    seen = 0
    for path in PAGES:
        for t in _tips(_get(client, path, lang).text):
            m = re.search(rf"((?:^[+−]? ?{AMOUNT}  .+\n)+)= ({AMOUNT})", t, re.M)
            if not m:
                assert "\n= " not in t, t
                continue
            total = 0.0
            for line in m.group(1).splitlines():
                sign, amount = re.match(rf"([+−]?) ?({AMOUNT})  ", line).groups()
                total += (-1 if sign == "−" else 1) * _value(amount, lang)
            assert abs(total - _value(m.group(2), lang)) < 0.02, (path, t)
            seen += 1
    assert seen > 60
