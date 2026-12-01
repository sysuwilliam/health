import json
import shutil
from datetime import date, datetime, timedelta

from .config import BACKUP_DIR, DB_PATH
from .db import connection, export_all, get_setting, now
from .mailer import send

PLAN_LABELS = {
    "upper_a": "上肢 A",
    "upper_b": "上肢 B",
    "lower_a": "下肢 A",
    "lower_b": "下肢 B",
    "rest": "休息",
    "other": "其他",
}


def week_start(day):
    return day - timedelta(days=day.weekday())


def _rule(key, title, action):
    return {"rule": key, "title": title, "action": action}


def _rules(conn):
    return (get_setting(conn, "alerts", {}) or {}).get("rules", {})


def _targets(conn):
    return get_setting(conn, "targets", {}) or {}


def _training_days(conn):
    return get_setting(conn, "training_days", {}) or {}


def daily_findings(conn, today):
    findings = []
    rules = _rules(conn)
    targets = _targets(conn)
    iso = today.isoformat()
    day = conn.execute("SELECT * FROM days WHERE date = ?", (iso,)).fetchone()
    if rules.get("morning_weight", True) and (day is None or day["morning_weight"] is None):
        findings.append(_rule("morning_weight", "今天还没有晨重", "明早起床、如厕后、早餐前先称一次，30 秒。"))

    plan = _training_days(conn).get(str(today.isoweekday()))
    if rules.get("training_missing", True) and plan and plan != "rest":
        done = conn.execute(
            "SELECT 1 FROM sessions WHERE date = ? AND status IN ('done','partial') LIMIT 1",
            (iso,),
        ).fetchone()
        if not done:
            findings.append(
                _rule(
                    "training_missing",
                    f"今天计划{PLAN_LABELS.get(plan, plan)}，还没有训练记录",
                    "时间不够就做前三个动作各两组，也算完成。",
                )
            )

    if day is not None and day["entry_done"]:
        calorie_target = targets.get("calories") or 0
        if rules.get("calories_low", True) and day["calories"] is not None and calorie_target:
            if day["calories"] < calorie_target * 0.9:
                findings.append(
                    _rule(
                        "calories_low",
                        f"今天热量 {day['calories']} kcal，低于目标 {calorie_target} 的 90%",
                        "睡前补一杯牛奶或一份主食。",
                    )
                )
        protein_target = targets.get("protein_g") or 0
        if rules.get("protein_low", True) and day["protein_g"] is not None and protein_target:
            if day["protein_g"] < protein_target * 0.9:
                findings.append(
                    _rule(
                        "protein_low",
                        f"今天蛋白质 {day['protein_g']} g，低于目标 {protein_target} g 的 90%",
                        "加一勺蛋白粉或两个鸡蛋。",
                    )
                )

    if rules.get("no_data", True):
        empty = 0
        for offset in range(3):
            d = (today - timedelta(days=offset)).isoformat()
            has_day = conn.execute(
                "SELECT 1 FROM days WHERE date = ? AND "
                "(morning_weight IS NOT NULL OR calories IS NOT NULL OR entry_done = 1) LIMIT 1",
                (d,),
            ).fetchone()
            has_session = conn.execute("SELECT 1 FROM sessions WHERE date = ? LIMIT 1", (d,)).fetchone()
            if not has_day and not has_session:
                empty += 1
        if empty >= 3:
            findings.append(_rule("no_data", "已经 3 天没有任何记录", "现在补昨天一行就够，别等补全。"))
    return findings


def _clock(value, fallback):
    try:
        hour, minute = str(value).split(":")[:2]
        return int(hour), int(minute)
    except Exception:
        return fallback


