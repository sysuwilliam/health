import smtplib
import ssl
from email.message import EmailMessage

from .db import get_setting


def send(conn, subject, body):
    cfg = get_setting(conn, "smtp", {}) or {}
    host = (cfg.get("host") or "").strip()
    recipient = (cfg.get("recipient") or "").strip()
    if not host or not recipient:
        return False, "SMTP 未配置"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg.get("sender") or cfg.get("user")
    message["To"] = recipient
    message.set_content(body)
    port = int(cfg.get("port") or 465)
    try:
        if cfg.get("ssl", True):
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=20) as smtp:
                smtp.login(cfg["user"], cfg["password"])
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(cfg["user"], cfg["password"])
                smtp.send_message(message)
    except Exception as exc:
        return False, str(exc)
    return True, ""
