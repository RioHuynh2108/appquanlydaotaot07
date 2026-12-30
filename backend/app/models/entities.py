from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text, ForeignKey, Date
)
from sqlalchemy.orm import relationship
from app.db.session import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, index=True, nullable=False)
    full_name = Column(String(128), nullable=False)
    email = Column(String(128), nullable=True)
    telegram_chat_id = Column(String(64), nullable=True)
    zalo_chat_id = Column(String(64), nullable=True)
    calendar_token = Column(String(64), unique=True, index=True, nullable=True)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(32), nullable=False)  # PHONG_DAO_TAO | TRUONG_KHOA | GIANG_VIEN
    is_active = Column(Boolean, default=True)
    must_change_password = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    lecturer = relationship("Lecturer", back_populates="user", uselist=False)


class Faculty(Base):
    __tablename__ = "faculties"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), unique=True, nullable=False)
    name = Column(String(128), nullable=False)


class Lecturer(Base):
    __tablename__ = "lecturers"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id"), nullable=False)
    lecturer_code = Column(String(32), unique=True, nullable=False)
    specialty = Column(String(128), default="CNTT")
    lecturer_type = Column(String(32), default="CO_HUU")  # CO_HUU | THINH_GIANG
    contract_approved = Column(Boolean, default=True)
    academic_rank = Column(String(32), default="ThS")  # CN | ThS | TS | PGS | GS
    position_role = Column(String(32), default="GIANG_VIEN")  # GIANG_VIEN | GIANG_VIEN_CHINH | PHO_KHOA | TRUONG_KHOA
    reduction_ratio = Column(Float, default=0.0)  # 0.0 - 0.5
    teaching_quota_hours = Column(Float, default=270.0)
    preferred_days = Column(String(64), default="2,3,4,5,6")
    busy_slots = Column(String(128), default="")  # e.g. "2:1-4,4:6-9"
    max_hours = Column(Float, default=320.0)

    user = relationship("User", back_populates="lecturer")
    faculty = relationship("Faculty")


class Course(Base):
    __tablename__ = "courses"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), unique=True, nullable=False)
    name = Column(String(128), nullable=False)
    credits = Column(Integer, default=3)
    standard_hours = Column(Float, default=45.0)
    faculty_id = Column(Integer, ForeignKey("faculties.id"), nullable=False)


class CourseProposal(Base):
    __tablename__ = "course_proposals"
    id = Column(Integer, primary_key=True, index=True)
    academic_year = Column(String(32), default="2026-2027")
    semester = Column(String(32), default="2026-1")
    class_code = Column(String(64), nullable=False)
    enrolled_students = Column(Integer, default=50)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    proposed_lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    status = Column(String(32), default="DRAFT")  # DRAFT | SUBMITTED | APPROVED | REVISION_REQUESTED | REJECTED | ALLOCATED
    review_note = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course = relationship("Course")
    proposed_lecturer = relationship("Lecturer")


class TeachingAssignment(Base):
    __tablename__ = "teaching_assignments"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=False)
    class_code = Column(String(64), nullable=False)
    semester = Column(String(32), nullable=False, default="2026-1")
    room = Column(String(64), default="A1-201")
    day_of_week = Column(Integer, default=2)
    start_period = Column(Integer, default=1)
    end_period = Column(Integer, default=4)
    start_date = Column(Date, nullable=True)
    hours = Column(Float, default=45.0)
    enrolled_students = Column(Integer, default=50)
    final_students = Column(Integer, default=50)
    missed_sessions = Column(Integer, default=0)
    compensated_sessions = Column(Integer, default=0)
    workflow_state = Column(String(32), default="DRAFT")  # OPENED | DRAFT | TK_APPROVED | LOCKED | TEACHING | SETTLED
    is_locked = Column(Boolean, default=False)
    status = Column(String(32), default="ASSIGNED")  # ASSIGNED | UPDATED | CANCELLED
    google_event_id = Column(String(128), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course = relationship("Course")
    lecturer = relationship("Lecturer")
    splits = relationship("TeachingSplit", back_populates="assignment", cascade="all, delete-orphan")


class TeachingSplit(Base):
    __tablename__ = "teaching_splits"
    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("teaching_assignments.id", ondelete="CASCADE"), nullable=False)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=False)
    share_type = Column(String(32), default="LT")  # LT | TH | PHAN_CHIA
    hours = Column(Float, default=22.5)

    assignment = relationship("TeachingAssignment", back_populates="splits")
    lecturer = relationship("Lecturer")


