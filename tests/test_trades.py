"""The sample companies trade in different things, and each one's books hold together."""
import re
from pathlib import Path

import pytest

from tally import db
from tally.domain import recon
from tally.synth import catalog
from tally.synth.generate import generate

ROOT = Path(__file__).resolve().parents[1]
FEED = re.compile(r"ζωοτροφ|κτηνοτροφ|πτηνοτροφ|χοιροτροφ|φύραμα|σογι[άέ]|καλαμπόκι|\bfeed (mill|producer|maize)|livestock|soybean", re.I)
TRADES = [catalog.CONSUMER] + [c[-1] for c in catalog.CLIENTS]


def test_nothing_speaks_of_feed_any_more():
    files = [ROOT / "README.md", ROOT / "pyproject.toml", *(f for f in (ROOT / "tally").rglob("*") if f.suffix in (".py", ".html", ".sql"))]
    assert not {f.name: m.group() for f in files if (m := FEED.search(f.read_text(encoding="utf-8")))}


@pytest.mark.parametrize("trade", TRADES, ids=["consumer", "food", "building", "electrical"])
def test_a_trade_is_complete(trade):
    codes = [i.code for i in (*trade.products, *trade.materials, *catalog.OTHER_ITEMS)]
    assert len(codes) == len(set(codes))
    sold = {i.code for i in trade.products}
    assert {b for k in trade.customers for b in k.buys} == sold and set(trade.foreign_buys) <= sold
    bought = {c for s in trade.suppliers for c in s.items}
    assert bought <= set(codes) and {i.code for i in trade.products if i.group == "Εμπόρευμα"} <= bought
    assert abs(sum(k.share for k in trade.customers) - 1) < 1e-9


@pytest.mark.parametrize("cid", ["2", "3", "4"])
def test_the_other_companies_find_every_planted_mistake(cid):
    with db.client("2"):
        try:
            generate(seed=11, **catalog.client(cid))
            out = recon.run()
            assert out["planted"] >= 40 and out["planted_found"] == out["planted"], recon.verify()["missed"]
            assert db.scalar("SELECT sum(opening_balance) FROM bank_account") + db.scalar("SELECT sum(amount) FROM bank_txn") > 0
        finally:  # the shared second company, as conftest made it
            generate(seed=7, **catalog.client("2"))
            recon.run()