def run_checkin_check(current=None):
    current = current or now()
    with connection() as conn:
        schedule = get_setting(conn, "schedule", {}) or {}
        if not schedule.get("enabled", True):
            return []
        grace = int(schedule.get("grace_minutes") or 0)
        wake_h, wake_m = _clock(schedule.get("wake_time"), (7, 0))
        sleep_h, sleep_m = _clock(schedule.get("sleep_time"), (23, 30))
        wake_deadline = current.replace(hour=wake_h, minute=wake_m, second=0, microsecond=0) + timedelta(minutes=grace)
        sleep_deadline = current.replace(hour=sleep_h, minute=sleep_m, second=0, microsecond=0) + timedelta(minutes=grace)
        today = current.date()
        wake_day = today.isoformat()
        sleep_day = (today - timedelta(days=1)).isoformat() if current.hour < 4 else wake_day
        findings = []
        if current.hour < 14 and current >= wake_deadline:
            row = conn.execute("SELECT wake_at FROM days WHERE date = ?", (wake_day,)).fetchone()
            if row is None or not row["wake_at"]:
                findings.append(
                    _rule(
                        "wake_late",
                        f"过了 {schedule.get('wake_time')} 还没打起床卡",
                        "起来后点一下起床打卡。",
                    )
                )
        if current >= sleep_deadline or current.hour < 4:
            row = conn.execute("SELECT sleep_at FROM days WHERE date = ?", (sleep_day,)).fetchone()
            if row is None or not row["sleep_at"]:
                findings.append(
                    _rule(
                        "sleep_late",
                        f"过了 {schedule.get('sleep_time')} 还没打睡觉卡",
                        "准备睡时点一下睡觉打卡。",
                    )
                )
        fresh = []
        for item in findings:
            sent_on = sleep_day if item["rule"] == "sleep_late" else wake_day
            item["sent_on"] = sent_on
            duplicate = conn.execute(
                "SELECT 1 FROM alert_log WHERE rule = ? AND sent_on = ? LIMIT 1",
                (item["rule"], sent_on),
            ).fetchone()
            if duplicate is None:
                fresh.append(item)
        if not fresh:
            return findings
        subject = f"作息提醒 · {today.month}月{today.day}日"
        body = "\n".join(f"- {item['title']}。{item['action']}" for item in fresh)
        ok, _ = send(conn, subject, body)
        if ok:
            for item in fresh:
                conn.execute(
                    "INSERT INTO alert_log(rule, sent_on, kind, payload, created_at) VALUES(?, ?, 'checkin', ?, ?)",
                    (
                        item["rule"],
                        item["sent_on"],
                        json.dumps(item, ensure_ascii=False),
                        now().isoformat(timespec="seconds"),
                    ),
                )
        return findings


def job_checkin():
    run_checkin_check()


def week_stats(conn, ws):
    we = ws + timedelta(days=6)
    start, end = ws.isoformat(), we.isoformat()
    weights = [
        row["morning_weight"]
        for row in conn.execute(
            "SELECT morning_weight FROM days WHERE date BETWEEN ? AND ? AND morning_weight IS NOT NULL",
            (start, end),
        )
    ]
    calories = [
        row["calories"]
        for row in conn.execute(
            "SELECT calories FROM days WHERE date BETWEEN ? AND ? AND calories IS NOT NULL",
            (start, end),
        )
    ]
    protein = [
        row["protein_g"]
        for row in conn.execute(
            "SELECT protein_g FROM days WHERE date BETWEEN ? AND ? AND protein_g IS NOT NULL",
            (start, end),
        )
    ]
    training = conn.execute(
        "SELECT COUNT(DISTINCT date) AS n FROM sessions WHERE date BETWEEN ? AND ? AND status IN ('done','partial')",
        (start, end),
    ).fetchone()["n"]
    waist_row = conn.execute(
        "SELECT waist_cm FROM measurements WHERE date BETWEEN ? AND ? AND waist_cm IS NOT NULL ORDER BY date DESC LIMIT 1",
        (start, end),
    ).fetchone()
    wake_values = [
        row["wake_at"]
        for row in conn.execute(
            "SELECT wake_at FROM days WHERE date BETWEEN ? AND ? AND wake_at IS NOT NULL", (start, end)
        )
    ]
    sleep_values = [
        row["sleep_at"]
        for row in conn.execute(
            "SELECT sleep_at FROM days WHERE date BETWEEN ? AND ? AND sleep_at IS NOT NULL", (start, end)
        )
    ]

    def avg_clock(values):
        minutes = []
        for value in values:
            try:
                stamp = datetime.fromisoformat(value)
                minutes.append(stamp.hour * 60 + stamp.minute)
            except ValueError:
                continue
        if not minutes:
            return None
        total = round(sum(minutes) / len(minutes))
        return f"{total // 60:02d}:{total % 60:02d}"

    return {
        "week_start": start,
        "week_end": end,
        "avg_weight": round(sum(weights) / len(weights), 2) if weights else None,
        "weight_count": len(weights),
        "training_days": training,
        "avg_calories": round(sum(calories) / len(calories)) if calories else None,
        "avg_protein": round(sum(protein) / len(protein)) if protein else None,
        "waist_cm": waist_row["waist_cm"] if waist_row else None,
        "avg_wake": avg_clock(wake_values),
        "avg_sleep": avg_clock(sleep_values),
    }


