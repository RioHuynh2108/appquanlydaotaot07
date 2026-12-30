from datetime import date, timedelta
from app.db.session import Base, engine, SessionLocal
from app.models.entities import (
    Faculty, User, Lecturer, Course, CourseProposal,
    Room, TeachingAssignment, OtherTask, WorkloadConfig, NormRule, LecturerCompetency, ConversionFormula
)
from app.core.security import hash_password, generate_calendar_token


def seed():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        cntt = Faculty(code="CNTT", name="Khoa Cong nghe thong tin")
        db.add(cntt)
        db.flush()

        u_pdt = User(username="phongdaotao", full_name="Phong Dao tao", email="pdt@example.edu.vn", role="PHONG_DAO_TAO", password_hash=hash_password("123456"), calendar_token=generate_calendar_token(), must_change_password=False)
        u_tk = User(username="truongkhoa_cntt", full_name="Truong khoa CNTT", email="tk.cntt@example.edu.vn", role="TRUONG_KHOA", password_hash=hash_password("123456"), calendar_token=generate_calendar_token(), must_change_password=False)
        u_an = User(username="gv_an", full_name="TS. Nguyen Van An", email="an@example.edu.vn", telegram_chat_id="", role="GIANG_VIEN", password_hash=hash_password("123456"), calendar_token=generate_calendar_token(), must_change_password=False)
        u_binh = User(username="gv_binh", full_name="ThS. Tran Thi Binh", email="binh@example.edu.vn", telegram_chat_id="", role="GIANG_VIEN", password_hash=hash_password("123456"), calendar_token=generate_calendar_token(), must_change_password=True)
        u_tg = User(username="gv_thinhgiang", full_name="ThS. Le Minh (Thinh giang)", email="minh.tg@example.edu.vn", telegram_chat_id="", role="GIANG_VIEN", password_hash=hash_password("123456"), calendar_token=generate_calendar_token(), must_change_password=False)
        db.add_all([u_pdt, u_tk, u_an, u_binh, u_tg])
        db.flush()

        lec_an = Lecturer(user_id=u_an.id, faculty_id=cntt.id, lecturer_code="GV001", specialty="Ky thuat lap trinh", lecturer_type="CO_HUU", contract_approved=True, academic_rank="TS", position_role="GIANG_VIEN_CHINH", reduction_ratio=0.0, teaching_quota_hours=270, preferred_days="2,3,5", busy_slots="4:1-4", max_hours=320)
        lec_binh = Lecturer(user_id=u_binh.id, faculty_id=cntt.id, lecturer_code="GV002", specialty="Co so du lieu", lecturer_type="CO_HUU", contract_approved=True, academic_rank="PGS", position_role="TRUONG_KHOA", reduction_ratio=0.35, teaching_quota_hours=175.5, preferred_days="3,4,6", busy_slots="2:1-4", max_hours=260)
        lec_tg = Lecturer(user_id=u_tg.id, faculty_id=cntt.id, lecturer_code="TG001", specialty="Mang may tinh", lecturer_type="THINH_GIANG", contract_approved=False, academic_rank="ThS", position_role="GIANG_VIEN", reduction_ratio=0.0, teaching_quota_hours=180, preferred_days="5,6,7", busy_slots="", max_hours=180)
        db.add_all([lec_an, lec_binh, lec_tg])
        db.flush()

        c1 = Course(code="INT101", name="Ky thuat lap trinh", credits=3, standard_hours=45, faculty_id=cntt.id)
        c2 = Course(code="INT102", name="Co so du lieu", credits=3, standard_hours=45, faculty_id=cntt.id)
        c3 = Course(code="INT103", name="Mang may tinh", credits=3, standard_hours=45, faculty_id=cntt.id)
        db.add_all([c1, c2, c3])
        db.flush()

        db.add_all([
            CourseProposal(academic_year="2026-2027", semester="2026-1", class_code="D26CQCN03", enrolled_students=65, course_id=c3.id, proposed_lecturer_id=lec_tg.id, status="SUBMITTED"),
        ])

        db.add_all([
            TeachingAssignment(course_id=c1.id, lecturer_id=lec_an.id, class_code="D26CQCN01", semester="2026-1", room="A1-201", day_of_week=2, start_period=1, end_period=4, hours=45, enrolled_students=60, final_students=58, workflow_state="TEACHING"),
            TeachingAssignment(course_id=c2.id, lecturer_id=lec_binh.id, class_code="D26CQCN02", semester="2026-1", room="B2-304", day_of_week=4, start_period=6, end_period=9, hours=45, enrolled_students=55, final_students=55, workflow_state="TK_APPROVED"),
            TeachingAssignment(course_id=c3.id, lecturer_id=lec_tg.id, class_code="D26CQCN04", semester="2026-1", room="C1-102", day_of_week=5, start_period=1, end_period=4, hours=45, enrolled_students=50, final_students=50, workflow_state="DRAFT"),
        ])

        db.add_all([
            OtherTask(lecturer_id=lec_an.id, title="Cham bai thi giua ky INT101", category="KHAO_THI", converted_hours=10, deadline=date.today() + timedelta(days=2), status="PENDING"),
            OtherTask(lecturer_id=lec_binh.id, title="Nop de cuong NCKH cap khoa", category="NCKH", converted_hours=20, deadline=date.today() + timedelta(days=5), status="SUBMITTED"),
        ])

        db.add(WorkloadConfig(key="STANDARD_HOURS_PER_YEAR", value=270.0, description="Dinh muc gio chuan mac dinh"))

        db.add_all([
            NormRule(category="BASE_QUOTA", code="STANDARD_TEACHING_HOURS", name="Dinh muc gio chuan giang day/nam (tham chieu)", value=270.0, unit="hours", note="Co the dieu chinh theo quy che truong"),
            NormRule(category="POSITION_REDUCTION", code="RED_TRUONG_KHOA", name="Giam tru Truong khoa", value=0.35, unit="ratio", note="Ty le giam dinh muc tham chieu"),
            NormRule(category="POSITION_REDUCTION", code="RED_PHO_KHOA", name="Giam tru Pho khoa", value=0.25, unit="ratio", note="Ty le giam dinh muc tham chieu"),
            NormRule(category="POSITION_REDUCTION", code="RED_GIANG_VIEN_CHINH", name="Giam tru Giảng viên chính (neu co)", value=0.0, unit="ratio", note="Tuy chinh theo quy che"),
            NormRule(category="RANK_COEFFICIENT", code="COEF_GS", name="He so Giao su (GS)", value=1.3, unit="coef", note="Tham chieu quy doi"),
            NormRule(category="RANK_COEFFICIENT", code="COEF_PGS", name="He so Pho Giao su (PGS)", value=1.2, unit="coef", note="Tham chieu quy doi"),
            NormRule(category="RANK_COEFFICIENT", code="COEF_TS", name="He so Tien si (TS)", value=1.1, unit="coef", note="Tham chieu quy doi"),
            NormRule(category="RANK_COEFFICIENT", code="COEF_ThS", name="He so Thac si (ThS)", value=1.0, unit="coef", note="Tham chieu quy doi"),
            NormRule(category="NCKH_CONVERSION", code="NCKH_PAPER_INTL", name="Bai bao quoc te (quy doi gio chuan)", value=60.0, unit="hours", note="Tham chieu"),
            NormRule(category="NCKH_CONVERSION", code="NCKH_TOPIC_MINISTRY", name="De tai cap Bo/Nganh (quy doi gio chuan)", value=120.0, unit="hours", note="Tham chieu"),
        ])
        db.add_all([
            Room(code="A1-201", name="Giang duong A1-201", capacity=70, room_type="LY_THUYET", is_active=True),
            Room(code="A1-202", name="Giang duong A1-202", capacity=70, room_type="LY_THUYET", is_active=True),
            Room(code="A1-205", name="Phong hoc A1-205", capacity=60, room_type="LY_THUYET", is_active=True),
            Room(code="B2-304", name="Phong hoc B2-304", capacity=60, room_type="LY_THUYET", is_active=True),
            Room(code="C1-102", name="Phong hoc C1-102", capacity=50, room_type="LY_THUYET", is_active=True),
            Room(code="LAB-01", name="Phong thuc hanh may tinh 01", capacity=45, room_type="LAB", is_active=True),
            Room(code="LAB-02", name="Phong thuc hanh may tinh 02", capacity=45, room_type="LAB", is_active=True),
        ])
        db.add_all([
            LecturerCompetency(lecturer_id=lec_an.id, course_id=c1.id, note="Chuyen mon chinh"),
            LecturerCompetency(lecturer_id=lec_an.id, course_id=c2.id, note="Co the giang day"),
            LecturerCompetency(lecturer_id=lec_binh.id, course_id=c2.id, note="Chuyen mon chinh"),
            LecturerCompetency(lecturer_id=lec_tg.id, course_id=c3.id, note="Chuyen mon chinh"),
        ])
        db.add_all([
            ConversionFormula(code="GIANG_DAY_LOP_DONG", name="Giang day ly thuyet (he so lop dong)", unit="tiet", coefficient=1.1, expression="so_tiet * he_so * (1 + max(0, si_so - 40) * 0.01)", academic_year="2026-2027", note="Tham chieu quy che"),
            ConversionFormula(code="HUONG_DAN_KLTN", name="Huong dan khoa luan tot nghiep", unit="sinh_vien", coefficient=15.0, expression="so_sv * he_so", academic_year="2026-2027", note="Tham chieu"),
            ConversionFormula(code="CHAM_THI", name="Cham bai thi tu luan", unit="bai", coefficient=0.25, expression="so_bai * he_so", academic_year="2026-2027", note="Tham chieu"),
        ])
        db.commit()
        print("Seed du lieu v5.6 thanh cong!")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
