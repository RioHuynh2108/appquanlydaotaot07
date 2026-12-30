from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy.orm import Session
from app.core.config import EXPORTS_DIR
from app.models.entities import Lecturer, TeachingAssignment, OtherTask


def export_workload_excel(db: Session) -> Path:
    out_path = EXPORTS_DIR / "bao_cao_khoi_luong_nhom1.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "TongHopGioChuan"
    headers = ["Ma GV", "Ho ten", "Khoa", "Gio giang day", "Gio nhiem vu", "Tong gio", "Dinh muc"]
    ws.append(headers)
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E3A8A")
    for lec in db.query(Lecturer).all():
        t_hours = sum(a.hours for a in db.query(TeachingAssignment).filter(TeachingAssignment.lecturer_id == lec.id, TeachingAssignment.status != "CANCELLED").all())
        o_hours = sum(t.converted_hours for t in db.query(OtherTask).filter(OtherTask.lecturer_id == lec.id, OtherTask.status == "APPROVED").all())
        ws.append([lec.lecturer_code, lec.user.full_name, lec.faculty.name, t_hours, o_hours, t_hours + o_hours, lec.max_hours])
    wb.save(out_path)
    return out_path
