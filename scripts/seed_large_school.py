"""Seed 大型國小 from docs/國教署人力資源網配課表.xls (115 學年度第 1 學期).

Creates, in the dev database (DATABASE_URL), the school 大型國小 the same
way scripts/seed_beihu.py builds 北湖國小 (calling app.services.*, so the
same validation as the API):

- the school (grades, time slots), a 教學組長 and every teacher of the
  配課表, each with an account (fake example.com emails, password
  PASSWORD);
- the 配課表's subjects instead of the ten default ones, and each grade's
  weekly periods of them (學校資料 > 科目需求);
- 41 classes (一年一班 ... 六年八班, 23 / 29 / 32 periods a week, which
  fill each grade's default open slots exactly);
- one 排課紀錄 (尚未排課): every teacher takes part (0 to their own load
  a week), the 導師 of each class (the teacher of its 國語文), default open
  slots per grade, the requirements synced from the school's 科目需求 and
  given the teacher the 配課表 names, and the lessons generated.

The data comes from scripts/large_school_assignments.csv (年級, 班, 科目,
每週節數, 教師), converted once from the .xls so this script needs no .xls
reader. How the .xls was mapped (decided with the user, 2026-11-30):

- The 8 classes with an empty 年級 are 六年級 (their subjects and periods
  are those of a 高年級 class).
- 7 classes (五年八班, 六年二/三/五/六/七/八班) had no teacher for their
  導師 subjects (國語文、數學、綜合活動、健康 and some 彈性 subjects, 116
  periods): each got a made-up 導師 with a masked name in the same format
  (林○安 ...), who teaches those subjects.
- 子科目 is the subject, since one class subject has one teacher (H15):
  健康與體育(健)/(體) -> 健康 / 體育, 藝術(美)/(音) -> 視覺藝術 / 音樂,
  生活課程(導)/(科) stay two subjects, 閩南語文閩南語 -> 本土語文／臺灣手語.
- 五年八班's 新住民語文越南 has no periods in the .xls and is left out.
- One teacher's surname could not be read from the .xls (a rare
  character); the name is □○姿 -- rename it in the UI.
- Lesson patterns, rooms and unavailable slots are left to the 教學組長
  (set in the wizard).

Accounts are created with mail turned off (SMTP_HOST is cleared), so no
mail is sent to the fake addresses. It refuses to run twice: if 大型國小
already exists it stops.

Usage:
    python scripts/seed_large_school.py          # seed
    python scripts/seed_large_school.py --run    # seed, then run the scheduler
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# Never mail the fake example.com addresses, whatever .env says. Set
# before app.config reads the settings (environment beats .env).
os.environ["SMTP_HOST"] = ""

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database import get_session_local  # noqa: E402
from app.models.school import School  # noqa: E402
from app.models.teacher import Teacher  # noqa: E402
from app.models.user import ADMIN, User  # noqa: E402
from app.schemas.academic_year import AcademicYearCreate  # noqa: E402
from app.schemas.class_ import ClassCreate  # noqa: E402
from app.schemas.class_subject_requirement import ClassSubjectRequirementUpdate  # noqa: E402
from app.schemas.grade_subject_requirement import GradeSubjectRequirementCreate  # noqa: E402
from app.schemas.schedule_version import ScheduleVersionCreate  # noqa: E402
from app.schemas.school import SchoolCreate  # noqa: E402
from app.schemas.semester import SemesterCreate  # noqa: E402
from app.schemas.semester_settings import SemesterTeacherEntry, SemesterTeachersUpdate  # noqa: E402
from app.schemas.subject import SubjectCreate  # noqa: E402
from app.schemas.user import AccountCreate  # noqa: E402
from app.services import academic_year as academic_year_service  # noqa: E402
from app.services import class_ as class_service  # noqa: E402
from app.services import class_subject_requirement as requirement_service  # noqa: E402
from app.services import grade as grade_service  # noqa: E402
from app.services import grade_subject_requirement as grade_requirement_service  # noqa: E402
from app.services import profile as profile_service  # noqa: E402
from app.services import schedule_version as schedule_version_service  # noqa: E402
from app.services import scheduler as scheduler_service  # noqa: E402
from app.services import semester as semester_service  # noqa: E402
from app.services import semester_settings as settings_service  # noqa: E402
from app.services import school as school_service  # noqa: E402
from app.services import subject as subject_service  # noqa: E402
from app.services import user as user_service  # noqa: E402
from app.services.school_structure import ClassNameStyle, SchoolType, class_name_options  # noqa: E402

SCHOOL_NAME = "大型國小"
DATA_FILE = Path(__file__).resolve().parent / "large_school_assignments.csv"
PASSWORD = "demo-pass-123"
COORDINATOR_EMAIL = "coordinator@large.example.com"
COORDINATOR_NAME = "大型國小組長"
TEACHER_EMAIL_DOMAIN = "large.example.com"
ACADEMIC_YEAR = 115
SEMESTER_NUMBER = 1
MIN_WEEKLY_PERIODS = 0
# A class's 導師 is the teacher of this subject (the 國小 導師 default,
# services/homeroom.py, looks for it too).
HOMEROOM_SUBJECT = "國語文"


@dataclass(frozen=True)
class Row:
    level: int
    class_number: int  # 1 -> 一年一班 (ClassNameStyle.NUMBER)
    subject: str
    weekly_periods: int
    teacher: str


def read_rows(path: Path = DATA_FILE) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as file:
        return [
            Row(
                level=int(record["年級"]),
                class_number=int(record["班"]),
                subject=record["科目"],
                weekly_periods=int(record["每週節數"]),
                teacher=record["教師"],
            )
            for record in csv.DictReader(file)
        ]


def grade_periods(rows: list[Row]) -> dict[int, dict[str, int]]:
    """Grade level -> subject -> weekly periods. Every class of a grade must
    have the same subjects and periods (科目需求 is set per grade)."""
    by_class: dict[tuple[int, int], dict[str, int]] = {}
    for row in rows:
        by_class.setdefault((row.level, row.class_number), {})[row.subject] = row.weekly_periods
    result: dict[int, dict[str, int]] = {}
    for (level, class_number), periods in by_class.items():
        expected = result.setdefault(level, periods)
        if periods != expected:
            raise SystemExit(f"{level} 年級第 {class_number} 班的科目節數和同年級其他班不同。")
    return result


def teacher_names(rows: list[Row]) -> list[str]:
    """Every teacher, in order of first appearance."""
    return list(dict.fromkeys(row.teacher for row in rows))


def _set_password(db: Session, user_id: int) -> None:
    user = db.get(User, user_id)
    assert user is not None
    user.hashed_password = hash_password(PASSWORD)
    db.commit()


def _accounts(db: Session, school_id: int, names: list[str]) -> dict[str, Teacher]:
    admin = db.scalars(select(User).where(User.role == ADMIN)).first()
    if admin is None:
        raise SystemExit("資料庫沒有系統管理員，請先執行 scripts/seed_test_data.py 或建立管理員。")
    created = user_service.create_account(
        db, AccountCreate(email=COORDINATOR_EMAIL, school_id=school_id), admin
    )
    _set_password(db, created.user.id)
    coordinator = db.get(User, created.user.id)
    assert coordinator is not None
    profile_service.update_name(db, coordinator, COORDINATOR_NAME)

    teachers: dict[str, Teacher] = {}
    for index, name in enumerate(names, start=1):
        created = user_service.create_account(
            db,
            AccountCreate(email=f"t{index:02d}@{TEACHER_EMAIL_DOMAIN}", teacher_name=name),
            coordinator,
        )
        _set_password(db, created.user.id)
        teacher = user_service.current_teacher_of(db, created.user.id)
        assert teacher is not None
        teachers[name] = teacher
    print(
        f"教學組長：{COORDINATOR_EMAIL} / {PASSWORD}；一般老師："
        f"t01@{TEACHER_EMAIL_DOMAIN}-t{len(teachers):02d}@{TEACHER_EMAIL_DOMAIN} / {PASSWORD}"
    )
    return teachers


def _replace_subjects(db: Session, school_id: int, subject_names: list[str]) -> dict[str, int]:
    """The school's subjects and 科目需求 become the 配課表's: the default
    ones a new 國小 comes with are removed (nothing uses them yet). Returns
    subject name -> id."""
    for requirement in grade_requirement_service.get_grade_subject_requirements(
        db, school_id=school_id, include_inactive=True
    ):
        grade_requirement_service.delete_grade_subject_requirement(db, requirement.id, school_id=school_id)
    for subject in subject_service.get_subjects(db, limit=1000, school_id=school_id):
        subject_service.delete_subject(db, subject.id, school_id=school_id)
    return {
        name: subject_service.create_subject(db, SubjectCreate(name=name), school_id=school_id).id
        for name in subject_names
    }


def seed(db: Session, *, run: bool) -> None:
    if db.scalars(select(School).where(School.name == SCHOOL_NAME)).first() is not None:
        raise SystemExit(f"「{SCHOOL_NAME}」已經存在，不重複建立。")

    rows = read_rows()
    periods_of_grade = grade_periods(rows)

    school = school_service.create_school(
        db, SchoolCreate(name=SCHOOL_NAME, school_type=SchoolType.ELEMENTARY)
    )
    school_id = school.id
    teachers = _accounts(db, school_id, teacher_names(rows))
    subject_ids = _replace_subjects(db, school_id, list(dict.fromkeys(row.subject for row in rows)))

    grades = {grade.level: grade for grade in grade_service.get_grades(db, school_id=school_id)}
    for level, periods in periods_of_grade.items():
        for subject_name, weekly_periods in periods.items():
            grade_requirement_service.create_grade_subject_requirement(
                db,
                GradeSubjectRequirementCreate(
                    grade_id=grades[level].id, subject_id=subject_ids[subject_name], weekly_periods=weekly_periods
                ),
                school_id=school_id,
            )

    year = academic_year_service.create_academic_year(
        db, AcademicYearCreate(year=ACADEMIC_YEAR), school_id=school_id
    )
    semester = semester_service.create_semester(
        db, SemesterCreate(academic_year_id=year.id, number=SEMESTER_NUMBER), school_id=school_id
    )
    class_keys = sorted({(row.level, row.class_number) for row in rows})
    classes = {
        (level, number): class_service.create_class(
            db,
            ClassCreate(
                grade_id=grades[level].id,
                name_style=ClassNameStyle.NUMBER,
                name=class_name_options(level, ClassNameStyle.NUMBER)[number - 1],
            ),
            school_id=school_id,
        )
        for level, number in class_keys
    }
    key_of_class = {class_.id: key for key, class_ in classes.items()}

    record = schedule_version_service.create_schedule_version(
        db, ScheduleVersionCreate(semester_id=semester.id), school_id=school_id
    )
    for grade in grades.values():
        defaults = settings_service.default_grade_time_slots(db, grade.id, school_id=school_id)
        assert defaults is not None
        settings_service.replace_grade_time_slots(db, record.id, grade.id, defaults, school_id=school_id)

    loads: Counter[str] = Counter()
    for row in rows:
        loads[row.teacher] += row.weekly_periods
    homeroom_class_of = {
        row.teacher: classes[(row.level, row.class_number)].id for row in rows if row.subject == HOMEROOM_SUBJECT
    }
    settings_service.replace_semester_teachers(
        db,
        record.id,
        SemesterTeachersUpdate(
            teachers=[
                SemesterTeacherEntry(
                    teacher_id=teacher.id,
                    min_weekly_periods=MIN_WEEKLY_PERIODS,
                    max_weekly_periods=loads[name],
                    homeroom_class_id=homeroom_class_of.get(name),
                )
                for name, teacher in teachers.items()
            ]
        ),
        school_id=school_id,
    )

    requirement_service.sync_version_requirements(db, record.id, school_id=school_id)
    subject_name_of = {subject_id: name for name, subject_id in subject_ids.items()}
    teacher_of = {(row.level, row.class_number, row.subject): teachers[row.teacher] for row in rows}
    lesson_count = 0
    for requirement in requirement_service.get_class_subject_requirements(
        db, limit=10000, school_id=school_id, schedule_version_id=record.id
    ):
        level, number = key_of_class[requirement.class_id]
        teacher = teacher_of[(level, number, subject_name_of[requirement.subject_id])]
        requirement_service.update_class_subject_requirement(
            db,
            requirement.id,
            ClassSubjectRequirementUpdate(lesson_pattern=None, required_teacher_id=teacher.id, required_room_id=None),
            school_id=school_id,
        )
        lesson_count += requirement.weekly_periods

    schedule_version_service.generate_lessons(db, record.id)
    print(
        f"{SCHOOL_NAME}：{ACADEMIC_YEAR} 學年度第 {SEMESTER_NUMBER} 學期，"
        f"{len(classes)} 個班級、{len(teachers)} 位老師、{len(subject_ids)} 個科目、"
        f"{lesson_count} 堂課，排課紀錄編號 {record.version_number}（尚未排課）已建立。"
    )

    if run:
        started = time.monotonic()
        outcome = scheduler_service.run_scheduler(db, record.id)
        elapsed = time.monotonic() - started
        assert outcome is not None
        if outcome.search_result is not None and outcome.search_result.success:
            print(f"自動排課成功（{elapsed:.1f} 秒），可以用教學組長帳號到「排課紀錄」查看。")
        else:
            print(f"自動排課沒有成功（{elapsed:.1f} 秒），請用教學組長帳號到「排課紀錄」檢視排課設定。")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="store_true", help="seed, then run the scheduler")
    args = parser.parse_args()

    session = get_session_local()()
    try:
        seed(session, run=args.run)
    finally:
        session.close()


if __name__ == "__main__":
    main()
