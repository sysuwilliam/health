import json
import uuid
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import alerts, analyzer
from .config import DATA_DIR, UPLOAD_DIR
from .db import connection, get_setting, now, set_setting
from .mailer import send

router = APIRouter()


class DayIn(BaseModel):
    morning_weight: float | None = None
    sleep_hours: float | None = None
    calories: int | None = None
    protein_g: int | None = None
    meals: int | None = None
    creatine: bool | None = None
    entry_done: bool | None = None
    note: str | None = None


class SetIn(BaseModel):
    exercise_id: int
    set_index: int
    weight: float | None = None
    reps: int | None = None
    left_reps: int | None = None
    rir: int | None = None
    note: str | None = None


class SessionIn(BaseModel):
    date: str
    plan_type: str
    status: str = "done"
    duration_min: int | None = None
    pain: bool = False
    note: str | None = None
    sets: list[SetIn] = []


class SettingsIn(BaseModel):
    targets: dict | None = None
    training_days: dict | None = None
    alerts: dict | None = None
    schedule: dict | None = None
    smtp: dict | None = None


class ReviewIn(BaseModel):
    adjustment: str = ""


class ExerciseIn(BaseModel):
    name: str
    plan_type: str
    target_sets: int = 4
    reps_min: int = 8
    reps_max: int = 12
    reps_unit: str = "reps"
    min_increment: float = 1
    default_weight: float | None = None
    load_direction: str = "up"
    instruction: str = ""
    image: str = ""


class ActiveIn(BaseModel):
    active: bool


class MeasurementIn(BaseModel):
    waist_cm: float | None = None
    chest_cm: float | None = None
    arm_cm: float | None = None
    thigh_cm: float | None = None
    note: str | None = None


def _public_smtp(conn):
    smtp = dict(get_setting(conn, "smtp", {}) or {})
    smtp.pop("password", None)
    smtp["configured"] = bool(get_setting(conn, "smtp", {}).get("host") and get_setting(conn, "smtp", {}).get("recipient"))
    return smtp


def _last_sets(conn, exercise_id, before):
    row = conn.execute(
        "SELECT s.id, s.date FROM sets st JOIN sessions s ON s.id = st.session_id "
        "WHERE st.exercise_id = ? AND s.date < ? AND s.status IN ('done','partial') "
        "ORDER BY s.date DESC, s.id DESC LIMIT 1",
        (exercise_id, before),
    ).fetchone()
    if row is None:
        return None
    sets = conn.execute(
        "SELECT set_index, weight, reps, left_reps FROM sets "
        "WHERE session_id = ? AND exercise_id = ? ORDER BY set_index",
        (row["id"], exercise_id),
    ).fetchall()
    return {"date": row["date"], "sets": [dict(item) for item in sets]}


def _insert_sets(conn, session_id, items):
    for item in items:
        conn.execute(
            "INSERT INTO sets(session_id, exercise_id, set_index, weight, reps, left_reps, rir, note) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                item.exercise_id,
                item.set_index,
                item.weight,
                item.reps,
                item.left_reps,
                item.rir,
                item.note,
            ),
        )


def _session_dict(conn, session_id):
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        return None
    session = dict(row)
    session["sets"] = [
        dict(item)
        for item in conn.execute(
            "SELECT st.*, e.name AS exercise_name FROM sets st JOIN exercises e ON e.id = st.exercise_id "
            "WHERE st.session_id = ? ORDER BY st.exercise_id, st.set_index",
            (session_id,),
        )
    ]
    return session


@router.get("/api/bootstrap")
def bootstrap():
    with connection() as conn:
        return {
            "today": now().date().isoformat(),
            "targets": get_setting(conn, "targets", {}),
            "training_days": get_setting(conn, "training_days", {}),
            "alerts": get_setting(conn, "alerts", {}),
            "schedule": get_setting(conn, "schedule", {}),
            "analyzer_configured": analyzer.configured(),
            "smtp": _public_smtp(conn),
            "plan_labels": alerts.PLAN_LABELS,
            "exercises": [
                dict(item)
                for item in conn.execute("SELECT * FROM exercises WHERE active = 1 ORDER BY plan_type, sort")
            ],
            "exercises_all": [
                dict(item)
                for item in conn.execute("SELECT * FROM exercises ORDER BY active DESC, plan_type, sort")
            ],
        }


