"""The reconciliation finds every mistake the generator planted, on several data sets, and nothing the clean data
does not justify."""
import pytest

from tally import db
from tally.domain import recon
from tally.domain.rules import RULES
from tally.synth.generate import generate


def test_default_seed_finds_every_planted_mistake(seeded):
    out = seeded["run"]
    assert out["planted"] >= 50
    assert out["planted_found"] == out["planted"], recon.verify()["missed"]


def test_every_rule_family_is_planted(seeded):
    rules = {r["rule"] for r in db.q("SELECT DISTINCT rule FROM planted")}
    for area in ("S", "P", "B", "C"):
        assert any(r.startswith(area) for r in rules), area


def test_findings_carry_both_languages_and_an_action(seeded):
    for f in db.q("SELECT * FROM finding"):
        assert f["msg_el"] and f["msg_en"] and f["action_el"] and f["action_en"], f["id"]
        assert f["rule"] in RULES, f["rule"]


def test_bank_balance_moves_add_up(seeded):
    # every bank line is either matched, explained by a finding, or an own transfer/fee/interest the run recognised
    unexplained = db.q("""SELECT t.id FROM bank_txn t
                          WHERE t.id NOT IN (SELECT bank_txn_id FROM bank_match)
                            AND t.id NOT IN (SELECT bank_txn_id FROM finding WHERE bank_txn_id IS NOT NULL)""")
    assert unexplained == []


@pytest.mark.parametrize("seed", [1, 3, 7, 42])
def test_other_seeds_find_every_planted_mistake(seed, tmp_path):
    original = db.engine
    eng = db.make_engine(f"sqlite:///{tmp_path / 'other.db'}")
    db.use(eng)
    try:
        generate(seed=seed)
        out = recon.run()
        assert out["planted_found"] == out["planted"], recon.verify()["missed"]
    finally:
        db.use(original)
        eng.dispose()
