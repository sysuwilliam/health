import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import DATA_DIR, DB_PATH, TZ
from .seed_data import EXERCISES

SCHEMA = """
CREATE TABLE IF NOT EXISTS days (
    date TEXT PRIMARY KEY,
    morning_weight REAL,
    sleep_hours REAL,
    calories INTEGER,
    protein_g INTEGER,
    meals INTEGER,
    creatine INTEGER,
    entry_done INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    wake_at TEXT,
    sleep_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    plan_type TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    target_sets INTEGER NOT NULL DEFAULT 4,
    reps_min INTEGER,
    reps_max INTEGER,
    reps_unit TEXT NOT NULL DEFAULT 'reps',
    min_increment REAL NOT NULL DEFAULT 1,
    default_weight REAL,
    load_direction TEXT NOT NULL DEFAULT 'up',
    setup_note TEXT,
    instruction TEXT,
    image TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    plan_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done',
    duration_min INTEGER,
    pain INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    set_index INTEGER NOT NULL,
    weight REAL,
    reps INTEGER,
    left_reps INTEGER,
    rir INTEGER,
    note TEXT
);
CREATE TABLE IF NOT EXISTS measurements (
    date TEXT PRIMARY KEY,
    waist_cm REAL,
    chest_cm REAL,
    arm_cm REAL,
    thigh_cm REAL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS weekly_reviews (
    week_start TEXT PRIMARY KEY,
    avg_weight REAL,
    training_days INTEGER,
    avg_calories REAL,
    avg_protein REAL,
    waist_cm REAL,
    adjustment TEXT,
    generated_at TEXT,
    emailed_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS diet_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    path TEXT NOT NULL,
    original_name TEXT,
    mime TEXT,
    size INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',
    analysis TEXT,
    created_at TEXT,
    analyzed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_diet_date ON diet_photos(date);
CREATE TABLE IF NOT EXISTS alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule TEXT NOT NULL,
    sent_on TEXT NOT NULL,
    kind TEXT,
    payload TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_date ON sessions(date);
CREATE INDEX IF NOT EXISTS idx_sets_session ON sets(session_id);
CREATE INDEX IF NOT EXISTS idx_sets_exercise ON sets(exercise_id);
"""

DEFAULT_SETTINGS = {
    "targets": {
        "calories": 3400,
        "protein_g": 130,
        "target_weight": 80.0,
        "start_weight": 70.0,
        "target_date": "2027-03-01",
    },
    "training_days": {"1": "upper_a", "2": "upper_b", "4": "upper_a", "6": "upper_b"},
    "alerts": {
        "enabled": True,
        "adaptation_until": "2026-12-15",
        "rules": {
            "morning_weight": True,
            "training_missing": True,
            "calories_low": True,
            "protein_low": True,
            "no_data": True,
            "weekly_training": True,
            "weight_flat": True,
            "waist_fast": True,
        },
    },
    "schedule": {
        "enabled": True,
        "wake_time": "07:00",
        "sleep_time": "23:30",
        "grace_minutes": 15,
    },
    "smtp": {
        "host": "",
        "port": 465,
        "user": "",
        "password": "",
        "sender": "",
        "recipient": "dengjj28@mail2.sysu.edu.cn",
        "ssl": True,
    },
}

TABLES = [
    "days",
    "exercises",
    "sessions",
    "sets",
    "measurements",
    "weekly_reviews",
    "diet_photos",
    "settings",
    "alert_log",
]


def now():
    return datetime.now(ZoneInfo(TZ))


def now_iso():
    return now().isoformat(timespec="seconds")


@contextmanager
def connection():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return json.loads(row["value"])


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def export_all(conn):
    data = {}
    for table in TABLES:
        data[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table}")]
    return data


def _ensure_column(conn, table, column, ddl):
    names = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in names:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db():
    with connection() as conn:
        conn.executescript(SCHEMA)
        _ensure_column(conn, "days", "wake_at", "wake_at TEXT")
        _ensure_column(conn, "days", "sleep_at", "sleep_at TEXT")
        for key, value in DEFAULT_SETTINGS.items():
            if conn.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone() is None:
                set_setting(conn, key, value)
        if conn.execute("SELECT COUNT(*) AS n FROM exercises").fetchone()["n"] == 0:
            for item in EXERCISES:
                conn.execute(
                    "INSERT INTO exercises(name, plan_type, sort, target_sets, reps_min, reps_max, "
                    "reps_unit, min_increment, default_weight, load_direction, setup_note, instruction, image) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        item["name"],
                        item["plan_type"],
                        item["sort"],
                        item["target_sets"],
                        item["reps_min"],
                        item["reps_max"],
                        item.get("reps_unit", "reps"),
                        item.get("min_increment", 1),
                        item.get("default_weight"),
                        item.get("load_direction", "up"),
                        item.get("setup_note", ""),
                        item.get("instruction", ""),
                        item.get("image", ""),
                    ),
                )
