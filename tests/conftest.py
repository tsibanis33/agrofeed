"""One seeded database for the whole test session, in a temporary file, and a web client on it."""
import os
import tempfile
from pathlib import Path

_DIR = Path(tempfile.mkdtemp(prefix="tally-test-"))
os.environ["TALLY_DATABASE_URL"] = f"sqlite:///{_DIR / 'tally.db'}"
os.environ["TALLY_DEMO_MODE"] = "false"
os.environ["TALLY_CLIENTS"] = "1"  # one further company next to the first
os.environ["TALLY_AUDIT_LOG"] = str(_DIR / "assistant.jsonl")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def seeded():
    from tally.domain.recon import run
    from tally.synth.generate import generate

    from tally import db
    from tally.synth import catalog

    with db.client("2"):
        generate(seed=7, **catalog.client("2"))
        run()
    stats = generate()
    out = run()
    return {"stats": stats, "run": out}


@pytest.fixture(scope="session")
def client(seeded):
    from tally.web.app import app

    with TestClient(app, follow_redirects=False) as c:
        yield c
