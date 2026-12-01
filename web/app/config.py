import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("HEALTH_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "health.db"
BACKUP_DIR = DATA_DIR / "backup"
UPLOAD_DIR = DATA_DIR / "uploads"
STATIC_DIR = Path(__file__).resolve().parent / "static"
TZ = os.environ.get("HEALTH_TZ", "Asia/Shanghai")
SCHEDULER_ENABLED = os.environ.get("HEALTH_SCHEDULER", "1") != "0"


def secret_key():
    env = os.environ.get("HEALTH_SECRET")
    if env:
        return env
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret_key"
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_hex(32)
    path.write_text(key)
    path.chmod(0o600)
    return key
