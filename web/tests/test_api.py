import pytest
from fastapi.testclient import TestClient

from app.db import connection
from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        with connection() as conn:
            for table in ("sets", "sessions", "days", "measurements", "weekly_reviews", "diet_photos", "alert_log"):
                conn.execute(f"DELETE FROM {table}")
        yield test_client


def test_open_access(client):
    assert client.get("/api/day/2026-12-01").status_code == 200


def test_bootstrap_has_exercises(client):
    data = client.get("/api/bootstrap").json()
    assert len(data["exercises"]) >= 19
    assert data["plan_labels"]["upper_a"] == "上肢 A"
    assert data["training_days"]["1"] == "upper_a"


def test_day_roundtrip(client):
    response = client.put(
        "/api/day/2026-12-01",
        json={
            "morning_weight": 70.4,
            "sleep_hours": 7.5,
            "calories": 3200,
            "protein_g": 120,
            "meals": 3,
            "creatine": True,
            "entry_done": True,
            "note": "状态不错",
        },
    )
    assert response.status_code == 200
    data = client.get("/api/day/2026-12-01").json()
    assert data["day"]["morning_weight"] == 70.4
    assert data["day"]["entry_done"] == 1
    assert data["day"]["note"] == "状态不错"


def test_session_and_trends(client):
    day = client.get("/api/day/2026-12-01").json()
    exercise = day["exercises"][0]
    payload = {
        "date": "2026-12-01",
        "plan_type": "upper_a",
        "status": "done",
        "duration_min": 45,
        "pain": False,
        "note": "",
        "sets": [
            {"exercise_id": exercise["id"], "set_index": index + 1, "weight": 7, "reps": 8}
            for index in range(4)
        ],
    }
    response = client.post("/api/sessions", json=payload)
    assert response.status_code == 200
    session = response.json()
    assert len(session["sets"]) == 4

    trends = client.get("/api/trends").json()
    assert trends["session_dates"] == ["2026-12-01"]
    assert any(item["id"] == exercise["id"] and item["points"] for item in trends["progress"])

    updated = client.put(f"/api/sessions/{session['id']}", json={**payload, "status": "partial"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "partial"

    assert client.delete(f"/api/sessions/{session['id']}").status_code == 200
    assert client.get("/api/trends").json()["session_dates"] == []


def test_settings_hide_secrets(client):
    settings = client.get("/api/settings").json()
    assert "password" not in settings["smtp"]
    client.put(
        "/api/settings",
        json={"smtp": {"host": "smtp.qq.com", "port": 465, "user": "a@qq.com", "password": "secret", "sender": "a@qq.com", "recipient": "b@qq.com", "ssl": True}},
    )
    settings = client.get("/api/settings").json()
    assert settings["smtp"]["host"] == "smtp.qq.com"
    assert "password" not in settings["smtp"]


def test_exercise_library(client):
    response = client.post(
        "/api/exercises",
        json={
            "name": "腿举",
            "plan_type": "lower_a",
            "target_sets": 4,
            "reps_min": 10,
            "reps_max": 12,
            "min_increment": 5,
            "default_weight": 50,
        },
    )
    assert response.status_code == 200
    exercise = response.json()
    assert exercise["name"] == "腿举"
    assert client.put(f"/api/exercises/{exercise['id']}/active", json={"active": False}).status_code == 200
    boot = client.get("/api/bootstrap").json()
    assert all(item["name"] != "腿举" for item in boot["exercises"])
    assert any(item["name"] == "腿举" for item in boot["exercises_all"])


def test_measurement_roundtrip(client):
    assert client.put("/api/measurements/2026-12-01", json={"waist_cm": 78.4}).status_code == 200
    data = client.get("/api/day/2026-12-01").json()
    assert data["measurement"]["waist_cm"] == 78.4
    trends = client.get("/api/trends").json()
    assert any(item["waist_cm"] == 78.4 for item in trends["waist"])


def test_checkin(client):
    wake = client.post("/api/checkin/wake")
    assert wake.status_code == 200
    assert wake.json()["wake_at"]
    sleep = client.post("/api/checkin/sleep")
    assert sleep.status_code == 200
    assert sleep.json()["sleep_at"]
    day = client.get(f"/api/day/{wake.json()['date']}").json()
    assert day["day"]["wake_at"]


def test_diet_photo_upload(client):
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    response = client.post(
        "/api/diet/photos",
        files={"file": ("meal.png", png, "image/png")},
        data={"date_str": "2026-12-01"},
    )
    assert response.status_code == 200
    photo = response.json()
    assert photo["status"] == "pending"
    assert photo["url"].endswith("/file")

    listing = client.get("/api/diet/photos?start=2026-12-01&end=2026-12-01").json()
    assert any(item["id"] == photo["id"] for item in listing)
    assert client.get(photo["url"]).status_code == 200

    result = client.post("/api/diet/analyze").json()
    assert result["configured"] is False
    assert client.delete(f"/api/diet/photos/{photo['id']}").status_code == 200
