from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import alerts
from app.db import connection


def clear(conn):
    for table in ("sets", "sessions", "days", "measurements", "weekly_reviews", "alert_log"):
        conn.execute(f"DELETE FROM {table}")


def test_empty_day_findings():
    with connection() as conn:
        clear(conn)
        findings = alerts.daily_findings(conn, date(2026, 12, 8))
        rules = {item["rule"] for item in findings}
        assert "morning_weight" in rules
        assert "training_missing" in rules
        assert "no_data" in rules


def test_low_intake_triggers_only_after_entry_done():
    with connection() as conn:
        clear(conn)
        conn.execute(
            "INSERT INTO days(date, morning_weight, calories, protein_g, entry_done, updated_at) "
            "VALUES('2026-12-08', 70.5, 1800, 80, 1, '')"
        )
        rules = {item["rule"] for item in alerts.daily_findings(conn, date(2026, 12, 8))}
        assert "calories_low" in rules
        assert "protein_low" in rules

        conn.execute("UPDATE days SET entry_done = 0 WHERE date = '2026-12-08'")
        rules = {item["rule"] for item in alerts.daily_findings(conn, date(2026, 12, 8))}
        assert "calories_low" not in rules


def test_weekly_training_short():
    with connection() as conn:
        clear(conn)
        for day in ("2026-12-01", "2026-12-02"):
            conn.execute(
                "INSERT INTO sessions(date, plan_type, status, pain, created_at) VALUES(?, 'upper_a', 'done', 0, '')",
                (day,),
            )
        stats = alerts.week_stats(conn, date(2026, 11, 30))
        assert stats["training_days"] == 2
        rules = {item["rule"] for item in alerts.weekly_findings(conn, date(2026, 11, 30))}
        assert "weekly_training" in rules


def test_weight_flat_needs_three_weeks():
    with connection() as conn:
        clear(conn)
        weeks = [
            (date(2026, 11, 16), [70.0, 70.0, 70.0]),
            (date(2026, 11, 23), [70.0, 70.1, 70.0]),
            (date(2026, 11, 30), [70.0, 70.1, 70.0]),
        ]
        for start, values in weeks:
            for offset, value in enumerate(values):
                iso = date.fromordinal(start.toordinal() + offset).isoformat()
                conn.execute(
                    "INSERT INTO days(date, morning_weight, updated_at) VALUES(?, ?, '')",
                    (iso, value),
                )
        rules = {item["rule"] for item in alerts.weekly_findings(conn, date(2026, 11, 30))}
        assert "weight_flat" in rules


def test_checkin_late_findings():
    with connection() as conn:
        clear(conn)
        from app.db import set_setting

        set_setting(conn, "schedule", {"enabled": True, "wake_time": "07:00", "sleep_time": "23:30", "grace_minutes": 15})
        morning = datetime(2026, 12, 1, 8, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        rules = {item["rule"] for item in alerts.run_checkin_check(morning)}
        assert "wake_late" in rules
        assert "sleep_late" not in rules

        night = datetime(2026, 12, 1, 23, 45, tzinfo=ZoneInfo("Asia/Shanghai"))
        rules = {item["rule"] for item in alerts.run_checkin_check(night)}
        assert "sleep_late" in rules