def weekly_findings(conn, ws):
    findings = []
    rules = _rules(conn)
    stats = week_stats(conn, ws)
    if rules.get("weekly_training", True) and stats["training_days"] < 4:
        findings.append(
            _rule(
                "weekly_training",
                f"本周训练 {stats['training_days']}/4 次",
                "下周先保证 3 次，再谈强度。",
            )
        )
    if rules.get("weight_flat", True):
        series = [week_stats(conn, ws - timedelta(days=14)), week_stats(conn, ws - timedelta(days=7)), stats]
        if all(item["avg_weight"] is not None and item["weight_count"] >= 3 for item in series):
            delta = series[2]["avg_weight"] - series[0]["avg_weight"]
            if delta < 0.2:
                findings.append(
                    _rule(
                        "weight_flat",
                        f"两周平均体重只变化了 {delta:+.1f} kg",
                        "每天加一份主食或一杯牛奶，再不动就加到两顿。",
                    )
                )
    if rules.get("waist_fast", True):
        rows = conn.execute(
            "SELECT date, waist_cm FROM measurements WHERE waist_cm IS NOT NULL AND date <= ? ORDER BY date DESC LIMIT 8",
            (stats["week_end"],),
        ).fetchall()
        if len(rows) >= 2:
            latest, oldest = rows[0], rows[-1]
            gap = (date.fromisoformat(latest["date"]) - date.fromisoformat(oldest["date"])).days
            if gap >= 10 and latest["waist_cm"] - oldest["waist_cm"] > 1.0:
                findings.append(
                    _rule(
                        "waist_fast",
                        f"近 {gap} 天腰围增加 {latest['waist_cm'] - oldest['waist_cm']:.1f} cm",
                        "先别降热量，把训练量补到 4 次再观察两周。",
                    )
                )
    return findings


def save_weekly_review(conn, ws, stats):
    conn.execute(
        "INSERT INTO weekly_reviews(week_start, avg_weight, training_days, avg_calories, avg_protein, waist_cm, generated_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(week_start) DO UPDATE SET avg_weight = excluded.avg_weight, training_days = excluded.training_days, "
        "avg_calories = excluded.avg_calories, avg_protein = excluded.avg_protein, waist_cm = excluded.waist_cm, "
        "generated_at = excluded.generated_at",
        (
            stats["week_start"],
            stats["avg_weight"],
            stats["training_days"],
            stats["avg_calories"],
            stats["avg_protein"],
            stats["waist_cm"],
            now().isoformat(timespec="seconds"),
        ),
    )


