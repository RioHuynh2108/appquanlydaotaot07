from datetime import date
from typing import Optional
from pydantic import BaseModel


class LoginRequest(BaseModel):
    username: str
    password: str


class UserCreateByPDT(BaseModel):
    username: str
    full_name: str
    role: str = "GIANG_VIEN"
    email: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    zalo_chat_id: Optional[str] = None
    default_password: str = "123456"
    lecturer_code: Optional[str] = None
    faculty_id: Optional[int] = 1
    specialty: str = "CNTT"
    lecturer_type: str = "CO_HUU"
    contract_approved: bool = True
    max_hours: float = 320.0


class LecturerContractUpdate(BaseModel):
    lecturer_type: str = "CO_HUU"
    contract_approved: bool = True
    max_hours: Optional[float] = None


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class CourseCreate(BaseModel):
    code: str
    name: str
    credits: int = 3
    standard_hours: float = 45.0
    faculty_id: int = 1


class ProposalCreate(BaseModel):
    academic_year: str = "2026-2027"
    semester: str = "2026-1"
    class_code: str
    enrolled_students: int = 50
    course_id: int
    proposed_lecturer_id: Optional[int] = None


class ProposalReview(BaseModel):
    status: str  # APPROVED | REVISION_REQUESTED | REJECTED
    review_note: str = ""


class ProposalAllocate(BaseModel):
    room: str = "A1-201"
    day_of_week: int = 2
    start_period: int = 1
    end_period: int = 4
    hours: Optional[float] = None
    lecturer_id: Optional[int] = None


class AssignmentCreate(BaseModel):
    course_id: int
    lecturer_id: int
    class_code: str
    semester: str = "2026-1"
    room: str = "A1-201"
    day_of_week: int = 2
    start_period: int = 1
    end_period: int = 4
    start_date: Optional[date] = None
    hours: float = 45.0
    enrolled_students: int = 50
    workflow_state: str = "DRAFT"
    notify_channels: list[str] = ["email", "telegram"]


class AssignmentUpdate(BaseModel):
    lecturer_id: Optional[int] = None
    room: Optional[str] = None
    day_of_week: Optional[int] = None
    start_period: Optional[int] = None
    end_period: Optional[int] = None
    hours: Optional[float] = None
    workflow_state: Optional[str] = None
    is_locked: Optional[bool] = None
    status: Optional[str] = None
    notify_channels: list[str] = ["email", "telegram"]


class SplitCreate(BaseModel):
    lecturer_id: int
    share_type: str = "TH"
    hours: float


class SettlementUpdate(BaseModel):
    final_students: int
    missed_sessions: int = 0
    compensated_sessions: int = 0
    settle_now: bool = False


class ChangeRequestCreate(BaseModel):
    assignment_id: int
    request_type: str = "RESCHEDULE"  # RESCHEDULE | MAKEUP | SUBSTITUTE_ONLINE
    replacement_lecturer_id: Optional[int] = None
    new_day_of_week: int = 2
    new_start_period: int = 1
    new_end_period: int = 4
    new_room: str = "A1-205"
    reason: str = ""


class ChangeRequestReview(BaseModel):
    status: str  # APPROVED | REJECTED


class TaskCreate(BaseModel):
    lecturer_id: int
    title: str
    category: str = "NCKH"
    converted_hours: float = 10.0
    deadline: Optional[date] = None
    notify_channels: list[str] = ["email", "telegram"]


class TaskSubmit(BaseModel):
    evidence_note: str


class TaskReview(BaseModel):
    status: str  # APPROVED | REJECTED
    note: Optional[str] = None


class ConfigUpdate(BaseModel):
    value: float


class LecturerProfileUpdate(BaseModel):
    academic_rank: Optional[str] = None
    position_role: Optional[str] = None
    reduction_ratio: Optional[float] = None
    teaching_quota_hours: Optional[float] = None
    preferred_days: Optional[str] = None
    busy_slots: Optional[str] = None
    specialty: Optional[str] = None
    max_hours: Optional[float] = None


class NormRuleUpdate(BaseModel):
    value: float
    note: Optional[str] = None


class SuggestScheduleRequest(BaseModel):
    course_id: int
    class_code: str = "D26CQCN_AUTO"
    semester: str = "2026-1"
    hours: float = 45.0
    preferred_day: Optional[int] = None
    start_period: int = 1
    end_period: int = 4


class UserUpdateByPDT(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    email: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    zalo_chat_id: Optional[str] = None
    is_active: Optional[bool] = None
    reset_password: Optional[str] = None


class CourseUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    credits: Optional[int] = None
    standard_hours: Optional[float] = None
    faculty_id: Optional[int] = None


class RoomCreate(BaseModel):
    code: str
    name: str = ""
    capacity: int = 60
    room_type: str = "LY_THUYET"
    is_active: bool = True


class RoomUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    capacity: Optional[int] = None
    room_type: Optional[str] = None
    is_active: Optional[bool] = None


class CompetencyCreate(BaseModel):
    lecturer_id: int
    course_id: int
    note: str = ""


class FormulaCreate(BaseModel):
    code: str
    name: str
    unit: str = "tiet"
    coefficient: float = 1.0
    expression: str = "so_tiet * he_so"
    academic_year: str = "2026-2027"
    note: str = ""


class FormulaEvalRequest(BaseModel):
    variables: dict = {}
