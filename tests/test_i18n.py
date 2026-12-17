"""Every interface string in the templates has its Greek."""
import re
from pathlib import Path

from tally.i18n import T

TEMPLATES = Path(__file__).resolve().parents[1] / "tally" / "web" / "templates"
RX = re.compile(r"""_\(\s*(["'])((?:\\.|(?!\1).)*)\1\s*\)""", re.S)


def test_every_template_string_has_greek():
    missing = set()
    for f in TEMPLATES.rglob("*.html"):
        for _, s in RX.findall(f.read_text(encoding="utf-8")):
            s = re.sub(r"\\(.)", r"\1", s)
            if s not in T:
                missing.add((f.name, s))
    assert not missing, sorted(missing)[:20]


def test_greek_entries_are_greek():
    for en, el in T.items():
        assert el.strip(), en
        if re.search(r"[A-Za-z]{4,}", en) and en not in ("MCP", "API", "IBAN", "MARK"):
            assert re.search(r"[α-ωΑ-Ω]", el) or el == en, en