class ScheduleChangeRequest(Base):
    __tablename__ = "schedule_change_requests"
    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("teaching_assignments.id", ondelete="CASCADE"), nullable=False)
    requester_lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=False)
    replacement_lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    request_type = Column(String(32), default="RESCHEDULE")  # RESCHEDULE | MAKEUP | SUBSTITUTE_ONLINE
    new_day_of_week = Column(Integer, default=2)
    new_start_period = Column(Integer, default=1)
    new_end_period = Column(Integer, default=4)
    new_room = Column(String(64), default="A1-205")
    reason = Column(Text, default="")
    status = Column(String(32), default="PENDING_TK")  # PENDING_TK | PENDING_PDT | APPROVED | REJECTED
    created_at = Column(DateTime, default=datetime.utcnow)

    assignment = relationship("TeachingAssignment")
    requester = relationship("Lecturer", foreign_keys=[requester_lecturer_id])
    replacement = relationship("Lecturer", foreign_keys=[replacement_lecturer_id])


class OtherTask(Base):
    __tablename__ = "other_tasks"
    id = Column(Integer, primary_key=True, index=True)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=False)
    title = Column(String(200), nullable=False)
    category = Column(String(64), default="NCKH")
    converted_hours = Column(Float, default=10.0)
    deadline = Column(Date, nullable=True)
    status = Column(String(32), default="PENDING")  # PENDING | SUBMITTED | APPROVED | REJECTED
    evidence_note = Column(Text, nullable=True)
    evidence_file = Column(String(255), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    lecturer = relationship("Lecturer")


class WorkloadConfig(Base):
    __tablename__ = "workload_configs"
    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(64), unique=True, nullable=False)
    value = Column(Float, nullable=False)
    description = Column(String(200), default="")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    action = Column(String(64), nullable=False)
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(Integer, default=0)
    detail = Column(Text, default="{}")
    old_data = Column(Text, default="{}")
    new_data = Column(Text, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)


class NormRule(Base):
    __tablename__ = "norm_rules"
    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(32), nullable=False)  # POSITION_REDUCTION | RANK_COEFFICIENT | NCKH_CONVERSION | BASE_QUOTA
    code = Column(String(64), unique=True, nullable=False)
    name = Column(String(160), nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String(32), default="ratio")  # ratio | hours | coef
    note = Column(Text, default="")


class Room(Base):
    __tablename__ = "rooms"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), unique=True, nullable=False)
    name = Column(String(128), default="")
    capacity = Column(Integer, default=60)
    room_type = Column(String(32), default="LY_THUYET")  # LY_THUYET | LAB | HOI_TRUONG
    is_active = Column(Boolean, default=True)


class LecturerCompetency(Base):
    """Rang buoc cung: Giang vien chi duoc giang day hoc phan co trong bang nay (NangLucGiangDay)."""
    __tablename__ = "lecturer_competencies"
    id = Column(Integer, primary_key=True, index=True)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id", ondelete="CASCADE"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False)
    note = Column(String(200), default="")

    lecturer = relationship("Lecturer")
    course = relationship("Course")


class ConversionFormula(Base):
    """Bo quy doi gio chuan cau hinh dong (CongThucQuyDoi) - No-code Rule Engine."""
    __tablename__ = "conversion_formulas"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(64), unique=True, nullable=False)
    name = Column(String(160), nullable=False)
    unit = Column(String(32), default="tiet")  # tiet | bai | sinh_vien | de_tai
    coefficient = Column(Float, default=1.0)
    expression = Column(String(255), default="so_tiet * he_so")
    academic_year = Column(String(32), default="2026-2027")
    note = Column(Text, default="")


class EvidenceRecord(Base):
    """Lich su nop minh chung & ly do tu choi (MinhChungKetQua)."""
    __tablename__ = "evidence_records"
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("other_tasks.id", ondelete="CASCADE"), nullable=False)
    file_path = Column(String(255), default="")
    description = Column(Text, default="")
    status = Column(String(32), default="PENDING_REVIEW")  # PENDING_REVIEW | APPROVED | REVISION_REQUIRED
    reject_reason = Column(Text, default="")
    submitted_at = Column(DateTime, default=datetime.utcnow)

    task = relationship("OtherTask")
