"""No real company in the code, the templates or the rendered pages; the client's name only comes from the environment."""
from pathlib import Path

import importlib.util

ROOT = Path(__file__).resolve().parents[1]
# a copy of the demo hub's list of names that must never appear
_spec = importlib.util.spec_from_file_location("forbidden", Path(__file__).with_name("_forbidden.py"))
forbidden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(forbidden)


def test_source_names_no_real_company():
    hits = {}
    for f in ROOT.rglob("*"):
        if f.suffix in (".py", ".html", ".sql", ".md", ".toml", ".css") and ".venv" not in f.parts and "tests" not in f.parts:
            found = forbidden.find(f.read_text(encoding="utf-8", errors="ignore"))
            if found:
                hits[str(f.relative_to(ROOT))] = found
    assert not hits


def test_rendered_pages_name_no_real_company(client):
    for path in ("/", "/overview", "/sales", "/purchases", "/bank", "/findings", "/assistant", "/how-it-works",
                 "/assumptions"):
        for lang in ("el", "en"):
            assert not forbidden.find(client.get(f"{path}?lang={lang}").text), path
