import base64
import json
import os
import urllib.request

from .config import DATA_DIR
from .db import connection, now

PROMPT = "识别这张饮食照片：估算总热量(kcal)和蛋白质(g)，列出主要食物。输出三行：热量、蛋白质、食物。"


def configured():
    return bool(os.environ.get("HEALTH_ANALYZER_URL") and os.environ.get("HEALTH_ANALYZER_MODEL"))


def _analyze_one(row):
    url = os.environ.get("HEALTH_ANALYZER_URL", "").rstrip("/")
    model = os.environ.get("HEALTH_ANALYZER_MODEL", "")
    key = os.environ.get("HEALTH_ANALYZER_KEY", "")
    if not url or not model:
        return None, "未配置分析模型"
    path = DATA_DIR / row["path"]
    if not path.exists():
        return None, "文件不存在"
    encoded = base64.b64encode(path.read_bytes()).decode()
    mime = row["mime"] or "image/jpeg"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你是饮食记录助手。只输出简洁中文，不要客套。"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                ],
            },
        ],
        "max_tokens": 400,
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(
        f"{url}/chat/completions",
        data=json.dumps(payload).encode(),
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            data = json.loads(response.read().decode())
        text = data["choices"][0]["message"]["content"]
        return text.strip(), None
    except Exception as exc:
        return None, str(exc)


def analyze_pending(limit=5):
    if not configured():
        return 0
    done = 0
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM diet_photos WHERE status = 'pending' ORDER BY id LIMIT ?", (limit,)
        ).fetchall()
        for row in rows:
            text, error = _analyze_one(row)
            stamp = now().isoformat(timespec="seconds")
            if text:
                conn.execute(
                    "UPDATE diet_photos SET status = 'done', analysis = ?, analyzed_at = ? WHERE id = ?",
                    (text, stamp, row["id"]),
                )
                done += 1
            else:
                conn.execute(
                    "UPDATE diet_photos SET status = 'error', analysis = ?, analyzed_at = ? WHERE id = ?",
                    (error, stamp, row["id"]),
                )
    return done


def job_analyze():
    analyze_pending()
