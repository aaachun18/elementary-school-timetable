"""匯入任課分配 -- the preview of an uploaded .xlsx against one 排課紀錄.

Every row (教師 | 科目 | 班級) is matched to the record's participating
teachers, the school's subjects and the record's classes, and from there
to the record's class subject requirements. Nothing is saved here: the
wizard shows the preview and, when no row has an error, sends `items` to
PATCH /class-subject-requirements/required-teachers, which checks every
item again and saves them in one transaction.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.class_subject_requirement import ClassSubjectRequirement
from app.models.grade_class import Class
from app.models.schedule_version import ScheduleVersion
from app.models.semester_teacher import SemesterTeacher
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.schemas.assignment_import import (
    AssignmentImportPreview,
    AssignmentImportRow,
    AssignmentOverwrite,
)
from app.schemas.class_subject_requirement import RequiredTeacherItem
from app.services.assignment_import.parsing import (
    ClassCode,
    ClassExpressionError,
    ClassName,
    ClassRef,
    RawRow,
    parse_class_expression,
    read_rows,
)
from app.services.class_subject_requirement import not_participating_message
from app.services.schedule_version import raise_if_settings_locked
from app.services.school_scope import get_in_school, in_school
from app.services.school_structure import (
    ClassNameStyle,
    class_name_options,
    displayed_year,
)


def class_code(class_: Class) -> ClassCode | None:
    """三年一班 / 三年甲班 -> 301: the displayed year and the class's
    position in its grade's name list. None for a name outside the list."""
    options = class_name_options(class_.grade.level, ClassNameStyle(class_.name_style))
    if class_.name not in options:
        return None
    return ClassCode(displayed_year(class_.grade.level), options.index(class_.name) + 1)


@dataclass
class RecordData:
    """What a row is matched against, loaded once per file."""

    # Participating teachers by name (a list: names may repeat).
    teachers_by_name: dict[str, list[Teacher]]
    # Every teacher name of the school, to tell 「不是參與教師」 from 「找不到」.
    school_teacher_names: set[str]
    subjects_by_name: dict[str, Subject]
    # The record's classes (those with a requirement in it).
    classes_by_code: dict[ClassCode, list[Class]]
    classes_by_name: dict[str, list[Class]]
    requirements: dict[tuple[int, int], ClassSubjectRequirement]
    teacher_names: dict[int, str]


def load_record_data(db: Session, schedule_version_id: int, school_id: int) -> RecordData:
    requirements = list(
        db.scalars(
            select(ClassSubjectRequirement)
            .where(ClassSubjectRequirement.schedule_version_id == schedule_version_id)
            .options(joinedload(ClassSubjectRequirement.class_).joinedload(Class.grade))
            .order_by(ClassSubjectRequirement.id)
        ).unique()
    )
    participants = list(
        db.scalars(
            select(Teacher)
            .join(SemesterTeacher, SemesterTeacher.teacher_id == Teacher.id)
            .where(SemesterTeacher.schedule_version_id == schedule_version_id)
            .order_by(SemesterTeacher.id)
        )
    )
    school_teachers = list(db.scalars(select(Teacher).where(in_school(Teacher, school_id))))
    subjects = db.scalars(
        select(Subject).where(in_school(Subject, school_id)).order_by(Subject.id)
    )

    teachers_by_name: dict[str, list[Teacher]] = defaultdict(list)
    for teacher in participants:
        teachers_by_name[teacher.name].append(teacher)

    classes = {requirement.class_id: requirement.class_ for requirement in requirements}
    classes_by_code: dict[ClassCode, list[Class]] = defaultdict(list)
    classes_by_name: dict[str, list[Class]] = defaultdict(list)
    for class_ in classes.values():
        classes_by_name[class_.name].append(class_)
        code = class_code(class_)
        if code is not None:
            classes_by_code[code].append(class_)

    return RecordData(
        teachers_by_name=teachers_by_name,
        school_teacher_names={teacher.name for teacher in school_teachers},
        subjects_by_name={subject.name: subject for subject in subjects},
        classes_by_code=classes_by_code,
        classes_by_name=classes_by_name,
        requirements={
            (requirement.class_id, requirement.subject_id): requirement
            for requirement in requirements
        },
        teacher_names={teacher.id: teacher.name for teacher in school_teachers},
    )


# --- One row ---


@dataclass
class _Assignment:
    """Which teacher a requirement gets, and from which row."""

    teacher_id: int
    teacher_name: str
    row_number: int


@dataclass
class _RowCheck:
    messages: list[str] = field(default_factory=list)
    teacher: Teacher | None = None
    subject: Subject | None = None
    classes: list[Class] = field(default_factory=list)


