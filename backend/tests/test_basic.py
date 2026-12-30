from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_login_and_ics():
    r = client.post("/api/v1/auth/login", json={"username": "gv_an", "password": "123456"})
    assert r.status_code == 200
    data = r.json()
    token = data["access_token"]
    cal_url = data["user"]["calendar_subscribe_url"].split("/api/v1")[-1]

    r2 = client.get("/api/v1/calendar/ics", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200
    assert "BEGIN:VCALENDAR" in r2.text

    r3 = client.get(f"/api/v1{cal_url}")
    assert r3.status_code == 200
    assert "BEGIN:VCALENDAR" in r3.text
