import json
import smtplib
import urllib.request
from datetime import date, datetime
from email.message import EmailMessage
from typing import List, Optional
from sqlalchemy.orm import Session
from app.core.config import (
    BASE_PUBLIC_URL, EXPORTS_DIR, OFFLINE_QUEUE_ONLY,
    SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_USER,
    TELEGRAM_BOT_TOKEN, TELEGRAM_DEFAULT_CHAT_ID,
    ZALO_BOT_TOKEN, ZALO_DEFAULT_CHAT_ID, ZALO_WEBHOOK_URL,
)
from app.models.entities import OtherTask, TeachingAssignment, User

OUTBOX_FILE = EXPORTS_DIR / "outbox_reminders.jsonl"


def _queue_outbox(channel: str, recipient: str, subject: str, body: str, reason: str = "") -> dict:
    record = {
        "created_at": datetime.utcnow().isoformat() + "Z",
        "channel": channel, "recipient": recipient, "subject": subject,
        "body": body, "status": "PENDING", "reason": reason,
    }
    with OUTBOX_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _post_json(url: str, payload: dict, headers: Optional[dict] = None, timeout: int = 10) -> dict:
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return {"http_status": resp.status, "body": resp.read().decode("utf-8", errors="replace")}


def send_email_message(to_email: str, subject: str, body: str) -> dict:
    if not to_email:
        return {"status": "skipped", "reason": "missing_email"}
    if OFFLINE_QUEUE_ONLY or not SMTP_HOST:
        _queue_outbox("email", to_email, subject, body, "offline_or_smtp_not_configured")
        return {"status": "queued", "reason": "offline_or_smtp_not_configured"}
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = SMTP_FROM or SMTP_USER or "noreply@nhom1.local"
        msg["To"] = to_email
        msg.set_content(body)
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return {"status": "sent"}
    except Exception as exc:
        _queue_outbox("email", to_email, subject, body, str(exc))
        return {"status": "queued", "reason": str(exc)}


def send_telegram_message(text: str, chat_id: Optional[str] = None) -> dict:
    target = chat_id or TELEGRAM_DEFAULT_CHAT_ID
    if not target:
        return {"status": "skipped", "reason": "missing_chat_id"}
    if OFFLINE_QUEUE_ONLY or not TELEGRAM_BOT_TOKEN:
        _queue_outbox("telegram", target, "Telegram Notification", text, "offline_or_token_missing")
        return {"status": "queued", "reason": "offline_or_token_missing"}
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        _post_json(url, {"chat_id": target, "text": text})
        return {"status": "sent"}
    except Exception as exc:
        _queue_outbox("telegram", target, "Telegram Notification", text, str(exc))
        return {"status": "queued", "reason": str(exc)}


def send_zalo_message(text: str, chat_id: Optional[str] = None) -> dict:
    target = chat_id or ZALO_DEFAULT_CHAT_ID
    if not (ZALO_WEBHOOK_URL or ZALO_BOT_TOKEN):
        _queue_outbox("zalo", target or "default", "Zalo Notification", text, "zalo_not_configured")
        return {"status": "queued", "reason": "zalo_not_configured"}
    url = ZALO_WEBHOOK_URL or "https://bot-api.zaloplatforms.com/bot/sendMessage"
    headers = {"Authorization": f"Bearer {ZALO_BOT_TOKEN}"} if ZALO_BOT_TOKEN else {}
    try:
        _post_json(url, {"chat_id": target, "text": text}, headers=headers)
        return {"status": "sent"}
    except Exception as exc:
        _queue_outbox("zalo", target or "default", "Zalo Notification", text, str(exc))
        return {"status": "queued", "reason": str(exc)}


def notify_assignment_change(user: User, assignment: TeachingAssignment, event_type: str, channels: List[str]) -> dict:
    cal_url = f"{BASE_PUBLIC_URL}/api/v1/calendar/ics/{user.calendar_token}" if user.calendar_token else ""
    subject = f"[Lich phan cong] {event_type}: {assignment.course.name} ({assignment.class_code})"
    body = (
        f"Chao thay/co {user.full_name},\n\n"
        f"Lich phan cong giang day vua duoc {event_type}:\n"
        f"- Hoc phan: {assignment.course.name} ({assignment.class_code})\n"
        f"- Hoc ky: {assignment.semester}\n"
        f"- Thoi gian: Thu {assignment.day_of_week}, tiet {assignment.start_period}-{assignment.end_period}\n"
        f"- Phong: {assignment.room}\n"
        f"- So gio quy doi: {assignment.hours}\n"
        f"- Link dong bo lich Google Calendar / Outlook (.ics): {cal_url}\n"
    )
    results = {}
    if "email" in channels:
        results["email"] = send_email_message(user.email, subject, body)
    if "telegram" in channels:
        results["telegram"] = send_telegram_message(body, user.telegram_chat_id)
    if "zalo" in channels:
        results["zalo"] = send_zalo_message(body, user.zalo_chat_id)
    return results


def notify_task_assigned(user: User, task: OtherTask, channels: List[str]) -> dict:
    subject = f"[Nhiem vu moi] {task.title}"
    body = (
        f"Chao thay/co {user.full_name},\n\n"
        f"Ban vua duoc giao nhiem vu moi:\n"
        f"- Tieu de: {task.title}\n"
        f"- Loai: {task.category}\n"
        f"- Han chot: {task.deadline}\n"
        f"- Gio quy doi: {task.converted_hours}\n"
    )
    results = {}
    if "email" in channels:
        results["email"] = send_email_message(user.email, subject, body)
    if "telegram" in channels:
        results["telegram"] = send_telegram_message(body, user.telegram_chat_id)
    if "zalo" in channels:
        results["zalo"] = send_zalo_message(body, user.zalo_chat_id)
    return results


def collect_deadline_reminders(db: Session, days_window: int = 3) -> list:
    today = date.today()
    tasks = db.query(OtherTask).filter(OtherTask.status != "APPROVED").all()
    items = []
    for t in tasks:
        if not t.deadline:
            continue
        days_left = (t.deadline - today).days
        if days_left <= days_window:
            u = t.lecturer.user
            items.append({
                "task_id": t.id, "title": t.title, "category": t.category,
                "deadline": t.deadline.isoformat(), "days_remaining": days_left,
                "lecturer_name": u.full_name, "email": u.email, "telegram_chat_id": u.telegram_chat_id,
            })
    return items


def run_deadline_reminders(db: Session, days_window: int = 3, channels: Optional[List[str]] = None) -> dict:
    channels = channels or ["email", "telegram"]
    reminders = collect_deadline_reminders(db, days_window=days_window)
    sent_results = []
    for r in reminders:
        subject = f"[Nhac han] {r['title']} (con {r['days_remaining']} ngay)"
        body = f"Giang vien: {r['lecturer_name']}\nNhiem vu: {r['title']} ({r['category']})\nHan chot: {r['deadline']} (con {r['days_remaining']} ngay)"
        res = {"task_id": r["task_id"]}
        if "email" in channels:
            res["email"] = send_email_message(r.get("email") or "", subject, body)
        if "telegram" in channels:
            res["telegram"] = send_telegram_message(body, r.get("telegram_chat_id"))
        if "zalo" in channels:
            res["zalo"] = send_zalo_message(body)
        sent_results.append(res)
    return {"count": len(reminders), "reminders": reminders, "results": sent_results}
