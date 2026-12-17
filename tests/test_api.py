"""The read-only API: shapes and the CSV export."""


def test_summary(client):
    r = client.get("/api/v1/summary")
    assert r.status_code == 200 and r.json()


def test_findings_and_csv(client):
    rows = client.get("/api/v1/findings").json()
    assert rows and {"rule", "severity"} <= set(rows[0])
    bank = client.get("/api/v1/findings", params={"area": "bank"}).json()
    assert bank and all(r["rule"].startswith("B") for r in bank)
    csv = client.get("/api/v1/findings.csv")
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert len(csv.text.splitlines()) == len(rows) + 1


def test_documents_and_one_document(client):
    docs = client.get("/api/v1/documents", params={"kind": "sales"}).json()
    assert docs
    one = client.get(f"/api/v1/documents/{docs[0]['findoc']}").json()
    assert one["lines"]


def test_bank_vat_receivables_payables(client):
    for path in ("/api/v1/bank/lines", "/api/v1/vat", "/api/v1/receivables", "/api/v1/payables"):
        r = client.get(path)
        assert r.status_code == 200 and r.json(), path


def test_api_has_no_write_routes(client):
    spec = client.get("/api/openapi.json").json()
    for path, ops in spec["paths"].items():
        if path.startswith("/api/"):
            assert set(ops) <= {"get"}, path
