"""End-to-end API integration tests using FastAPI TestClient."""
import os
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app


@pytest.fixture()
def api_client(tmp_path: Path):
    db_file = tmp_path / "api_khata.db"
    os.environ["KHATA_TEST_DB_PATH"] = str(db_file)
    init_db(db_file)
    with TestClient(app) as client:
        yield client
    os.environ.pop("KHATA_TEST_DB_PATH", None)


def _csrf_headers(client: TestClient) -> dict:
    tok = client.cookies.get("khata_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def test_full_api_flow(api_client: TestClient):
    c = api_client

    # 1. Protected pages redirect to /setup before first user is created
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/setup"

    # 2. Protected APIs reject unauthenticated requests
    assert c.get("/api/dashboard").status_code == 401

    # 3. Complete first-time setup
    r = c.post(
        "/api/auth/setup",
        json={"username": "admin", "password": "password123", "confirm_password": "password123"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert len(body["recovery_key"]) >= 16

    hdrs = _csrf_headers(c)

    # 4. Protected pages now render 200 HTML
    for route in ["/", "/transactions", "/khata", "/accounts", "/personal", "/reports", "/backup", "/settings"]:
        pr = c.get(route)
        assert pr.status_code == 200, f"Page {route} failed with {pr.status_code}"

    # 5. Load demo data via API
    r = c.post("/api/settings/demo/load", headers=hdrs)
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # 6. Dashboard loads with realistic data
    dash = c.get("/api/dashboard").json()
    assert dash["total_balance"] > 0
    assert len(dash["accounts"]) >= 4
    assert len(dash["recent_transactions"]) == 10
    assert len(dash["overdue"]) >= 1

    # 7. Check all 15 reports + exports (PDF, Excel, CSV)
    report_types = [
        "daily", "weekly", "monthly", "yearly", "custom",
        "category", "account", "person_khata", "receivable",
        "payable", "payments_received", "payments_given",
        "overdue", "day_book", "trial_balance",
    ]
    for rt in report_types:
        rep = c.get(f"/api/reports/{rt}")
        assert rep.status_code == 200, f"Report {rt} failed"
        assert "title" in rep.json()

    assert c.get("/api/reports/monthly/export/pdf").headers["content-type"] == "application/pdf"
    assert "spreadsheetml" in c.get("/api/reports/monthly/export/xlsx").headers["content-type"]
    assert "text/csv" in c.get("/api/reports/monthly/export/csv").headers["content-type"]
    assert "spreadsheetml" in c.get("/api/backup/export-all-excel").headers["content-type"]

    # 8. Check person ledger page + PDF + WhatsApp share link
    ppl = c.get("/api/contacts").json()["people"]
    assert len(ppl) == 5
    first_id = ppl[0]["id"]
    assert c.get(f"/khata/{first_id}").status_code == 200
    wa = c.get(f"/api/khata/person/{first_id}/whatsapp-share").json()
    assert wa["wa_url"].startswith("https://wa.me/92")
    pdf = c.get(f"/api/khata/person/{first_id}/pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")

    # 9. Personal summary & budgets
    ps = c.get("/api/personal/summary").json()
    assert "net_worth" in ps
    assert len(ps["budgets"]) > 0

    # 10. Remove demo data cleanly
    r = c.post("/api/settings/demo/remove", headers=hdrs)
    assert r.status_code == 200
    assert len(c.get("/api/contacts").json()["people"]) == 0