def review_body(stats, findings, adjustment):
    lines = [f"本周复盘（{stats['week_start']} 至 {stats['week_end']}）", ""]
    lines.append(f"训练：{stats['training_days']} 次")
    if stats["avg_weight"] is not None:
        lines.append(f"平均晨重：{stats['avg_weight']} kg（记录 {stats['weight_count']} 天）")
    else:
        lines.append("平均晨重：本周没有数据")
    if stats["avg_calories"] is not None:
        lines.append(f"平均热量：{stats['avg_calories']} kcal")
    if stats["avg_protein"] is not None:
        lines.append(f"平均蛋白质：{stats['avg_protein']} g")
    if stats["waist_cm"] is not None:
        lines.append(f"腰围：{stats['waist_cm']} cm")
    if stats.get("avg_wake"):
        lines.append(f"平均起床：{stats['avg_wake']}")
    if stats.get("avg_sleep"):
        lines.append(f"平均睡觉：{stats['avg_sleep']}")
    lines.append("")
    if findings:
        lines.append("需要关注：")
        for item in findings:
            lines.append(f"- {item['title']}。{item['action']}")
    else:
        lines.append("本周没有发现明显问题。")
    if adjustment:
        lines.append("")
        lines.append(f"下周只改一件事：{adjustment}")
    return "\n".join(lines)


def _fresh(conn, findings, sent_on):
    fresh = []
    for item in findings:
        row = conn.execute(
            "SELECT 1 FROM alert_log WHERE rule = ? AND sent_on = ? LIMIT 1",
            (item["rule"], sent_on),
        ).fetchone()
        if row is None:
            fresh.append(item)
    return fresh


def _send(conn, subject, body, kind, sent_on, findings, log=True):
    ok, error = send(conn, subject, body)
    if not ok:
        return False
    if log:
        for item in findings:
            conn.execute(
                "INSERT INTO alert_log(rule, sent_on, kind, payload, created_at) VALUES(?, ?, ?, ?, ?)",
                (
                    item["rule"],
                    sent_on,
                    kind,
                    json.dumps(item, ensure_ascii=False),
                    now().isoformat(timespec="seconds"),
                ),
            )
    return True


def run_daily(today=None):
    today = today or now().date()
    with connection() as conn:
        cfg = get_setting(conn, "alerts", {}) or {}
        findings = daily_findings(conn, today)
        if not findings:
            return findings
        if not cfg.get("enabled", True):
            return findings
        adaptation = cfg.get("adaptation_until")
        if adaptation and today.isoformat() <= adaptation:
            return findings
        fresh = _fresh(conn, findings, today.isoformat())
        if not fresh:
            return findings
        subject = f"Health Plan · {today.month}月{today.day}日 · {len(fresh)} 项待办"
        body = f"今天的检查（{today.isoformat()}）\n\n" + "\n".join(
            f"- {item['title']}。{item['action']}" for item in fresh
        )
        _send(conn, subject, body, "daily", today.isoformat(), fresh)
        return findings


def run_weekly(today=None):
    today = today or now().date()
    ws = week_start(today)
    with connection() as conn:
        stats = week_stats(conn, ws)
        findings = weekly_findings(conn, ws)
        save_weekly_review(conn, ws, stats)
        row = conn.execute("SELECT adjustment FROM weekly_reviews WHERE week_start = ?", (ws.isoformat(),)).fetchone()
        adjustment = row["adjustment"] if row and row["adjustment"] else ""
        subject = f"Health Plan 周复盘 · {ws.month}月{ws.day}日当周"
        body = review_body(stats, findings, adjustment)
        _send(conn, subject, body, "weekly", today.isoformat(), findings)
        try:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            if DB_PATH.exists():
                shutil.copy2(DB_PATH, BACKUP_DIR / f"health-{today.isoformat()}.db")
        except OSError:
            pass
        return {"stats": stats, "findings": findings}


def job_daily():
    run_daily()


def job_weekly():
    run_weekly()


def job_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    with connection() as conn:
        data = export_all(conn)
    path = BACKUP_DIR / f"{now().date().isoformat()}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
