import json
from datetime import datetime
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.config import BACKUPS_DIR, BASE_PUBLIC_URL, UPLOADS_DIR
from app.core.security import create_access_token, generate_calendar_token, hash_password, verify_password
from app.db.session import get_db
from app.models.entities import (
    AuditLog, Course, CourseProposal, Faculty, Lecturer, OtherTask,
    ConversionFormula, EvidenceRecord, LecturerCompetency, NormRule, Room, ScheduleChangeRequest, TeachingAssignment, TeachingSplit, User, WorkloadConfig
)
from app.schemas.dto import (
    AssignmentCreate, AssignmentUpdate, ChangePasswordRequest, ChangeRequestCreate, CompetencyCreate, CourseUpdate, FormulaCreate, FormulaEvalRequest, RoomCreate, RoomUpdate, UserUpdateByPDT,
    ChangeRequestReview, ConfigUpdate, CourseCreate, LecturerContractUpdate,
    LecturerProfileUpdate, LoginRequest, NormRuleUpdate, ProposalAllocate, ProposalCreate, ProposalReview, SettlementUpdate, SuggestScheduleRequest,
    SplitCreate, TaskCreate, TaskReview, TaskSubmit, UserCreateByPDT
)
from app.services.calendar_sync import build_ics_for_user
from app.services.notifier import notify_assignment_change, notify_task_assigned, run_deadline_reminders
from app.services.report_exporter import export_workload_excel

router = APIRouter(prefix="/api/v1")

WORKFLOW_ORDER = ["OPENED", "DRAFT", "TK_APPROVED", "LOCKED", "TEACHING", "SETTLED"]
ALL_ROOMS = ["A1-201", "A1-202", "A1-205", "B2-304", "C1-102", "LAB-01", "LAB-02"]


def _get_room_codes(db: Session) -> list[str]:
    rows = db.query(Room).filter(Room.is_active == True).order_by(Room.code).all()
    return [r.code for r in rows] if rows else ALL_ROOMS


def log_action(db: Session, user_id: Optional[int], action: str, entity_type: str, entity_id: int, detail: dict):
    db.add(AuditLog(user_id=user_id, action=action, entity_type=entity_type, entity_id=entity_id, detail=json.dumps(detail, ensure_ascii=False)))
    db.commit()


def _effective_lecturer_hours(db: Session, lec: Lecturer) -> dict:
    assigns = db.query(TeachingAssignment).filter(
        TeachingAssignment.lecturer_id == lec.id, TeachingAssignment.status != "CANCELLED"
    ).all()
    splits = db.query(TeachingSplit).filter(TeachingSplit.lecturer_id == lec.id).all()
    split_assign_ids = {s.assignment_id for s in splits}
    direct_hours = sum(a.hours for a in assigns if a.id not in split_assign_ids)
    split_hours = sum(s.hours for s in splits)
    task_hours = sum(t.converted_hours for t in db.query(OtherTask).filter(OtherTask.lecturer_id == lec.id, OtherTask.status == "APPROVED").all())
    total = direct_hours + split_hours + task_hours
    ratio = (total / lec.max_hours) if lec.max_hours else 0
    band = "GREEN" if ratio < 0.85 else ("YELLOW" if ratio <= 1.0 else "RED")
    eff_quota = round((lec.teaching_quota_hours or lec.max_hours or 270.0) * (1.0 - (lec.reduction_ratio or 0.0)), 1)
    quota_remaining = round(eff_quota - total, 1)
    return {
        "assigned_hours": direct_hours + split_hours,
        "task_hours": task_hours,
        "total_hours": total,
        "effective_quota": eff_quota,
        "quota_remaining": quota_remaining,
        "max_hours": lec.max_hours,
        "ratio": round(ratio * 100, 1),
        "band": band,
    }


@router.get("/health")
def health():
    return {"status": "ok", "version": "5.6"}


@router.post("/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Sai tai khoan hoac mat khau")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Tai khoan da bi khoa")
    if not user.calendar_token:
        user.calendar_token = generate_calendar_token()
        db.commit()
    token = create_access_token(user.id, user.role)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id, "username": user.username, "full_name": user.full_name,
            "role": user.role, "email": user.email, "telegram_chat_id": user.telegram_chat_id,
            "must_change_password": bool(user.must_change_password),
            "calendar_subscribe_url": f"{BASE_PUBLIC_URL}/api/v1/calendar/ics/{user.calendar_token}",
        },
    }


@router.post("/auth/change-password")
def change_password(payload: ChangePasswordRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Mat khau cu khong dung")
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="Mat khau moi toi thieu 6 ky tu")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    db.commit()
    log_action(db, user.id, "CHANGE_PASSWORD", "users", user.id, {})
    return {"status": "ok", "message": "Doi mat khau thanh cong"}


@router.get("/users")
def list_users(db: Session = Depends(get_db), admin: User = Depends(require_roles("PHONG_DAO_TAO"))):
    return [
        {
            "id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role,
            "email": u.email, "telegram_chat_id": u.telegram_chat_id,
            "is_active": u.is_active, "must_change_password": bool(u.must_change_password),
        }
        for u in db.query(User).all()
    ]


@router.post("/users")
def create_user_by_pdt(payload: UserCreateByPDT, db: Session = Depends(get_db), admin: User = Depends(require_roles("PHONG_DAO_TAO"))):
    username = payload.username.strip()
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=409, detail="Username da ton tai")
    if payload.role not in ("PHONG_DAO_TAO", "TRUONG_KHOA", "GIANG_VIEN"):
        raise HTTPException(status_code=400, detail="Vai tro khong hop le")
    is_tg = payload.lecturer_type == "THINH_GIANG"
    new_user = User(
        username=username, full_name=payload.full_name.strip(),
        email=payload.email, telegram_chat_id=payload.telegram_chat_id, zalo_chat_id=payload.zalo_chat_id,
        role=payload.role, password_hash=hash_password(payload.default_password),
        calendar_token=generate_calendar_token(), is_active=True, must_change_password=True,
    )
    db.add(new_user)
    db.flush()
    if payload.role == "GIANG_VIEN":
        db.add(Lecturer(
            user_id=new_user.id, faculty_id=payload.faculty_id or 1,
            lecturer_code=payload.lecturer_code or f"GV{new_user.id:03d}",
            specialty=payload.specialty,
            lecturer_type=payload.lecturer_type,
            contract_approved=False if is_tg and payload.contract_approved is False else payload.contract_approved,
            max_hours=payload.max_hours,
        ))
    db.commit()
    db.refresh(new_user)
    log_action(db, admin.id, "CREATE_USER", "users", new_user.id, {"role": new_user.role})
    return {"id": new_user.id, "username": new_user.username, "role": new_user.role, "default_password": payload.default_password}


