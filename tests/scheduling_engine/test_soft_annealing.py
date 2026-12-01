"""Tests for the simulated annealing phase of the soft constraint step and
the local legality check it relies on
(scheduling_engine/algorithms/preferred_periods.py, 2026-11-30).

The timetables come from the real search (schedule_forward_checking) on a
small school: 4 classes over 5 days of 6 teaching periods, 導師 teaching
國語 and 數學 to their own class, subject teachers shared by every class,
體育 in one gym for one class at a time, 美術 as a 2-period block, and a
teacher unavailable on Monday morning. Pure Python, no database."""

import random
from dataclasses import replace

import pytest

from scheduling_engine.algorithms.blocks import block_constraints
from scheduling_engine.algorithms.forward_checking import schedule_forward_checking
from scheduling_engine.algorithms.preferred_periods import (
    SoftPreferences,
    TeacherDayRules,
    _Optimizer,
    _Scorer,
    avoided_time_slot_ids,
    last_time_slot_ids_by_class,
    optimize_preferred_periods,
    preferred_time_slot_ids,
    teacher_day_penalty,
    teaching_slot_positions,
)
from scheduling_engine.algorithms.resources import SchedulingResources, build_real_time_constraints
from scheduling_engine.models.domain import (
    HomeroomTeacher,
    LessonAssignment,
    LessonBlock,
    RequiredRoomRule,
    RequiredTeacherRule,
    RequirementPeriods,
    RoomCapacity,
    TeacherUnavailability,
    TimeSlotInfo,
    TimeSlotPosition,
)

WEEKDAYS = (1, 2, 3, 4, 5)
PERIODS = (1, 2, 3, 4, 5, 6)
CLASS_IDS = (1, 2, 3, 4)
CHINESE, MATH, PE, ART, ENGLISH, SCIENCE = 1, 2, 3, 4, 5, 6
# subject -> weekly periods per class.
WEEKLY_PERIODS = {CHINESE: 6, MATH: 5, PE: 3, ART: 2, ENGLISH: 3, SCIENCE: 4}
# Subject teachers shared by every class; 國語 and 數學 are the 導師's.
SUBJECT_TEACHER = {PE: 103, ART: 104, ENGLISH: 105, SCIENCE: 106}
GYM = 900


def _slot(weekday: int, period: int) -> int:
    return weekday * 10 + period


def _homeroom_teacher(class_id: int) -> int:
    return 10 + class_id


def _requirement(class_id: int, subject_id: int) -> int:
    return class_id * 100 + subject_id


def _school() -> tuple[list[LessonAssignment], SchedulingResources]:
    lessons: list[LessonAssignment] = []
    teacher_rules: list[RequiredTeacherRule] = []
    blocks: list[LessonBlock] = []
    for class_id in CLASS_IDS:
        for subject_id, periods in WEEKLY_PERIODS.items():
            requirement_id = _requirement(class_id, subject_id)
            teacher_id = SUBJECT_TEACHER.get(subject_id, _homeroom_teacher(class_id))
            teacher_rules.append(RequiredTeacherRule(requirement_id, teacher_id))
            lesson_ids = []
            for number in range(periods):
                lesson_id = requirement_id * 10 + number
                lesson_ids.append(lesson_id)
                lessons.append(
                    LessonAssignment(
                        lesson_id=lesson_id,
                        class_subject_requirement_id=requirement_id,
                        class_id=class_id,
                        subject_id=subject_id,
                        teacher_id=None,
                        time_slot_id=None,
                        room_id=None,
                    )
                )
            if subject_id == ART:
                blocks.append(LessonBlock(requirement_id, 1, tuple(lesson_ids)))
    slots = [_slot(day, period) for day in WEEKDAYS for period in PERIODS]
    resources = SchedulingResources(
        time_slot_ids=slots,
        teacher_ids=sorted({rule.required_teacher_id for rule in teacher_rules}),
        teacher_unavailability=[TeacherUnavailability(SUBJECT_TEACHER[ENGLISH], _slot(1, p)) for p in (1, 2)],
        required_teacher_rules=teacher_rules,
        required_room_rules=[
            RequiredRoomRule(_requirement(class_id, PE), GYM) for class_id in CLASS_IDS
        ],
        time_slots=[TimeSlotInfo(slot, is_teaching_period=True) for slot in slots],
        active_statuses=[],
        requirement_periods=[
            RequirementPeriods(_requirement(class_id, subject_id), periods)
            for class_id in CLASS_IDS
            for subject_id, periods in WEEKLY_PERIODS.items()
        ],
        teacher_workload_limits=[],
        time_slot_positions=[
            TimeSlotPosition(_slot(day, period), day, period) for day in WEEKDAYS for period in PERIODS
        ],
        room_capacities=[RoomCapacity(GYM, 1)],
        lesson_blocks=blocks,
        homeroom_teachers=[HomeroomTeacher(_homeroom_teacher(c), c) for c in CLASS_IDS],
    )
    return lessons, resources


