from datetime import datetime, date, time, timedelta
from sqlalchemy.orm import Session
from app.models.entities import TeachingAssignment, OtherTask, User

PERIOD_START_MAP = {
    1: time(7, 30), 2: time(8, 20), 3: time(9, 10), 4: time(10, 0), 5: time(10, 50),
    6: time(13, 30), 7: time(14, 20), 8: time(15, 10), 9: time(16, 0), 10: time(16, 50),
}


def _escape_ics(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _next_weekday(ref: date, vn_day_of_week: int) -> date:
    target_py = (vn_day_of_week - 2) % 7
    diff = (target_py - ref.weekday()) % 7
    return ref + timedelta(days=diff)


def build_ics_for_user(db: Session, user: User) -> str:
    now_stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Nhom1//Lecturer Workload System//VI",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape_ics('Lich giang day - ' + user.full_name)}",
        "X-WR-TIMEZONE:Asia/Ho_Chi_Minh",
    ]
    if user.role == "GIANG_VIEN" and user.lecturer:
        assignments = db.query(TeachingAssignment).filter(
            TeachingAssignment.lecturer_id == user.lecturer.id,
            TeachingAssignment.status != "CANCELLED",
        ).all()
        tasks = db.query(OtherTask).filter(
            OtherTask.lecturer_id == user.lecturer.id,
            OtherTask.status != "APPROVED",
        ).all()
    else:
        assignments = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED").all()
        tasks = db.query(OtherTask).filter(OtherTask.status != "APPROVED").all()

    base_today = date.today()
    for a in assignments:
        event_date = a.start_date or _next_weekday(base_today, a.day_of_week)
        dt_start = datetime.combine(event_date, PERIOD_START_MAP.get(a.start_period, time(7, 30)))
        dt_end = datetime.combine(event_date, PERIOD_START_MAP.get(a.end_period, time(10, 50))) + timedelta(minutes=45)
        summary = f"Giang day: {a.course.name} ({a.class_code})"
        desc = f"Giang vien: {a.lecturer.user.full_name}\nHoc ky: {a.semester}\nSo gio: {a.hours}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:assign-{a.id}@nhom1-workload",
            f"DTSTAMP:{now_stamp}",
            f"DTSTART:{dt_start.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{dt_end.strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:{_escape_ics(summary)}",
            f"LOCATION:{_escape_ics(a.room)}",
            f"DESCRIPTION:{_escape_ics(desc)}",
            "STATUS:CONFIRMED",
            "END:VEVENT",
        ]
    for t in tasks:
        if not t.deadline:
            continue
        d_str = t.deadline.strftime("%Y%m%d")
        d_next = (t.deadline + timedelta(days=1)).strftime("%Y%m%d")
        task_desc = f"Loai: {t.category}\nTrang thai: {t.status}\nGio quy doi: {t.converted_hours}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:task-{t.id}@nhom1-workload",
            f"DTSTAMP:{now_stamp}",
            f"DTSTART;VALUE=DATE:{d_str}",
            f"DTEND;VALUE=DATE:{d_next}",
            f"SUMMARY:{_escape_ics('[Han nhiem vu] ' + t.title)}",
            f"DESCRIPTION:{_escape_ics(task_desc)}",
            "STATUS:CONFIRMED",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"