@router.get("/api/day/{day_iso}")
def get_day(day_iso: str, plan_type: str | None = None):
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        planned = (get_setting(conn, "training_days", {}) or {}).get(str(day.isoweekday()))
        row = conn.execute("SELECT * FROM days WHERE date = ?", (day_iso,)).fetchone()
        sessions = []
        for item in conn.execute("SELECT id FROM sessions WHERE date = ? ORDER BY id", (day_iso,)):
            session = _session_dict(conn, item["id"])
            if session:
                sessions.append(session)
        plan_type = plan_type or (sessions[0]["plan_type"] if sessions else planned)
        exercises = (
            [
                dict(item)
                for item in conn.execute(
                    "SELECT * FROM exercises WHERE active = 1 AND plan_type = ? ORDER BY sort",
                    (plan_type,),
                )
            ]
            if plan_type
            else []
        )
        prefill = {str(item["id"]): _last_sets(conn, item["id"], day_iso) for item in exercises}
        measurement = conn.execute("SELECT * FROM measurements WHERE date = ?", (day_iso,)).fetchone()
        last_sleep = conn.execute(
            "SELECT date, sleep_at FROM days WHERE sleep_at IS NOT NULL AND date <= ? ORDER BY date DESC LIMIT 1",
            (day_iso,),
        ).fetchone()
        return {
            "date": day_iso,
            "measurement": dict(measurement) if measurement else None,
            "last_sleep": dict(last_sleep) if last_sleep else None,
            "weekday": day.isoweekday(),
            "planned_type": planned,
            "plan_type": plan_type,
            "day": dict(row) if row else None,
            "sessions": sessions,
            "exercises": exercises,
            "prefill": prefill,
        }


@router.put("/api/day/{day_iso}")
def put_day(day_iso: str, payload: DayIn):
    try:
        date.fromisoformat(day_iso)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        conn.execute(
            "INSERT INTO days(date, morning_weight, sleep_hours, calories, protein_g, meals, creatine, entry_done, note, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(date) DO UPDATE SET morning_weight = excluded.morning_weight, sleep_hours = excluded.sleep_hours, "
            "calories = excluded.calories, protein_g = excluded.protein_g, meals = excluded.meals, creatine = excluded.creatine, "
            "entry_done = excluded.entry_done, note = excluded.note, updated_at = excluded.updated_at",
            (
                day_iso,
                payload.morning_weight,
                payload.sleep_hours,
                payload.calories,
                payload.protein_g,
                payload.meals,
                1 if payload.creatine else 0,
                1 if payload.entry_done else 0,
                payload.note,
                now().isoformat(timespec="seconds"),
            ),
        )
    return {"ok": True}


@router.put("/api/measurements/{day_iso}")
def put_measurement(day_iso: str, payload: MeasurementIn):
    try:
        date.fromisoformat(day_iso)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        conn.execute(
            "INSERT INTO measurements(date, waist_cm, chest_cm, arm_cm, thigh_cm, note) VALUES(?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(date) DO UPDATE SET waist_cm = excluded.waist_cm, chest_cm = excluded.chest_cm, "
            "arm_cm = excluded.arm_cm, thigh_cm = excluded.thigh_cm, note = excluded.note",
            (day_iso, payload.waist_cm, payload.chest_cm, payload.arm_cm, payload.thigh_cm, payload.note),
        )
    return {"ok": True}


@router.post("/api/sessions")
def create_session(payload: SessionIn):
    try:
        date.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        cursor = conn.execute(
            "INSERT INTO sessions(date, plan_type, status, duration_min, pain, note, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (
                payload.date,
                payload.plan_type,
                payload.status,
                payload.duration_min,
                1 if payload.pain else 0,
                payload.note,
                now().isoformat(timespec="seconds"),
            ),
        )
        session_id = cursor.lastrowid
        _insert_sets(conn, session_id, payload.sets)
        return _session_dict(conn, session_id)


