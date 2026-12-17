"""The assistant server: every tool answers on the demo data, and run_sql refuses to write."""
import pytest

from tally import db
from tally.assistant import tools

ARGS = {"partner_card": {"name": "Σπαν"}, "document": {"code": None}, "find_partner": {"name": "Σπαν"},
        "run_sql": {"query": "SELECT COUNT(*) AS n FROM FINDOC"}}


@pytest.mark.parametrize("fn", tools.TOOLS, ids=lambda f: f.__name__)
def test_every_tool_answers(seeded, fn):
    kw = dict(ARGS.get(fn.__name__, {}))
    if fn.__name__ == "document":
        kw["code"] = db.one("SELECT FINCODE FROM FINDOC WHERE SOSOURCE=1351 LIMIT 1")["FINCODE"]
    out = fn(**kw)
    assert isinstance(out, str) and len(out) > 10, fn.__name__


@pytest.mark.parametrize("sql", ["DELETE FROM FINDOC", "UPDATE FINDOC SET SUMAMNT=0", "DROP TABLE FINDOC",
                                 "INSERT INTO finding(rule) VALUES ('X')", "ATTACH DATABASE 'x.db' AS x",
                                 "SELECT 1; DELETE FROM FINDOC"])
def test_run_sql_refuses_writes(seeded, sql):
    n = db.one("SELECT COUNT(*) AS n FROM FINDOC")["n"]
    tools.run_sql(sql)
    assert db.one("SELECT COUNT(*) AS n FROM FINDOC")["n"] == n


def test_server_lists_every_tool():
    import anyio

    from tally.assistant.server import SERVER

    names = {t.name for t in anyio.run(SERVER.list_tools)}
    assert names == {f.__name__ for f in tools.TOOLS}
