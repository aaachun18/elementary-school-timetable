from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from app.models.class_subject_requirement import ClassSubjectRequirement
from app.models.lesson import Lesson
from app.models.schedule_version import ScheduleVersion
from app.models.time_slot import TimeSlot
from app.services import scheduler as scheduler_service
from tests.api_helpers import create_enrolled_teacher
from tests.test_scheduler import (
    _create_class,
    _create_record,
    _create_requirement,
    _create_subject,
    _create_time_slot,
)

# Regression (2026-11-30): the scheduler's input was read without ORDER BY,
# so PostgreSQL returned rows in their physical order -- which changes
# whenever a row is updated (an UPDATE writes the row anew at the end). The
# search tries lessons and time slots in input order, so the same settings
# with the same seed could give a different timetable, or fail one time and
# succeed the next (AGENTS.md 14: same input + same seed -> same result).
# The input must come out in id order, whatever the physical order.
#
# On a few rows PostgreSQL reads lessons through an index, which happens to
# return them in id order and hides the bug; on a real school's data it
# reads the table itself, in physical order. _heap_order() makes the test
# database read the way a real one does.


@contextmanager
def _heap_order(db: Session) -> Iterator[None]:
    """Index and bitmap scans off for this session: every table is read
    sequentially, rows in physical order. (A bitmap scan would still find
    an updated row through its old index entry, where it was before.)"""
    settings = ("enable_indexscan", "enable_indexonlyscan", "enable_bitmapscan")
    for setting in settings:
        db.execute(text(f"SET {setting} = off"))
    try:
        yield
    finally:
        for setting in settings:
            db.execute(text(f"RESET {setting}"))


def _record_with_lessons(client: TestClient) -> int:
    record_id = _create_record(client, 13001)
    create_enrolled_teacher(client, record_id, "Teacher 13001")
    for level, name in ((1, "Subject A 13001"), (2, "Subject B 13001")):
        _create_requirement(client, record_id, _create_class(client, level=level), _create_subject(client, name), 2)
    for period in range(1, 5):
        _create_time_slot(client, weekday=1, period=period)
    response = client.post(f"/api/v1/schedule-versions/{record_id}/generate-lessons")
    assert response.json()["created_count"] == 4
    return record_id


def _input_ids(db: Session, record_id: int) -> tuple[list[int], list[int], list[int]]:
    """(lesson ids, requirement ids, time slot ids) in the order the
    scheduler is given them."""
    db.expire_all()
    version = db.get(ScheduleVersion, record_id)
    assert version is not None
    with _heap_order(db):
        lessons, resources = scheduler_service._build_lessons_and_resources(db, version)
        requirements = scheduler_service.load_version_requirements(db, record_id)
    return (
        [lesson.lesson_id for lesson in lessons],
        [requirement.id for requirement in requirements],
        resources.time_slot_ids,
    )


def _touch_first_rows(db: Session, record_id: int) -> None:
    """Rewrites the lowest-id lesson, requirement and time slot without
    changing them: PostgreSQL moves each to the end of its table."""
    lesson_ids, requirement_ids, slot_ids = _input_ids(db, record_id)
    db.execute(update(Lesson).where(Lesson.id == min(lesson_ids)).values(sequence_number=Lesson.sequence_number))
    db.execute(
        update(ClassSubjectRequirement)
        .where(ClassSubjectRequirement.id == min(requirement_ids))
        .values(weekly_periods=ClassSubjectRequirement.weekly_periods)
    )
    db.execute(update(TimeSlot).where(TimeSlot.id == min(slot_ids)).values(period=TimeSlot.period))
    db.commit()


def test_scheduler_input_is_in_id_order_whatever_the_physical_order(
    client: TestClient, db_session: Session
) -> None:
    record_id = _record_with_lessons(client)
    _touch_first_rows(db_session, record_id)

    lesson_ids, requirement_ids, slot_ids = _input_ids(db_session, record_id)

    assert lesson_ids == sorted(lesson_ids)
    assert requirement_ids == sorted(requirement_ids)
    assert slot_ids == sorted(slot_ids)


def test_same_seed_same_timetable_after_rows_are_rewritten(
    client: TestClient, db_session: Session
) -> None:
    record_id = _record_with_lessons(client)
    version = db_session.get(ScheduleVersion, record_id)
    assert version is not None

    def timetable() -> list[tuple[int, int | None, int | None]]:
        db_session.expire_all()
        with _heap_order(db_session):
            lessons, resources = scheduler_service._build_lessons_and_resources(db_session, version)
        result = scheduler_service.schedule_forward_checking(
            lessons, resources, seed=7, timeout_seconds=30, max_nodes=None
        )
        assert result.success and result.state is not None
        return sorted((a.lesson_id, a.time_slot_id, a.teacher_id) for a in result.state.assignments)

    before = timetable()
    _touch_first_rows(db_session, record_id)

    assert timetable() == before