def _check_teacher(data: RecordData, name: str, check: _RowCheck) -> None:
    if not name:
        check.messages.append("教師欄是空的")
        return
    candidates = data.teachers_by_name.get(name, [])
    if len(candidates) > 1:
        check.messages.append(f"有 {len(candidates)} 位參與教師都叫「{name}」，請改在畫面上個別指定")
    elif not candidates:
        if name in data.school_teacher_names:
            check.messages.append(not_participating_message(name))
        else:
            check.messages.append(f"找不到老師「{name}」")
    elif not candidates[0].is_active or candidates[0].has_left:
        check.messages.append(f"老師「{name}」已停用或離校")
    else:
        check.teacher = candidates[0]


def _check_subject(data: RecordData, name: str, check: _RowCheck) -> None:
    if not name:
        check.messages.append("科目欄是空的")
        return
    subject = data.subjects_by_name.get(name)
    if subject is None:
        check.messages.append(f"找不到科目「{name}」")
    else:
        check.subject = subject


def _resolve_class(data: RecordData, ref: ClassRef) -> tuple[Class | None, str | None]:
    """The class a reference names, or an error message."""
    if isinstance(ref, ClassCode):
        found = data.classes_by_code.get(ref, [])
        label = f"班級代碼 {ref.text}"
    else:
        assert isinstance(ref, ClassName)
        found = data.classes_by_name.get(ref.name, [])
        label = f"班級「{ref.name}」"
    if not found:
        return None, f"本排課紀錄沒有{label}"
    if len(found) > 1:
        names = "、".join(class_.name for class_ in found)
        return None, f"{label}對應到多個班（{names}），請改寫完整班名"
    return found[0], None


def _check_classes(data: RecordData, text: str, check: _RowCheck) -> None:
    try:
        refs = parse_class_expression(text)
    except ClassExpressionError as exc:
        check.messages.append(str(exc))
        return
    for ref in refs:
        class_, message = _resolve_class(data, ref)
        if message is not None:
            check.messages.append(message)
        elif class_ is not None and class_ not in check.classes:
            check.classes.append(class_)


def _preview_row(
    data: RecordData, row: RawRow, assigned: dict[int, _Assignment]
) -> AssignmentImportRow:
    """One row's result; its assignments go into `assigned` (requirement
    id -> assignment) only when the whole row is fine."""
    check = _RowCheck()
    _check_teacher(data, row.teacher, check)
    _check_subject(data, row.subject, check)
    _check_classes(data, row.classes, check)

    requirements: list[ClassSubjectRequirement] = []
    if check.subject is not None:
        for class_ in check.classes:
            requirement = data.requirements.get((class_.id, check.subject.id))
            if requirement is None:
                check.messages.append(f"{class_.name}沒有「{check.subject.name}」的科目需求")
            else:
                requirements.append(requirement)

    if check.teacher is not None:
        for requirement in requirements:
            earlier = assigned.get(requirement.id)
            if earlier is not None and earlier.teacher_id != check.teacher.id:
                check.messages.append(
                    f"{requirement.class_.name}的「{row.subject}」已在第 {earlier.row_number} 列"
                    f"指定給「{earlier.teacher_name}」"
                )

    result = AssignmentImportRow(
        row_number=row.row_number,
        teacher_name=row.teacher,
        subject_name=row.subject,
        classes_text=row.classes,
        status="error" if check.messages else "ok",
        messages=check.messages,
        class_names=[],
        overwrites=[],
    )
    if check.messages or check.teacher is None:
        return result

    teacher = check.teacher
    for requirement in requirements:
        result.class_names.append(requirement.class_.name)
        assigned.setdefault(
            requirement.id, _Assignment(teacher.id, teacher.name, row.row_number)
        )
        previous = requirement.required_teacher_id
        if previous is not None and previous != teacher.id:
            result.overwrites.append(
                AssignmentOverwrite(
                    class_name=requirement.class_.name,
                    previous_teacher_name=data.teacher_names.get(previous, ""),
                )
            )
    return result


# --- The file ---


def build_preview(data: RecordData, rows: list[RawRow]) -> AssignmentImportPreview:
    assigned: dict[int, _Assignment] = {}
    results = [_preview_row(data, row, assigned) for row in rows]
    error_count = sum(1 for result in results if result.status == "error")
    items = (
        []
        if error_count
        else [
            RequiredTeacherItem(id=requirement_id, required_teacher_id=assignment.teacher_id)
            for requirement_id, assignment in assigned.items()
        ]
    )
    return AssignmentImportPreview(
        rows=results,
        items=items,
        error_count=error_count,
        overwrite_count=sum(len(result.overwrites) for result in results),
    )


def preview_assignment_import(
    db: Session, schedule_version_id: int, file_bytes: bytes, *, school_id: int
) -> AssignmentImportPreview | None:
    """None when the record isn't the school's (the router's 404).
    SettingsLockedError (409) once the record is no longer 尚未排課;
    InvalidImportFileError (422) for a file that can't be read at all."""
    schedule_version = get_in_school(db, ScheduleVersion, schedule_version_id, school_id)
    if schedule_version is None:
        return None
    raise_if_settings_locked(schedule_version)
    rows = read_rows(file_bytes)
    return build_preview(load_record_data(db, schedule_version_id, school_id), rows)