RULES = TeacherDayRules(homeroom_teacher_ids=frozenset(_homeroom_teacher(c) for c in CLASS_IDS))


@pytest.fixture(scope="module")
def school() -> tuple[list[LessonAssignment], SchedulingResources, list[LessonAssignment]]:
    lessons, resources = _school()
    search = schedule_forward_checking(lessons, resources, seed=0, timeout_seconds=60)
    assert search.success and search.state is not None
    return lessons, resources, list(search.state.assignments)


def _optimize(school, **options: object):
    lessons, resources, placed = school
    return optimize_preferred_periods(
        placed,
        lessons,
        resources,
        frozenset({CHINESE, MATH}),
        avoided_subject_ids=frozenset({PE}),
        activity_subject_ids=frozenset({PE, ART}),
        teacher_day_rules=RULES,
        timeout_seconds=120,
        **options,  # type: ignore[arg-type]
    )


def _assert_legal(assignments: list[LessonAssignment], resources: SchedulingResources) -> None:
    for constraint in [
        *build_real_time_constraints(resources, include_teacher_workload=True),
        *block_constraints(resources),
    ]:
        assert constraint.explain_violations(assignments) == []


def test_annealing_beats_hill_climbing_alone(school) -> None:
    """Regression (2026-11-30): hill climbing alone stops in a dead end;
    annealing from there finds a better timetable."""
    climbing_only = _optimize(school, annealing_moves=0)
    annealed = _optimize(school, seed=0)

    assert climbing_only.annealing_moves == 0
    assert annealed.annealing_moves > 0
    assert annealed.score_after > climbing_only.score_after
    _assert_legal(annealed.assignments, school[1])


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_annealing_is_never_worse_than_hill_climbing(school, seed: int) -> None:
    climbing_only = _optimize(school, annealing_moves=0)
    annealed = _optimize(school, seed=seed)

    assert annealed.score_after >= climbing_only.score_after
    _assert_legal(annealed.assignments, school[1])


def test_same_seed_same_timetable(school) -> None:
    first = _optimize(school, seed=7)
    second = _optimize(school, seed=7)

    assert first.assignments == second.assignments
    assert first.score_after == second.score_after


def test_only_time_slots_change(school) -> None:
    _, _, placed = school
    result = _optimize(school, seed=0)

    before = {a.lesson_id: (a.teacher_id, a.room_id, a.class_id) for a in placed}
    after = {a.lesson_id: (a.teacher_id, a.room_id, a.class_id) for a in result.assignments}
    assert after == before


def test_local_checks_agree_with_the_whole_timetable(school) -> None:
    """A step is judged on the lessons sharing a class, teacher, room or
    requirement with what it moves (_neighbourhood()); that must give the
    same answer as checking the whole timetable after the step."""
    lessons, resources, placed = school
    scorer = _Scorer(
        SoftPreferences(frozenset({MATH})),
        preferred_time_slot_ids(resources),
        avoided_time_slot_ids(resources),
        last_time_slot_ids_by_class(set(CLASS_IDS), resources),
    )
    optimizer = _Optimizer(placed, lessons, resources, scorer, 10**9, 120, RULES)
    constraints = [
        *build_real_time_constraints(resources, include_teacher_workload=True),
        *block_constraints(resources),
    ]
    rng = random.Random(0)
    legal_seen = illegal_seen = 0
    for _ in range(600):
        unit = optimizer.movable_units[rng.randrange(len(optimizer.movable_units))]
        places = optimizer.windows(len(unit))
        changes = optimizer.step_for(unit, places[rng.randrange(len(places))])
        if changes is None or not optimizer.keeps_spread(changes):
            continue
        after = [
            replace(a, time_slot_id=changes.get(a.lesson_id, a.time_slot_id))
            for a in optimizer.placed.values()
        ]
        whole = all(constraint.validate(after) for constraint in constraints)
        assert optimizer.is_legal(changes) == whole, changes
        # The teacher-day penalty recounted only on the days the step
        # touches equals the whole week counted afresh.
        positions = teaching_slot_positions(resources)
        for teacher_id in optimizer.teachers_of(changes):
            slots_after = [a.time_slot_id for a in after if a.teacher_id == teacher_id]
            expected = teacher_day_penalty(teacher_id, slots_after, RULES, positions)
            assert optimizer.teacher_penalty(teacher_id, changes) == expected, (teacher_id, changes)
        if whole:
            legal_seen += 1
            optimizer.apply(changes)  # walk on, so later steps start elsewhere
        else:
            illegal_seen += 1
    # Both answers actually came up.
    assert legal_seen > 0 and illegal_seen > 0