@router.put("/api/sessions/{session_id}")
def update_session(session_id: int, payload: SessionIn):
    with connection() as conn:
        row = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="训练记录不存在")
        conn.execute(
            "UPDATE sessions SET plan_type = ?, status = ?, duration_min = ?, pain = ?, note = ? WHERE id = ?",
            (
                payload.plan_type,
                payload.status,
                payload.duration_min,
                1 if payload.pain else 0,
                payload.note,
                session_id,
            ),
        )
        conn.execute("DELETE FROM sets WHERE session_id = ?", (session_id,))
        _insert_sets(conn, session_id, payload.sets)
        return _session_dict(conn, session_id)


@router.delete("/api/sessions/{session_id}")
def delete_session(session_id: int):
    with connection() as conn:
        conn.execute("DELETE FROM sets WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return {"ok": True}


@router.get("/api/trends")
def trends():
    with connection() as conn:
        weight_rows = [
            dict(item)
            for item in conn.execute(
                "SELECT date, morning_weight FROM days WHERE morning_weight IS NOT NULL ORDER BY date"
            )
        ]
        weight = []
        values = [item["morning_weight"] for item in weight_rows]
        for index, item in enumerate(weight_rows):
            window = values[max(0, index - 6): index + 1]
            weight.append(
                {
                    "date": item["date"],
                    "value": item["morning_weight"],
                    "avg7": round(sum(window) / len(window), 2) if len(window) >= 2 else None,
                }
            )
        waist = [
            dict(item)
            for item in conn.execute(
                "SELECT date, waist_cm FROM measurements WHERE waist_cm IS NOT NULL ORDER BY date"
            )
        ]
        session_rows = conn.execute(
            "SELECT date FROM sessions WHERE status IN ('done','partial') ORDER BY date"
        ).fetchall()
        weeks = {}
        for item in session_rows:
            key = alerts.week_start(date.fromisoformat(item["date"])).isoformat()
            weeks[key] = weeks.get(key, 0) + 1
        progress = []
        for exercise in conn.execute("SELECT id, name, plan_type FROM exercises WHERE active = 1 ORDER BY plan_type, sort"):
            points = [
                {
                    "date": item["date"],
                    "top_weight": item["top_weight"],
                    "top_reps": item["top_reps"],
                    "volume": item["volume"],
                }
                for item in conn.execute(
                    "SELECT s.date AS date, MAX(COALESCE(st.weight, 0)) AS top_weight, "
                    "MAX(COALESCE(st.reps, 0)) AS top_reps, SUM(COALESCE(st.weight, 0) * COALESCE(st.reps, 0)) AS volume "
                    "FROM sets st JOIN sessions s ON s.id = st.session_id "
                    "WHERE st.exercise_id = ? AND s.status IN ('done','partial') GROUP BY s.date ORDER BY s.date",
                    (exercise["id"],),
                )
            ]
            progress.append({"id": exercise["id"], "name": exercise["name"], "plan_type": exercise["plan_type"], "points": points})
        streak = 0
        cursor = now().date()
        while streak < 365:
            iso = cursor.isoformat()
            has_day = conn.execute("SELECT 1 FROM days WHERE date = ? AND entry_done = 1", (iso,)).fetchone()
            has_session = conn.execute("SELECT 1 FROM sessions WHERE date = ? LIMIT 1", (iso,)).fetchone()
            if not has_day and not has_session:
                break
            streak += 1
            cursor = cursor - timedelta(days=1)
        logged_dates = [
            item["date"]
            for item in conn.execute(
                "SELECT date FROM days WHERE entry_done = 1 OR morning_weight IS NOT NULL "
                "OR calories IS NOT NULL ORDER BY date"
            )
        ]
        return {
            "weight": weight,
            "waist": waist,
            "training": [{"week": key, "days": value} for key, value in sorted(weeks.items())],
            "session_dates": [item["date"] for item in session_rows],
            "logged_dates": logged_dates,
            "progress": progress,
            "streak": streak,
        }


@router.get("/api/review/{week_iso}")
def get_review(week_iso: str):
    try:
        ws = date.fromisoformat(week_iso)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        stats = alerts.week_stats(conn, ws)
        row = conn.execute("SELECT * FROM weekly_reviews WHERE week_start = ?", (week_iso,)).fetchone()
        return {
            "stats": stats,
            "review": dict(row) if row else None,
            "findings": alerts.weekly_findings(conn, ws),
        }


@router.put("/api/review/{week_iso}")
def put_review(week_iso: str, payload: ReviewIn):
    try:
        ws = date.fromisoformat(week_iso)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    with connection() as conn:
        stats = alerts.week_stats(conn, ws)
        alerts.save_weekly_review(conn, ws, stats)
        conn.execute("UPDATE weekly_reviews SET adjustment = ? WHERE week_start = ?", (payload.adjustment, week_iso))
    return {"ok": True}


@router.post("/api/exercises")
def create_exercise(payload: ExerciseIn):
    with connection() as conn:
        sort = conn.execute(
            "SELECT COALESCE(MAX(sort), 0) + 1 AS n FROM exercises WHERE plan_type = ?",
            (payload.plan_type,),
        ).fetchone()["n"]
        cursor = conn.execute(
            "INSERT INTO exercises(name, plan_type, sort, target_sets, reps_min, reps_max, reps_unit, "
            "min_increment, default_weight, load_direction, instruction, image) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                payload.name.strip(),
                payload.plan_type,
                sort,
                payload.target_sets,
                payload.reps_min,
                payload.reps_max,
                payload.reps_unit,
                payload.min_increment,
                payload.default_weight,
                payload.load_direction,
                payload.instruction,
                payload.image,
            ),
        )
        row = conn.execute("SELECT * FROM exercises WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)


@router.put("/api/exercises/{exercise_id}/active")
def set_exercise_active(exercise_id: int, payload: ActiveIn):
    with connection() as conn:
        conn.execute("UPDATE exercises SET active = ? WHERE id = ?", (1 if payload.active else 0, exercise_id))
    return {"ok": True}




def _photo_dict(row):
    item = dict(row)
    item["url"] = f"/api/diet/photos/{row['id']}/file"
    return item


@router.post("/api/checkin/{kind}")
def checkin(kind: str):
    if kind not in ("wake", "sleep"):
        raise HTTPException(status_code=400, detail="未知打卡类型")
    current = now()
    day = current.date()
    if kind == "sleep" and current.hour < 4:
        day = day - timedelta(days=1)
    iso = day.isoformat()
    column = "wake_at" if kind == "wake" else "sleep_at"
    with connection() as conn:
        conn.execute(
            f"INSERT INTO days(date, {column}) VALUES(?, ?) "
            f"ON CONFLICT(date) DO UPDATE SET {column} = excluded.{column}",
            (iso, current.isoformat(timespec="minutes")),
        )
        row = conn.execute("SELECT * FROM days WHERE date = ?", (iso,)).fetchone()
    return dict(row)


@router.delete("/api/checkin/{kind}")
def clear_checkin(kind: str):
    if kind not in ("wake", "sleep"):
        raise HTTPException(status_code=400, detail="未知打卡类型")
    current = now()
    day = current.date()
    if kind == "sleep" and current.hour < 4:
        day = day - timedelta(days=1)
    column = "wake_at" if kind == "wake" else "sleep_at"
    with connection() as conn:
        conn.execute(f"UPDATE days SET {column} = NULL WHERE date = ?", (day.isoformat(),))
    return {"ok": True}


@router.post("/api/diet/photos")
async def upload_diet_photo(file: UploadFile = File(...), date_str: str = Form("")):
    day = date_str or now().date().isoformat()
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不对")
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="只支持图片")
    target_dir = UPLOAD_DIR / day
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp", ".heic"):
        suffix = ".jpg"
    target = target_dir / f"{uuid.uuid4().hex}{suffix}"
    size = 0
    with target.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 20 * 1024 * 1024:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="单张图片不能超过 20MB")
            out.write(chunk)
    relative = str(target.relative_to(DATA_DIR))
    with connection() as conn:
        cursor = conn.execute(
            "INSERT INTO diet_photos(date, path, original_name, mime, size, status, created_at) "
            "VALUES(?, ?, ?, ?, ?, 'pending', ?)",
            (day, relative, file.filename, file.content_type, size, now().isoformat(timespec="seconds")),
        )
        row = conn.execute("SELECT * FROM diet_photos WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _photo_dict(row)


@router.get("/api/diet/photos")
def list_diet_photos(date_str: str | None = None, start: str | None = None, end: str | None = None):
    with connection() as conn:
        if date_str:
            rows = conn.execute("SELECT * FROM diet_photos WHERE date = ? ORDER BY id", (date_str,))
        elif start and end:
            rows = conn.execute(
                "SELECT * FROM diet_photos WHERE date BETWEEN ? AND ? ORDER BY date, id", (start, end)
            )
        else:
            rows = conn.execute("SELECT * FROM diet_photos ORDER BY date DESC, id DESC LIMIT 60")
        return [_photo_dict(row) for row in rows]


@router.get("/api/diet/photos/{photo_id}/file")
def diet_photo_file(photo_id: int):
    with connection() as conn:
        row = conn.execute("SELECT * FROM diet_photos WHERE id = ?", (photo_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="照片不存在")
    path = DATA_DIR / row["path"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path, media_type=row["mime"] or "image/jpeg")


@router.delete("/api/diet/photos/{photo_id}")
def delete_diet_photo(photo_id: int):
    with connection() as conn:
        row = conn.execute("SELECT * FROM diet_photos WHERE id = ?", (photo_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="照片不存在")
        conn.execute("DELETE FROM diet_photos WHERE id = ?", (photo_id,))
    path = DATA_DIR / row["path"]
    path.unlink(missing_ok=True)
    return {"ok": True}


@router.post("/api/diet/analyze")
def analyze_diet():
    with connection() as conn:
        done = analyzer.analyze_pending()
        pending = conn.execute("SELECT COUNT(*) AS n FROM diet_photos WHERE status = 'pending'").fetchone()["n"]
    return {"analyzed": done, "pending": pending, "configured": analyzer.configured()}

@router.get("/api/settings")
def get_settings():
    with connection() as conn:
        return {
            "targets": get_setting(conn, "targets", {}),
            "training_days": get_setting(conn, "training_days", {}),
            "alerts": get_setting(conn, "alerts", {}),
            "schedule": get_setting(conn, "schedule", {}),
            "analyzer_configured": analyzer.configured(),
            "smtp": _public_smtp(conn),
        }


@router.put("/api/settings")
def put_settings(payload: SettingsIn):
    with connection() as conn:
        if payload.targets is not None:
            set_setting(conn, "targets", payload.targets)
        if payload.training_days is not None:
            set_setting(conn, "training_days", payload.training_days)
        if payload.alerts is not None:
            set_setting(conn, "alerts", payload.alerts)
        if payload.schedule is not None:
            set_setting(conn, "schedule", payload.schedule)
        if payload.smtp is not None:
            current = dict(get_setting(conn, "smtp", {}) or {})
            updated = dict(payload.smtp)
            if not updated.get("password"):
                updated["password"] = current.get("password", "")
            set_setting(conn, "smtp", updated)
    return {"ok": True}


@router.post("/api/email/test")
def email_test():
    with connection() as conn:
        ok, error = send(conn, "Health Plan · 测试邮件", "这是一封测试邮件。收到说明 SMTP 配置正确。")
    return {"ok": ok, "error": error}


@router.get("/api/alerts")
def get_alerts():
    today = now().date()
    with connection() as conn:
        return {
            "date": today.isoformat(),
            "daily": alerts.daily_findings(conn, today),
            "weekly": alerts.weekly_findings(conn, alerts.week_start(today)),
        }


@router.get("/api/export")
def export_data():
    with connection() as conn:
        data = {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in (
            "days",
            "exercises",
            "sessions",
            "sets",
            "measurements",
            "weekly_reviews",
            "diet_photos",
            "alert_log",
        )}
        settings_rows = [dict(row) for row in conn.execute("SELECT key, value FROM settings")]
        for row in settings_rows:
            if row["key"] == "smtp":
                smtp = json.loads(row["value"])
                smtp["password"] = "***"
                row["value"] = json.dumps(smtp, ensure_ascii=False)
        data["settings"] = settings_rows
    return JSONResponse(data)