@router.get("/dashboard/summary")
def dashboard_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assigns = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED").all()
    total_count = len(assigns)
    ready_count = sum(1 for a in assigns if a.workflow_state in ("TK_APPROVED", "LOCKED", "TEACHING", "SETTLED"))
    pct = round(ready_count * 100 / total_count, 1) if total_count else 100.0
    unapproved_tg = sum(1 for a in assigns if a.lecturer.lecturer_type == "THINH_GIANG" and not a.lecturer.contract_approved)
    return {
        "lecturers": db.query(Lecturer).count(),
        "courses": db.query(Course).count(),
        "assignments": total_count,
        "completion_percent": pct,
        "proposals_pending": db.query(CourseProposal).filter(CourseProposal.status == "SUBMITTED").count(),
        "tasks_pending": db.query(OtherTask).filter(OtherTask.status != "APPROVED").count(),
        "change_requests_pending": db.query(ScheduleChangeRequest).filter(ScheduleChangeRequest.status.in_(["PENDING_TK", "PENDING_PDT"])).count(),
        "unapproved_visiting_contracts": unapproved_tg,
        "current_user": user.full_name,
        "role": user.role,
    }


@router.get("/courses")
def list_courses(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [{"id": c.id, "code": c.code, "name": c.name, "credits": c.credits, "standard_hours": c.standard_hours} for c in db.query(Course).all()]


@router.post("/courses")
def create_course(payload: CourseCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    code = payload.code.strip().upper()
    if db.query(Course).filter(Course.code == code).first():
        raise HTTPException(status_code=409, detail="Ma hoc phan da ton tai")
    course = Course(code=code, name=payload.name.strip(), credits=payload.credits, standard_hours=payload.standard_hours, faculty_id=payload.faculty_id or 1)
    db.add(course)
    db.commit()
    db.refresh(course)
    log_action(db, user.id, "CREATE_COURSE", "courses", course.id, {"code": course.code, "name": course.name})
    return {"id": course.id, "code": course.code, "name": course.name, "credits": course.credits, "standard_hours": course.standard_hours}


@router.get("/lecturers")
def list_lecturers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    out = []
    for l in db.query(Lecturer).all():
        stats = _effective_lecturer_hours(db, l)
        out.append({
            "id": l.id, "lecturer_code": l.lecturer_code, "full_name": l.user.full_name,
            "email": l.user.email, "telegram_chat_id": l.user.telegram_chat_id,
            "faculty": l.faculty.name, "specialty": l.specialty,
            "lecturer_type": l.lecturer_type, "contract_approved": bool(l.contract_approved),
            "academic_rank": l.academic_rank, "position_role": l.position_role,
            "reduction_ratio": l.reduction_ratio, "teaching_quota_hours": l.teaching_quota_hours,
            "preferred_days": l.preferred_days, "busy_slots": l.busy_slots,
            **stats,
        })
    return out


@router.put("/lecturers/{lecturer_id}/contract")
def update_lecturer_contract(lecturer_id: int, payload: LecturerContractUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO"))):
    lec = db.query(Lecturer).filter(Lecturer.id == lecturer_id).first()
    if not lec:
        raise HTTPException(status_code=404, detail="Khong tim thay giang vien")
    lec.lecturer_type = payload.lecturer_type
    lec.contract_approved = payload.contract_approved
    if payload.max_hours is not None:
        lec.max_hours = payload.max_hours
    db.commit()
    log_action(db, user.id, "UPDATE_CONTRACT", "lecturers", lec.id, {"type": lec.lecturer_type, "approved": lec.contract_approved})
    return {"id": lec.id, "lecturer_type": lec.lecturer_type, "contract_approved": lec.contract_approved}


# --- Proposals (Khoa de xuat -> PDT duyet -> Phan bo) ---
@router.get("/proposals")
def list_proposals(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(CourseProposal).order_by(CourseProposal.id.desc()).all()
    return [
        {
            "id": p.id, "academic_year": p.academic_year, "semester": p.semester,
            "class_code": p.class_code, "enrolled_students": p.enrolled_students,
            "course_id": p.course_id, "course_name": p.course.name, "standard_hours": p.course.standard_hours,
            "proposed_lecturer_id": p.proposed_lecturer_id,
            "proposed_lecturer_name": p.proposed_lecturer.user.full_name if p.proposed_lecturer else "Chua chon",
            "status": p.status, "review_note": p.review_note or "",
        }
        for p in rows
    ]


@router.post("/proposals")
def create_proposal(payload: ProposalCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("TRUONG_KHOA", "PHONG_DAO_TAO"))):
    p = CourseProposal(
        academic_year=payload.academic_year, semester=payload.semester,
        class_code=payload.class_code.strip(), enrolled_students=payload.enrolled_students,
        course_id=payload.course_id, proposed_lecturer_id=payload.proposed_lecturer_id,
        status="SUBMITTED",
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    log_action(db, user.id, "SUBMIT_PROPOSAL", "course_proposals", p.id, {"class_code": p.class_code})
    return {"id": p.id, "status": p.status}


@router.post("/proposals/{proposal_id}/review")
def review_proposal(proposal_id: int, payload: ProposalReview, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO"))):
    p = db.query(CourseProposal).filter(CourseProposal.id == proposal_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Khong tim thay de xuat")
    if payload.status not in ("APPROVED", "REVISION_REQUESTED", "REJECTED"):
        raise HTTPException(status_code=400, detail="Trang thai duyet khong hop le")
    p.status = payload.status
    p.review_note = payload.review_note
    db.commit()
    log_action(db, user.id, "REVIEW_PROPOSAL", "course_proposals", p.id, {"status": p.status, "note": p.review_note})
    return {"id": p.id, "status": p.status}


@router.post("/proposals/{proposal_id}/allocate")
def allocate_proposal(proposal_id: int, payload: ProposalAllocate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    p = db.query(CourseProposal).filter(CourseProposal.id == proposal_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Khong tim thay de xuat")
    if p.status != "APPROVED":
        raise HTTPException(status_code=400, detail="Chi phan bo de xuat da duoc Phong Dao tao duyet")
    lec_id = payload.lecturer_id or p.proposed_lecturer_id
    if not lec_id:
        raise HTTPException(status_code=400, detail="Chua chon giang vien phan bo")
    if _has_schedule_conflict(db, lec_id, p.semester, payload.day_of_week, payload.start_period, payload.end_period, room=payload.room, class_code=p.class_code):
        raise HTTPException(status_code=409, detail="Trung lich giang vien / phong hoc / lop sinh vien")
    assign = TeachingAssignment(
        course_id=p.course_id, lecturer_id=lec_id, class_code=p.class_code,
        semester=p.semester, room=payload.room, day_of_week=payload.day_of_week,
        start_period=payload.start_period, end_period=payload.end_period,
        hours=payload.hours or p.course.standard_hours,
        enrolled_students=p.enrolled_students, final_students=p.enrolled_students,
        workflow_state="OPENED", status="ASSIGNED",
    )
    db.add(assign)
    p.status = "ALLOCATED"
    db.commit()
    db.refresh(assign)
    log_action(db, user.id, "ALLOCATE_PROPOSAL", "teaching_assignments", assign.id, {"proposal_id": p.id})
    return {"assignment_id": assign.id, "proposal_status": p.status}


# --- Conflict Check (Lecturer + Room + Class) ---
def _has_schedule_conflict(
    db: Session, lecturer_id: int, semester: str, day_of_week: int,
    start_p: int, end_p: int, room: Optional[str] = None, class_code: Optional[str] = None,
    exclude_id: Optional[int] = None
) -> Optional[str]:
    q = db.query(TeachingAssignment).filter(
        TeachingAssignment.semester == semester,
        TeachingAssignment.day_of_week == day_of_week,
        TeachingAssignment.status != "CANCELLED",
    )
    if exclude_id:
        q = q.filter(TeachingAssignment.id != exclude_id)
    for row in q.all():
        overlap = not (end_p < row.start_period or start_p > row.end_period)
        if not overlap:
            continue
        if row.lecturer_id == lecturer_id:
            return f"Trung lich giang vien ({row.class_code}, tiet {row.start_period}-{row.end_period})"
        if room and row.room.strip().upper() == room.strip().upper():
            return f"Trung phong {room} ({row.class_code}, tiet {row.start_period}-{row.end_period})"
        if class_code and row.class_code.strip().upper() == class_code.strip().upper():
            return f"Trung lop {class_code} (tiet {row.start_period}-{row.end_period})"
    return None


@router.get("/conflicts/check")
def check_all_conflicts(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    rows = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED").all()
    conflicts = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            if a.semester != b.semester or a.day_of_week != b.day_of_week:
                continue
            if b.end_period < a.start_period or b.start_period > a.end_period:
                continue
            reasons = []
            if a.lecturer_id == b.lecturer_id:
                reasons.append("Trung GV")
            if a.room.upper() == b.room.upper():
                reasons.append(f"Trung phong {a.room}")
            if a.class_code.upper() == b.class_code.upper():
                reasons.append(f"Trung lop {a.class_code}")
            if reasons:
                conflicts.append({"a_id": a.id, "b_id": b.id, "reasons": reasons, "classes": f"{a.class_code} vs {b.class_code}"})
    return {"count": len(conflicts), "conflicts": conflicts}


@router.get("/assignments")
def list_assignments(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED")
    if user.role == "GIANG_VIEN" and user.lecturer:
        q = q.filter(TeachingAssignment.lecturer_id == user.lecturer.id)
    out = []
    for a in q.all():
        lec = a.lecturer
        contract_ok = not (lec.lecturer_type == "THINH_GIANG" and not lec.contract_approved)
        out.append({
            "id": a.id, "course_id": a.course_id, "course_name": a.course.name,
            "class_code": a.class_code, "semester": a.semester,
            "lecturer_id": lec.id, "lecturer_name": lec.user.full_name,
            "lecturer_type": lec.lecturer_type, "contract_approved": bool(lec.contract_approved),
            "room": a.room, "day_of_week": a.day_of_week,
            "start_period": a.start_period, "end_period": a.end_period,
            "hours": a.hours, "enrolled_students": a.enrolled_students,
            "final_students": a.final_students, "missed_sessions": a.missed_sessions,
            "compensated_sessions": a.compensated_sessions,
            "workflow_state": a.workflow_state, "is_locked": bool(a.is_locked),
            "can_export_official": contract_ok,
            "status": a.status,
            "splits": [{"id": s.id, "lecturer_id": s.lecturer_id, "lecturer_name": s.lecturer.user.full_name, "share_type": s.share_type, "hours": s.hours} for s in a.splits],
        })
    return out


@router.post("/assignments")
def create_assignment(payload: AssignmentCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    err = _has_schedule_conflict(db, payload.lecturer_id, payload.semester, payload.day_of_week, payload.start_period, payload.end_period, room=payload.room, class_code=payload.class_code)
    if err:
        raise HTTPException(status_code=409, detail=err)
    assign = TeachingAssignment(
        course_id=payload.course_id, lecturer_id=payload.lecturer_id, class_code=payload.class_code,
        semester=payload.semester, room=payload.room, day_of_week=payload.day_of_week,
        start_period=payload.start_period, end_period=payload.end_period,
        start_date=payload.start_date, hours=payload.hours,
        enrolled_students=payload.enrolled_students, final_students=payload.enrolled_students,
        workflow_state=payload.workflow_state, status="ASSIGNED",
    )
    db.add(assign)
    db.commit()
    db.refresh(assign)
    notify_res = notify_assignment_change(assign.lecturer.user, assign, "PHAN CONG MOI", payload.notify_channels)
    log_action(db, user.id, "CREATE_ASSIGNMENT", "teaching_assignments", assign.id, {"notify": notify_res})
    return {"id": assign.id, "status": assign.status, "notifications": notify_res}


@router.put("/assignments/{assignment_id}")
def update_assignment(assignment_id: int, payload: AssignmentUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    assign = db.query(TeachingAssignment).filter(TeachingAssignment.id == assignment_id).first()
    if not assign:
        raise HTTPException(status_code=404, detail="Khong tim thay phan cong")
    if assign.is_locked and user.role != "PHONG_DAO_TAO":
        raise HTTPException(status_code=423, detail="Lich da khoa, chi Phong Dao tao moi duoc mo khoa")
    target_lec = payload.lecturer_id or assign.lecturer_id
    target_room = payload.room or assign.room
    target_day = payload.day_of_week or assign.day_of_week
    target_start = payload.start_period or assign.start_period
    target_end = payload.end_period or assign.end_period
    err = _has_schedule_conflict(db, target_lec, assign.semester, target_day, target_start, target_end, room=target_room, class_code=assign.class_code, exclude_id=assign.id)
    if err:
        raise HTTPException(status_code=409, detail=err)

    target_state = payload.workflow_state or assign.workflow_state
    if target_state in ("LOCKED", "TEACHING", "SETTLED"):
        lec = db.query(Lecturer).filter(Lecturer.id == target_lec).first()
        if lec and lec.lecturer_type == "THINH_GIANG" and not lec.contract_approved:
            raise HTTPException(status_code=409, detail="Chan xuat/khoa TKB: Giang vien thinh giang chua duoc duyet hop dong")

    for field in ("lecturer_id", "room", "day_of_week", "start_period", "end_period", "hours", "workflow_state", "is_locked", "status"):
        val = getattr(payload, field)
        if val is not None:
            setattr(assign, field, val)
    if assign.workflow_state == "LOCKED":
        assign.is_locked = True
    assign.status = payload.status or "UPDATED"
    db.commit()
    db.refresh(assign)
    notify_res = notify_assignment_change(assign.lecturer.user, assign, "CAP NHAT", payload.notify_channels)
    log_action(db, user.id, "UPDATE_ASSIGNMENT", "teaching_assignments", assign.id, {"state": assign.workflow_state})
    return {"id": assign.id, "workflow_state": assign.workflow_state, "notifications": notify_res}


@router.post("/assignments/{assignment_id}/splits")
def add_assignment_split(assignment_id: int, payload: SplitCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    assign = db.query(TeachingAssignment).filter(TeachingAssignment.id == assignment_id).first()
    if not assign:
        raise HTTPException(status_code=404, detail="Khong tim thay phan cong")
    split = TeachingSplit(assignment_id=assign.id, lecturer_id=payload.lecturer_id, share_type=payload.share_type, hours=payload.hours)
    db.add(split)
    db.commit()
    log_action(db, user.id, "SPLIT_ASSIGNMENT", "teaching_assignments", assign.id, {"lecturer_id": payload.lecturer_id, "hours": payload.hours})
    return {"id": split.id, "status": "ok"}


@router.post("/assignments/{assignment_id}/settlement")
def update_settlement(assignment_id: int, payload: SettlementUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    assign = db.query(TeachingAssignment).filter(TeachingAssignment.id == assignment_id).first()
    if not assign:
        raise HTTPException(status_code=404, detail="Khong tim thay phan cong")
    assign.final_students = payload.final_students
    assign.missed_sessions = payload.missed_sessions
    assign.compensated_sessions = payload.compensated_sessions
    if payload.settle_now:
        assign.workflow_state = "SETTLED"
    db.commit()
    log_action(db, user.id, "SETTLE_ASSIGNMENT", "teaching_assignments", assign.id, {"final_students": payload.final_students, "missed": payload.missed_sessions, "comp": payload.compensated_sessions})
    return {"id": assign.id, "workflow_state": assign.workflow_state}


# --- Change / Makeup / Substitute Requests ---
@router.get("/change-requests/rooms-available")
def available_rooms(semester: str = "2026-1", day_of_week: int = 2, start_period: int = 1, end_period: int = 4, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    busy = set()
    for r in db.query(TeachingAssignment).filter(TeachingAssignment.semester == semester, TeachingAssignment.day_of_week == day_of_week, TeachingAssignment.status != "CANCELLED").all():
        if not (end_period < r.start_period or start_period > r.end_period):
            busy.add(r.room.strip().upper())
    free = [rm for rm in _get_room_codes(db) if rm.upper() not in busy]
    return {"available_rooms": free, "busy_rooms": sorted(busy)}


@router.get("/change-requests")
def list_change_requests(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(ScheduleChangeRequest).order_by(ScheduleChangeRequest.id.desc())
    if user.role == "GIANG_VIEN" and user.lecturer:
        q = q.filter(ScheduleChangeRequest.requester_lecturer_id == user.lecturer.id)
    return [
        {
            "id": c.id, "assignment_id": c.assignment_id,
            "class_code": c.assignment.class_code, "course_name": c.assignment.course.name,
            "requester_name": c.requester.user.full_name,
            "replacement_name": c.replacement.user.full_name if c.replacement else "—",
            "request_type": c.request_type,
            "new_day_of_week": c.new_day_of_week,
            "new_start_period": c.new_start_period, "new_end_period": c.new_end_period,
            "new_room": c.new_room, "reason": c.reason, "status": c.status,
        }
        for c in q.all()
    ]


@router.post("/change-requests")
def create_change_request(payload: ChangeRequestCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assign = db.query(TeachingAssignment).filter(TeachingAssignment.id == payload.assignment_id).first()
    if not assign:
        raise HTTPException(status_code=404, detail="Khong tim thay phan cong")
    req_lec_id = user.lecturer.id if (user.role == "GIANG_VIEN" and user.lecturer) else assign.lecturer_id
    target_lec = payload.replacement_lecturer_id or req_lec_id
    err = _has_schedule_conflict(db, target_lec, assign.semester, payload.new_day_of_week, payload.new_start_period, payload.new_end_period, room=payload.new_room)
    if err:
        raise HTTPException(status_code=409, detail=f"Khung gio de nghi bi trung: {err}")
    req = ScheduleChangeRequest(
        assignment_id=assign.id, requester_lecturer_id=req_lec_id,
        replacement_lecturer_id=payload.replacement_lecturer_id,
        request_type=payload.request_type, new_day_of_week=payload.new_day_of_week,
        new_start_period=payload.new_start_period, new_end_period=payload.new_end_period,
        new_room=payload.new_room, reason=payload.reason, status="PENDING_TK",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    log_action(db, user.id, "CREATE_CHANGE_REQUEST", "schedule_change_requests", req.id, {"type": req.request_type})
    return {"id": req.id, "status": req.status}


@router.post("/change-requests/{req_id}/review")
def review_change_request(req_id: int, payload: ChangeRequestReview, db: Session = Depends(get_db), user: User = Depends(require_roles("TRUONG_KHOA", "PHONG_DAO_TAO"))):
    req = db.query(ScheduleChangeRequest).filter(ScheduleChangeRequest.id == req_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Khong tim thay phieu")
    if payload.status == "REJECTED":
        req.status = "REJECTED"
        db.commit()
        return {"id": req.id, "status": req.status}
    if user.role == "TRUONG_KHOA" and req.status == "PENDING_TK":
        req.status = "PENDING_PDT"
        db.commit()
        return {"id": req.id, "status": req.status}
    req.status = "APPROVED"
    assign = req.assignment
    if req.request_type == "RESCHEDULE":
        assign.day_of_week = req.new_day_of_week
        assign.start_period = req.new_start_period
        assign.end_period = req.new_end_period
        assign.room = req.new_room
    elif req.request_type == "SUBSTITUTE_ONLINE" and req.replacement_lecturer_id:
        assign.lecturer_id = req.replacement_lecturer_id
    elif req.request_type == "MAKEUP":
        assign.compensated_sessions = (assign.compensated_sessions or 0) + 1
    db.commit()
    log_action(db, user.id, "APPROVE_CHANGE_REQUEST", "schedule_change_requests", req.id, {"type": req.request_type})
    return {"id": req.id, "status": req.status}


# --- Tasks + File Upload Evidence ---
@router.get("/tasks")
def list_tasks(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(OtherTask)
    if user.role == "GIANG_VIEN" and user.lecturer:
        q = q.filter(OtherTask.lecturer_id == user.lecturer.id)
    return [
        {
            "id": t.id, "lecturer_name": t.lecturer.user.full_name, "title": t.title,
            "category": t.category, "converted_hours": t.converted_hours,
            "deadline": t.deadline.isoformat() if t.deadline else None,
            "status": t.status, "evidence_note": t.evidence_note or "",
            "evidence_file": t.evidence_file or "",
        }
        for t in q.all()
    ]


@router.post("/tasks")
def create_task(payload: TaskCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    task = OtherTask(lecturer_id=payload.lecturer_id, title=payload.title, category=payload.category, converted_hours=payload.converted_hours, deadline=payload.deadline)
    db.add(task)
    db.commit()
    db.refresh(task)
    notify_res = notify_task_assigned(task.lecturer.user, task, payload.notify_channels)
    log_action(db, user.id, "CREATE_TASK", "other_tasks", task.id, {"notify": notify_res})
    return {"id": task.id, "status": task.status, "notifications": notify_res}


@router.post("/tasks/{task_id}/submit")
def submit_task_evidence(task_id: int, payload: TaskSubmit, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = db.query(OtherTask).filter(OtherTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Khong tim thay nhiem vu")
    task.evidence_note = payload.evidence_note
    task.status = "SUBMITTED"
    db.commit()
    log_action(db, user.id, "SUBMIT_EVIDENCE", "other_tasks", task.id, {"note": payload.evidence_note})
    return {"id": task.id, "status": task.status}


@router.post("/tasks/{task_id}/upload-evidence")
async def upload_task_evidence(task_id: int, file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = db.query(OtherTask).filter(OtherTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Khong tim thay nhiem vu")
    safe_name = f"task_{task_id}_{Path(file.filename).name}"
    dest = UPLOADS_DIR / safe_name
    content = await file.read()
    dest.write_bytes(content)
    task.evidence_file = safe_name
    task.status = "SUBMITTED"
    db.commit()
    log_action(db, user.id, "UPLOAD_EVIDENCE", "other_tasks", task.id, {"file": safe_name})
    return {"id": task.id, "evidence_file": safe_name, "status": task.status}


@router.post("/tasks/{task_id}/review")
def review_task(task_id: int, payload: TaskReview, db: Session = Depends(get_db), user: User = Depends(require_roles("TRUONG_KHOA", "PHONG_DAO_TAO"))):
    task = db.query(OtherTask).filter(OtherTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Khong tim thay nhiem vu")
    task.status = payload.status
    if payload.note:
        task.evidence_note = payload.note
    db.commit()
    log_action(db, user.id, "REVIEW_TASK", "other_tasks", task.id, {"status": payload.status})
    return {"id": task.id, "status": task.status}


# --- Calendar, Reports, Configs, Backup, Updates ---
@router.get("/calendar/ics")
def download_ics(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    assigns = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED").all()
    if user.role == "GIANG_VIEN" and user.lecturer:
        assigns = [a for a in assigns if a.lecturer_id == user.lecturer.id]
    blocked = [a.class_code for a in assigns if a.lecturer.lecturer_type == "THINH_GIANG" and not a.lecturer.contract_approved]
    if blocked:
        raise HTTPException(status_code=409, detail=f"Chan xuat TKB chinh thuc: GV thinh giang chua duyet hop dong ({', '.join(blocked)})")
    content = build_ics_for_user(db, user)
    return Response(content=content, media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="lich_giang_day_nhom1.ics"'})


@router.get("/calendar/ics/{token}")
def subscribe_ics_by_token(token: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.calendar_token == token).first()
    if not user:
        raise HTTPException(status_code=404, detail="Token lich khong hop le")
    content = build_ics_for_user(db, user)
    return Response(content=content, media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": f'inline; filename="lich_{user.username}.ics"'})


@router.post("/notifications/reminders/run")
def run_reminders(days_window: int = 3, send_email: bool = True, send_telegram: bool = True, send_zalo: bool = False, db: Session = Depends(get_db), user: User = Depends(require_roles("TRUONG_KHOA", "PHONG_DAO_TAO"))):
    channels = [c for c, flag in (("email", send_email), ("telegram", send_telegram), ("zalo", send_zalo)) if flag]
    res = run_deadline_reminders(db, days_window=days_window, channels=channels)
    log_action(db, user.id, "RUN_REMINDERS", "other_tasks", 0, {"count": res["count"]})
    return res


@router.get("/reports/excel")
def download_excel(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    path = export_workload_excel(db)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/settlement/report")
def settlement_report(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    rows = db.query(TeachingAssignment).filter(TeachingAssignment.status != "CANCELLED").all()
    items = []
    for a in rows:
        net_factor = 1.0
        if a.enrolled_students and a.final_students:
            net_factor = round(a.final_students / a.enrolled_students, 3)
        uncomp_penalty = max(0, (a.missed_sessions or 0) - (a.compensated_sessions or 0)) * 4
        settled_hours = max(0.0, round(a.hours * net_factor - uncomp_penalty, 2))
        overtime_hours = max(0.0, round(settled_hours - a.hours, 2))
        items.append({
            "id": a.id, "class_code": a.class_code, "course_name": a.course.name,
            "lecturer_name": a.lecturer.user.full_name,
            "enrolled_students": a.enrolled_students, "final_students": a.final_students,
            "missed_sessions": a.missed_sessions, "compensated_sessions": a.compensated_sessions,
            "base_hours": a.hours, "settled_hours": settled_hours, "overtime_hours": overtime_hours,
            "workflow_state": a.workflow_state,
        })
    return {"items": items}


@router.get("/configs")
def list_configs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [{"id": c.id, "key": c.key, "value": c.value, "description": c.description} for c in db.query(WorkloadConfig).all()]


@router.put("/configs/{config_id}")
def update_config(config_id: int, payload: ConfigUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO"))):
    cfg = db.query(WorkloadConfig).filter(WorkloadConfig.id == config_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Khong tim thay cau hinh")
    cfg.value = payload.value
    db.commit()
    log_action(db, user.id, "UPDATE_CONFIG", "workload_configs", cfg.id, {"value": payload.value})
    return {"id": cfg.id, "key": cfg.key, "value": cfg.value}


@router.get("/audit-logs")
def list_audit_logs(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(80).all()
    return [{"id": r.id, "user_id": r.user_id, "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id, "detail": r.detail, "created_at": r.created_at.isoformat()} for r in rows]


@router.post("/system/backup")
def backup_db(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    out = BACKUPS_DIR / f"backup_{ts}.json"
    data = {
        "exported_at": ts,
        "users": [{"id": u.id, "username": u.username, "role": u.role, "email": u.email} for u in db.query(User).all()],
        "proposals": db.query(CourseProposal).count(),
        "assignments": db.query(TeachingAssignment).count(),
        "tasks": db.query(OtherTask).count(),
    }
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"backup_file": str(out.name)}


@router.get("/updates/feed")
def updates_feed(limit: int = 80, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    users_map = {u.id: u.full_name for u in db.query(User).all()}
    return {
        "feed": [
            {"id": r.id, "actor": users_map.get(r.user_id, f"User#{r.user_id or 0}"), "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id, "detail": r.detail, "created_at": r.created_at.isoformat()}
            for r in logs
        ],
        "recent_assignments": [
            {"id": a.id, "course_name": a.course.name, "class_code": a.class_code, "lecturer_name": a.lecturer.user.full_name, "day_of_week": a.day_of_week, "start_period": a.start_period, "end_period": a.end_period, "room": a.room, "hours": a.hours, "workflow_state": a.workflow_state, "status": a.status}
            for a in db.query(TeachingAssignment).order_by(TeachingAssignment.id.desc()).limit(20).all()
        ],
        "recent_tasks": [
            {"id": t.id, "title": t.title, "category": t.category, "lecturer_name": t.lecturer.user.full_name, "deadline": t.deadline.isoformat() if t.deadline else "", "status": t.status, "evidence_note": t.evidence_note or "", "evidence_file": t.evidence_file or ""}
            for t in db.query(OtherTask).order_by(OtherTask.id.desc()).limit(20).all()
        ],
    }


# --- v5.4: Quy chuan dinh muc (Bo GD&DT / Quy che truong) ---
@router.get("/norm-rules")
def list_norm_rules(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(NormRule).order_by(NormRule.category, NormRule.id).all()
    return [{"id": r.id, "category": r.category, "code": r.code, "name": r.name, "value": r.value, "unit": r.unit, "note": r.note} for r in rows]


@router.put("/norm-rules/{rule_id}")
def update_norm_rule(rule_id: int, payload: NormRuleUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO"))):
    r = db.query(NormRule).filter(NormRule.id == rule_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Khong tim thay quy dinh dinh muc")
    r.value = payload.value
    if payload.note is not None:
        r.note = payload.note
    db.commit()
    log_action(db, user.id, "UPDATE_NORM_RULE", "norm_rules", r.id, {"code": r.code, "value": r.value})
    return {"id": r.id, "code": r.code, "value": r.value}


@router.put("/lecturers/{lecturer_id}/profile")
def update_lecturer_profile(lecturer_id: int, payload: LecturerProfileUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    lec = db.query(Lecturer).filter(Lecturer.id == lecturer_id).first()
    if not lec:
        raise HTTPException(status_code=404, detail="Khong tim thay giang vien")
    for field in ("academic_rank", "position_role", "reduction_ratio", "teaching_quota_hours", "preferred_days", "busy_slots", "specialty", "max_hours"):
        val = getattr(payload, field)
        if val is not None:
            setattr(lec, field, val)
    db.commit()
    log_action(db, user.id, "UPDATE_LECTURER_PROFILE", "lecturers", lec.id, {"rank": lec.academic_rank, "role": lec.position_role})
    return {"id": lec.id, "academic_rank": lec.academic_rank, "position_role": lec.position_role, "preferred_days": lec.preferred_days, "busy_slots": lec.busy_slots}


def _is_busy_slot(busy_slots: str, day_of_week: int, start_p: int, end_p: int) -> bool:
    if not busy_slots:
        return False
    for token in busy_slots.split(","):
        token = token.strip()
        if ":" not in token or "-" not in token:
            continue
        try:
            d_str, p_str = token.split(":", 1)
            s_str, e_str = p_str.split("-", 1)
            if int(d_str) == day_of_week and not (end_p < int(s_str) or start_p > int(e_str)):
                return True
        except Exception:
            continue
    return False


# --- v5.4: Can bang tai & Tu dong de xuat lich giang day ---
@router.post("/assignments/suggest")
def suggest_schedule(payload: SuggestScheduleRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    course = db.query(Course).filter(Course.id == payload.course_id).first()
    if not course:
        raise HTTPException(status_code=404, detail="Khong tim thay hoc phan")
    days_to_try = [payload.preferred_day] if payload.preferred_day else [2, 3, 4, 5, 6]
    candidates = []

    for lec in db.query(Lecturer).all():
        stats = _effective_lecturer_hours(db, lec)
        score = 50.0
        reasons = []

        # 1. Specialty match
        if lec.specialty and course.name and (lec.specialty.lower() in course.name.lower() or course.name.lower() in lec.specialty.lower()):
            score += 25.0
            reasons.append("Khop chuyen mon")

        # 2. Load balancing (higher remaining quota => higher score)
        if stats["quota_remaining"] >= payload.hours:
            score += 20.0
            reasons.append(f"Con du {stats['quota_remaining']}h so voi dinh muc")
        elif stats["quota_remaining"] > 0:
            score += 10.0
            reasons.append("Sap du dinh muc")
        else:
            score -= 20.0
            reasons.append("Dang vuot dinh muc")

        # 3. Contract validity
        if lec.lecturer_type == "CO_HUU":
            score += 10.0
        elif lec.contract_approved:
            score += 5.0
            reasons.append("Thinh giang da duyet HD")
        else:
            score -= 30.0
            reasons.append("Thinh giang CHUA duyet HD")

        # 4. Find best free day + room respecting busy_slots & preferred_days
        chosen_day, chosen_room = None, None
        pref_days = {int(x) for x in (lec.preferred_days or "").split(",") if x.strip().isdigit()}
        for d in days_to_try:
            if _is_busy_slot(lec.busy_slots or "", d, payload.start_period, payload.end_period):
                continue
            for rm in _get_room_codes(db):
                if not _has_schedule_conflict(db, lec.id, payload.semester, d, payload.start_period, payload.end_period, room=rm, class_code=payload.class_code):
                    chosen_day, chosen_room = d, rm
                    break
            if chosen_day:
                break
        if chosen_day is None:
            continue
        if chosen_day in pref_days:
            score += 10.0
            reasons.append(f"Dung ngay uu tien (Thu {chosen_day})")

        candidates.append({
            "lecturer_id": lec.id,
            "lecturer_name": lec.user.full_name,
            "academic_rank": lec.academic_rank,
            "position_role": lec.position_role,
            "lecturer_type": lec.lecturer_type,
            "contract_approved": bool(lec.contract_approved),
            "total_hours": stats["total_hours"],
            "effective_quota": stats["effective_quota"],
            "quota_remaining": stats["quota_remaining"],
            "suggested_day": chosen_day,
            "suggested_room": chosen_room,
            "score": round(score, 1),
            "reasons": reasons,
        })

    candidates.sort(key=lambda x: x["score"], reverse=True)
    return {"course": course.name, "candidates": candidates[:6]}


@router.get("/rebalance/suggestions")
def rebalance_suggestions(db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    lecs = [(l, _effective_lecturer_hours(db, l)) for l in db.query(Lecturer).all()]
    overloaded = [(l, s) for l, s in lecs if s["band"] == "RED" or s["quota_remaining"] < 0]
    underloaded = [(l, s) for l, s in lecs if s["quota_remaining"] >= 30]
    tips = []
    for ol, os_ in overloaded:
        for ul, us_ in underloaded:
            if ul.lecturer_type == "THINH_GIANG" and not ul.contract_approved:
                continue
            tips.append({
                "from_lecturer": ol.user.full_name,
                "from_ratio": os_["ratio"],
                "to_lecturer": ul.user.full_name,
                "to_remaining_hours": us_["quota_remaining"],
                "suggestion": f"Chuyen bot 1 lop tu {ol.user.full_name} sang {ul.user.full_name} de can bang tai.",
            })
    return {"overloaded_count": len(overloaded), "underloaded_count": len(underloaded), "suggestions": tips[:10]}


# --- v5.5: CRUD Tai khoan, Hoc phan & Phong hoc ---
@router.put("/users/{user_id}")
def update_user_by_pdt(user_id: int, payload: UserUpdateByPDT, db: Session = Depends(get_db), admin: User = Depends(require_roles("PHONG_DAO_TAO"))):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="Khong tim thay tai khoan")
    if payload.full_name is not None:
        u.full_name = payload.full_name.strip()
    if payload.role is not None:
        if payload.role not in ("PHONG_DAO_TAO", "TRUONG_KHOA", "GIANG_VIEN"):
            raise HTTPException(status_code=400, detail="Vai tro khong hop le")
        u.role = payload.role
    if payload.email is not None:
        u.email = payload.email.strip() or None
    if payload.telegram_chat_id is not None:
        u.telegram_chat_id = payload.telegram_chat_id.strip() or None
    if payload.zalo_chat_id is not None:
        u.zalo_chat_id = payload.zalo_chat_id.strip() or None
    if payload.is_active is not None:
        u.is_active = payload.is_active
    if payload.reset_password:
        if len(payload.reset_password) < 6:
            raise HTTPException(status_code=400, detail="Mat khau moi toi thieu 6 ky tu")
        u.password_hash = hash_password(payload.reset_password)
        u.must_change_password = True
    db.commit()
    log_action(db, admin.id, "UPDATE_USER", "users", u.id, {"role": u.role, "is_active": u.is_active})
    return {"id": u.id, "username": u.username, "role": u.role, "is_active": u.is_active}


@router.delete("/users/{user_id}")
def delete_user_by_pdt(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles("PHONG_DAO_TAO"))):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Khong the tu xoa tai khoan dang dang nhap")
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="Khong tim thay tai khoan")
    if u.lecturer:
        used_assign = db.query(TeachingAssignment).filter(TeachingAssignment.lecturer_id == u.lecturer.id).count()
        if used_assign > 0:
            u.is_active = False
            db.commit()
            return {"status": "deactivated", "message": "Giang vien da co lich day, da chuyen sang trang thai khoa tai khoan"}
    db.delete(u)
    db.commit()
    log_action(db, admin.id, "DELETE_USER", "users", user_id, {})
    return {"status": "deleted"}


@router.put("/courses/{course_id}")
def update_course(course_id: int, payload: CourseUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    c = db.query(Course).filter(Course.id == course_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Khong tim thay hoc phan")
    if payload.code is not None:
        new_code = payload.code.strip().upper()
        dup = db.query(Course).filter(Course.code == new_code, Course.id != course_id).first()
        if dup:
            raise HTTPException(status_code=409, detail="Ma hoc phan da ton tai")
        c.code = new_code
    if payload.name is not None:
        c.name = payload.name.strip()
    if payload.credits is not None:
        c.credits = payload.credits
    if payload.standard_hours is not None:
        c.standard_hours = payload.standard_hours
    if payload.faculty_id is not None:
        c.faculty_id = payload.faculty_id
    db.commit()
    log_action(db, user.id, "UPDATE_COURSE", "courses", c.id, {"code": c.code, "name": c.name})
    return {"id": c.id, "code": c.code, "name": c.name, "credits": c.credits, "standard_hours": c.standard_hours}


@router.delete("/courses/{course_id}")
def delete_course(course_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    c = db.query(Course).filter(Course.id == course_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Khong tim thay hoc phan")
    used = db.query(TeachingAssignment).filter(TeachingAssignment.course_id == course_id).count()
    if used > 0:
        raise HTTPException(status_code=409, detail="Hoc phan dang co lop phan cong, khong the xoa")
    db.delete(c)
    db.commit()
    log_action(db, user.id, "DELETE_COURSE", "courses", course_id, {})
    return {"status": "deleted"}


@router.get("/rooms")
def list_rooms(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Room).order_by(Room.code).all()
    return [
        {"id": r.id, "code": r.code, "name": r.name, "capacity": r.capacity, "room_type": r.room_type, "is_active": bool(r.is_active)}
        for r in rows
    ]


@router.post("/rooms")
def create_room(payload: RoomCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    code = payload.code.strip().upper()
    if db.query(Room).filter(Room.code == code).first():
        raise HTTPException(status_code=409, detail="Ma phong hoc da ton tai")
    r = Room(code=code, name=payload.name.strip() or f"Phong {code}", capacity=payload.capacity, room_type=payload.room_type, is_active=payload.is_active)
    db.add(r)
    db.commit()
    db.refresh(r)
    log_action(db, user.id, "CREATE_ROOM", "rooms", r.id, {"code": r.code})
    return {"id": r.id, "code": r.code, "name": r.name, "capacity": r.capacity, "room_type": r.room_type, "is_active": bool(r.is_active)}


@router.put("/rooms/{room_id}")
def update_room(room_id: int, payload: RoomUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    r = db.query(Room).filter(Room.id == room_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Khong tim thay phong hoc")
    if payload.code is not None:
        new_code = payload.code.strip().upper()
        dup = db.query(Room).filter(Room.code == new_code, Room.id != room_id).first()
        if dup:
            raise HTTPException(status_code=409, detail="Ma phong hoc da ton tai")
        r.code = new_code
    if payload.name is not None:
        r.name = payload.name.strip()
    if payload.capacity is not None:
        r.capacity = payload.capacity
    if payload.room_type is not None:
        r.room_type = payload.room_type
    if payload.is_active is not None:
        r.is_active = payload.is_active
    db.commit()
    log_action(db, user.id, "UPDATE_ROOM", "rooms", r.id, {"code": r.code})
    return {"id": r.id, "code": r.code, "name": r.name, "capacity": r.capacity, "room_type": r.room_type, "is_active": bool(r.is_active)}


@router.delete("/rooms/{room_id}")
def delete_room(room_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    r = db.query(Room).filter(Room.id == room_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Khong tim thay phong hoc")
    db.delete(r)
    db.commit()
    log_action(db, user.id, "DELETE_ROOM", "rooms", room_id, {})
    return {"status": "deleted"}

import ast as _ast
import operator as _op

_SAFE_OPS = {
    _ast.Add: _op.add, _ast.Sub: _op.sub, _ast.Mult: _op.mul,
    _ast.Div: _op.truediv, _ast.Pow: _op.pow, _ast.USub: _op.neg,
}
_SAFE_FUNCS = {"max": max, "min": min, "round": round, "abs": abs}


def _safe_eval_expr(expr: str, variables: dict) -> float:
    def _eval(node):
        if isinstance(node, _ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, _ast.Name):
            if node.id in variables:
                return float(variables[node.id])
            raise ValueError(f"Bien khong hop le: {node.id}")
        if isinstance(node, _ast.BinOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, _ast.UnaryOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name) and node.func.id in _SAFE_FUNCS:
            return float(_SAFE_FUNCS[node.func.id](*[_eval(a) for a in node.args]))
        raise ValueError("Bieu thuc khong duoc phep")
    tree = _ast.parse(expr, mode="eval")
    return round(float(_eval(tree.body)), 2)


# --- v5.6: Nang luc giang day (Rang buoc cung GV - Hoc phan) ---
@router.get("/competencies")
def list_competencies(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(LecturerCompetency).all()
    return [
        {
            "id": r.id, "lecturer_id": r.lecturer_id, "lecturer_name": r.lecturer.user.full_name,
            "course_id": r.course_id, "course_code": r.course.code, "course_name": r.course.name, "note": r.note,
        }
        for r in rows
    ]


@router.post("/competencies")
def add_competency(payload: CompetencyCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    exists = db.query(LecturerCompetency).filter(
        LecturerCompetency.lecturer_id == payload.lecturer_id,
        LecturerCompetency.course_id == payload.course_id,
    ).first()
    if exists:
        raise HTTPException(status_code=409, detail="Giang vien da co nang luc cho hoc phan nay")
    rec = LecturerCompetency(lecturer_id=payload.lecturer_id, course_id=payload.course_id, note=payload.note)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    log_action(db, user.id, "ADD_COMPETENCY", "lecturer_competencies", rec.id, {"lecturer_id": rec.lecturer_id, "course_id": rec.course_id})
    return {"id": rec.id, "status": "ok"}


@router.delete("/competencies/{comp_id}")
def delete_competency(comp_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO", "TRUONG_KHOA"))):
    rec = db.query(LecturerCompetency).filter(LecturerCompetency.id == comp_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Khong tim thay ban ghi")
    db.delete(rec)
    db.commit()
    return {"status": "deleted"}


# --- v5.6: Cong thuc quy doi dong (No-code Rule Engine) ---
@router.get("/formulas")
def list_formulas(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [
        {"id": f.id, "code": f.code, "name": f.name, "unit": f.unit, "coefficient": f.coefficient, "expression": f.expression, "academic_year": f.academic_year, "note": f.note}
        for f in db.query(ConversionFormula).all()
    ]


@router.post("/formulas")
def create_formula(payload: FormulaCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("PHONG_DAO_TAO"))):
    code = payload.code.strip().upper()
    if db.query(ConversionFormula).filter(ConversionFormula.code == code).first():
        raise HTTPException(status_code=409, detail="Ma cong thuc da ton tai")
    f = ConversionFormula(code=code, name=payload.name, unit=payload.unit, coefficient=payload.coefficient, expression=payload.expression, academic_year=payload.academic_year, note=payload.note)
    db.add(f)
    db.commit()
    db.refresh(f)
    return {"id": f.id, "code": f.code, "expression": f.expression}


@router.post("/formulas/{formula_id}/evaluate")
def evaluate_formula(formula_id: int, payload: FormulaEvalRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    f = db.query(ConversionFormula).filter(ConversionFormula.id == formula_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Khong tim thay cong thuc")
    vars_dict = {"he_so": f.coefficient, **(payload.variables or {})}
    try:
        result = _safe_eval_expr(f.expression, vars_dict)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Loi tinh bieu thuc: {exc}")
    return {"code": f.code, "expression": f.expression, "variables": vars_dict, "result_hours": result}


# --- v5.6: State Machine nhiem vu & lich su minh chung ---
@router.post("/tasks/{task_id}/accept")
def accept_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = db.query(OtherTask).filter(OtherTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Khong tim thay nhiem vu")
    task.status = "IN_PROGRESS"
    db.commit()
    log_action(db, user.id, "ACCEPT_TASK", "other_tasks", task.id, {"status": "IN_PROGRESS"})
    return {"id": task.id, "status": task.status}


@router.get("/tasks/{task_id}/evidences")
def list_task_evidences(task_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(EvidenceRecord).filter(EvidenceRecord.task_id == task_id).order_by(EvidenceRecord.id.desc()).all()
    return [
        {"id": r.id, "file_path": r.file_path, "description": r.description, "status": r.status, "reject_reason": r.reject_reason, "submitted_at": r.submitted_at.isoformat()}
        for r in rows
    ]
