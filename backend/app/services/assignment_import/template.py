"""The 任課分配 template (.xlsx) a 教學組長 downloads, fills in and uploads.

Sheets: 任課分配 (the one read back -- headers only), 說明, and three
reference lists from the record itself: 參與教師, 科目 and 班級代碼.
"""

from dataclasses import dataclass
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy.orm import Session

from app.models.grade_class import Class
from app.models.schedule_version import ScheduleVersion
from app.services.assignment_import.parsing import HEADERS, SHEET_NAME
from app.services.assignment_import.service import class_code, load_record_data
from app.services.school_scope import get_in_school

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEMPLATE_FILENAME = "任課分配範本.xlsx"

INSTRUCTIONS = (
    "一列填一位老師的一個科目，「班級」欄可以一次填多個班。",
    "教師：參與教師的姓名（見「參與教師」工作表）。",
    "科目：科目名稱（見「科目」工作表）。",
    "班級：三位數代碼或完整班名，可混用：",
    "  301 = 三年級第 1 個班；301-309 = 三年級第 1 到第 9 個班；",
    "  多個班用逗號或頓號分隔，例如「301,303、三年五班」。",
    "  每個班的代碼見「班級代碼」工作表。",
    "例：陳老師｜自然科學｜301-309",
    "上傳後會先顯示預覽，沒有錯誤才能確認匯入；已指定其他老師的班會被覆蓋（預覽會標出）。",
)


@dataclass(frozen=True)
class TemplateData:
    teacher_names: list[str]
    subject_names: list[str]
    classes: list[tuple[str, str]]  # (代碼 or "", 班名)


def _write_sheet(sheet: Worksheet, header: tuple[str, ...], rows: list[tuple[str, ...]]) -> None:
    sheet.append(list(header))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append(list(row))
    for column in "ABC"[: len(header)]:
        sheet.column_dimensions[column].width = 18


def build_template_bytes(data: TemplateData) -> bytes:
    workbook = Workbook()
    main = workbook.active
    assert main is not None
    main.title = SHEET_NAME
    _write_sheet(main, HEADERS, [])
    main.column_dimensions["C"].width = 30

    instructions = workbook.create_sheet("說明")
    for line in INSTRUCTIONS:
        instructions.append([line])
    instructions.column_dimensions["A"].width = 90

    _write_sheet(workbook.create_sheet("參與教師"), ("教師",), [(n,) for n in data.teacher_names])
    _write_sheet(workbook.create_sheet("科目"), ("科目",), [(n,) for n in data.subject_names])
    _write_sheet(workbook.create_sheet("班級代碼"), ("代碼", "班級"), data.classes)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _class_order(class_: Class) -> tuple[int, int, str]:
    code = class_code(class_)
    return (class_.grade.level, code.number if code is not None else _NO_CODE_ORDER, class_.name)


_NO_CODE_ORDER = 999  # classes without a code go after their grade's coded ones


def assignment_import_template(
    db: Session, schedule_version_id: int, *, school_id: int
) -> bytes | None:
    """The template filled with the record's own lists; None when the
    record isn't the school's (the router's 404)."""
    if get_in_school(db, ScheduleVersion, schedule_version_id, school_id) is None:
        return None
    record = load_record_data(db, schedule_version_id, school_id)
    teacher_names = [
        teacher.name
        for teachers in record.teachers_by_name.values()
        for teacher in teachers
        if teacher.is_active and not teacher.has_left
    ]
    subject_ids = {subject_id for _, subject_id in record.requirements}
    subject_names = [
        subject.name
        for subject in record.subjects_by_name.values()
        if subject.id in subject_ids
    ]
    classes = sorted(
        {class_ for found in record.classes_by_name.values() for class_ in found},
        key=_class_order,
    )
    class_rows = [
        (code.text if (code := class_code(class_)) is not None else "", class_.name)
        for class_ in classes
    ]
    return build_template_bytes(
        TemplateData(
            teacher_names=list(dict.fromkeys(teacher_names)),
            subject_names=subject_names,
            classes=class_rows,
        )
    )
