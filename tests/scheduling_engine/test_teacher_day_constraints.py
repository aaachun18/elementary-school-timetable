"""Tests for the teacher-day soft constraints S11-S13,
scheduling_engine/algorithms/preferred_periods.py:

- S11 teachers who are no 導師 (鐘點教師 too): no gaps inside a day;
- S12 teachers who are no 鐘點教師 (導師 too): at most 5 periods a day, and
  the fullest and emptiest teaching days at most 2 apart;
- S13 鐘點教師: as few days as possible.

Pure Python, no database."""

from dataclasses import replace

import pytest

from scheduling_engine.algorithms.blocks import block_constraints
from scheduling_engine.algorithms.preferred_periods import (
    TeacherDayPenalty,
    TeacherDayRules,
    optimize_preferred_periods,
    teacher_day_penalties,
    teacher_day_penalty,
    teaching_slot_positions,
)
from scheduling_engine.algorithms.resources import SchedulingResources, build_real_time_constraints
from scheduling_engine.models.domain import (
    CombinedLesson,
    LessonAssignment,
    TimeSlotInfo,
    TimeSlotPosition,
)

# Periods 0 (早自習) and 5 (午休) are not teaching periods: 第 1–4 節 are
# periods 1–4, 第 5–7 節 are periods 6–8.
PERIODS = range(9)
NON_TEACHING = (0, 5)
MONDAY, TUESDAY = 1, 2
TEACHER = 7
OTHER_TEACHER = 8
NO_RULES = TeacherDayRules()


def _slot_id(weekday: int, period: int) -> int:
    return weekday * 10 + period


def _resources(weekdays: tuple[int, ...] = (MONDAY,), **overrides: object) -> SchedulingResources:
    positions = [TimeSlotPosition(_slot_id(day, period), day, period) for day in weekdays for period in PERIODS]
    base: dict[str, object] = dict(
        time_slot_ids=[position.time_slot_id for position in positions],
        teacher_ids=[TEACHER, OTHER_TEACHER],
        teacher_unavailability=[],
        required_teacher_rules=[],
        required_room_rules=[],
        time_slots=[
            TimeSlotInfo(position.time_slot_id, is_teaching_period=position.period not in NON_TEACHING)
            for position in positions
        ],
        active_statuses=[],
        requirement_periods=[],
        teacher_workload_limits=[],
        time_slot_positions=positions,
    )
    base.update(overrides)
    return SchedulingResources(**base)  # type: ignore[arg-type]


def _lesson(
    lesson_id: int, class_id: int, teacher_id: int, slot: int
) -> tuple[LessonAssignment, LessonAssignment]:
    """(the pending lesson the search got, its placed assignment). Each
    lesson is its own requirement and subject, so S8-S10 and the spread
    guard stay out of the way."""
    pending = LessonAssignment(
        lesson_id=lesson_id,
        class_subject_requirement_id=lesson_id * 100,
        class_id=class_id,
        subject_id=50 + lesson_id,
        teacher_id=None,
        time_slot_id=None,
        room_id=None,
    )
    return pending, replace(pending, teacher_id=teacher_id, time_slot_id=slot)


def _split(
    lessons: list[tuple[LessonAssignment, LessonAssignment]],
) -> tuple[list[LessonAssignment], list[LessonAssignment]]:
    return [pending for pending, _ in lessons], [placed for _, placed in lessons]


def _assert_legal(assignments: list[LessonAssignment], resources: SchedulingResources) -> None:
    for constraint in [
        *build_real_time_constraints(resources, include_teacher_workload=True),
        *block_constraints(resources),
    ]:
        assert constraint.validate(assignments), constraint.explain_violations(assignments)


def _penalty(
    teacher_id: int, slots: list[int], rules: TeacherDayRules = NO_RULES, weekdays: tuple[int, ...] = (MONDAY,)
) -> TeacherDayPenalty:
    return teacher_day_penalty(teacher_id, slots, rules, teaching_slot_positions(_resources(weekdays)))


def _days_of(assignments: list[LessonAssignment], teacher_id: int) -> list[int]:
    """How many periods the teacher has on each weekday that has any."""
    counts: dict[int, int] = {}
    for assignment in assignments:
        if assignment.teacher_id == teacher_id and assignment.time_slot_id is not None:
            day = assignment.time_slot_id // 10
            counts[day] = counts.get(day, 0) + 1
    return sorted(counts.values(), reverse=True)


# --- the penalty of one teacher ---


def test_a_gap_inside_the_day_costs_one_per_period() -> None:
    # 第 1 節 and 第 4 節: 第 2、3 節 are gaps.
    assert _penalty(TEACHER, [_slot_id(MONDAY, 1), _slot_id(MONDAY, 4)]).gap_periods == 2


def test_lunch_is_no_gap() -> None:
    # 第 4 節 (period 4) and 第 5 節 (period 6) with 午休 (period 5) between.
    assert _penalty(TEACHER, [_slot_id(MONDAY, 4), _slot_id(MONDAY, 6)]).gap_periods == 0


def test_a_homeroom_teacher_has_no_gap_rule() -> None:
    rules = TeacherDayRules(homeroom_teacher_ids=frozenset({TEACHER}))

    assert _penalty(TEACHER, [_slot_id(MONDAY, 1), _slot_id(MONDAY, 4)], rules).gap_periods == 0


def test_a_combined_lesson_taught_to_two_classes_is_one_period() -> None:
    # The same slot twice (a 合併節 the teacher teaches to two classes).
    slots = [_slot_id(MONDAY, period) for period in (1, 2, 3, 4, 6)] + [_slot_id(MONDAY, 1)]

    assert _penalty(TEACHER, slots).over_daily_limit_periods == 0


def test_more_than_five_periods_a_day_costs_one_per_period() -> None:
    six = [_slot_id(MONDAY, period) for period in (1, 2, 3, 4, 6, 7)]

    assert _penalty(TEACHER, six).over_daily_limit_periods == 1


@pytest.mark.parametrize(
    ("monday", "tuesday", "uneven"),
    [
        # The user's examples: 6 as 3+3 or 4+2, 8 as 4+4 -- all free.
        ((1, 2, 3), (1, 2, 3), 0),
        ((1, 2, 3, 4), (1, 2), 0),
        ((1, 2, 3, 4), (1, 2, 3, 4), 0),
        # 5+1 is 4 apart: 2 beyond the 2 allowed.
        ((1, 2, 3, 4, 6), (1,), 2),
    ],
)
def test_uneven_days_cost_what_they_differ_by_beyond_two(monday: tuple[int, ...], tuesday: tuple[int, ...], uneven: int) -> None:
    slots = [_slot_id(MONDAY, period) for period in monday] + [_slot_id(TUESDAY, period) for period in tuesday]

    penalty = _penalty(TEACHER, slots, weekdays=(MONDAY, TUESDAY))

    assert penalty.uneven_day_periods == uneven
    assert penalty.over_daily_limit_periods == 0


def test_three_days_of_8_periods_are_even_enough() -> None:
    # 8 as 3+3+2 (the user's example).
    slots = (
        [_slot_id(MONDAY, period) for period in (1, 2, 3)]
        + [_slot_id(TUESDAY, period) for period in (1, 2, 3)]
        + [_slot_id(3, period) for period in (1, 2)]
    )

    assert _penalty(TEACHER, slots, weekdays=(MONDAY, TUESDAY, 3)).total == 0


def test_all_on_one_day_costs_more_than_one_step_towards_two_days() -> None:
    """6 on one day must cost more than 5+1, which costs more than 4+2 --
    so moving one lesson at a time always gets better."""
    weekdays = (MONDAY, TUESDAY)
    one_day = _penalty(TEACHER, [_slot_id(MONDAY, p) for p in (1, 2, 3, 4, 6, 7)], weekdays=weekdays)
    five_one = _penalty(
        TEACHER, [_slot_id(MONDAY, p) for p in (1, 2, 3, 4, 6)] + [_slot_id(TUESDAY, 1)], weekdays=weekdays
    )
    four_two = _penalty(
        TEACHER, [_slot_id(MONDAY, p) for p in (1, 2, 3, 4)] + [_slot_id(TUESDAY, p) for p in (1, 2)], weekdays=weekdays
    )

    assert one_day.total > five_one.total > four_two.total == 0


def test_an_hourly_teacher_has_no_daily_limit_but_pays_for_each_extra_day() -> None:
    rules = TeacherDayRules(hourly_teacher_ids=frozenset({TEACHER}))
    weekdays = (MONDAY, TUESDAY)

    one_day = _penalty(TEACHER, [_slot_id(MONDAY, p) for p in (1, 2, 3, 4, 6, 7)], rules, weekdays)
    two_days = _penalty(TEACHER, [_slot_id(MONDAY, 1), _slot_id(TUESDAY, 1)], rules, weekdays)

    assert one_day == TeacherDayPenalty()
    assert two_days == TeacherDayPenalty(extra_hourly_days=1)


def test_an_hourly_teacher_still_has_the_gap_rule() -> None:
    rules = TeacherDayRules(hourly_teacher_ids=frozenset({TEACHER}))

    assert _penalty(TEACHER, [_slot_id(MONDAY, 1), _slot_id(MONDAY, 3)], rules).gap_periods == 1


# --- the optimizer ---


def test_a_gap_is_closed() -> None:
    """The teacher (no 導師) teaches 第 1 and 第 3 節; swapping their 第 3 節
    with the other teacher's 第 2 節 closes the gap."""
    pending, placed = _split(
        [
            _lesson(1, 1, TEACHER, _slot_id(MONDAY, 1)),
            _lesson(2, 1, OTHER_TEACHER, _slot_id(MONDAY, 2)),
            _lesson(3, 1, TEACHER, _slot_id(MONDAY, 3)),
        ]
    )
    resources = _resources()
    rules = TeacherDayRules(homeroom_teacher_ids=frozenset({OTHER_TEACHER}))

    result = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    assert teacher_day_penalties(placed, rules, resources).gap_periods == 1
    assert result.teacher_days.gap_periods == 0
    assert result.score_after > result.score_before
    _assert_legal(result.assignments, resources)


def test_a_teacher_with_all_lessons_on_one_day_is_spread() -> None:
    """One class, two days. The 專任 teacher teaches 6 periods, all on
    Monday; the other (a 導師, so no gap rule) teaches the class all of
    Tuesday. Swapping lessons between the days gets the teacher to at
    most 5 a day and at most 2 apart."""
    monday = [1, 2, 3, 4, 6, 7]
    tuesday = [1, 2, 3, 4, 6, 7]
    lessons = [
        _lesson(index + 1, 1, TEACHER, _slot_id(MONDAY, period)) for index, period in enumerate(monday)
    ] + [
        _lesson(index + 11, 1, OTHER_TEACHER, _slot_id(TUESDAY, period)) for index, period in enumerate(tuesday)
    ]
    pending, placed = _split(lessons)
    resources = _resources((MONDAY, TUESDAY))
    rules = TeacherDayRules(homeroom_teacher_ids=frozenset({OTHER_TEACHER}))

    result = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    days = _days_of(result.assignments, TEACHER)
    assert max(days) <= 5
    assert max(days) - min(days) <= 2
    assert result.teacher_days.over_daily_limit_periods == 0
    assert result.teacher_days.uneven_day_periods == 0
    _assert_legal(result.assignments, resources)


def test_an_hourly_teacher_is_gathered_into_fewer_days() -> None:
    """A 鐘點教師 with one lesson on Monday and one on Tuesday: swapping
    with the other teacher puts both on one day."""
    lessons = [
        _lesson(1, 1, TEACHER, _slot_id(MONDAY, 1)),
        _lesson(2, 1, OTHER_TEACHER, _slot_id(MONDAY, 2)),
        _lesson(3, 1, TEACHER, _slot_id(TUESDAY, 2)),
        _lesson(4, 1, OTHER_TEACHER, _slot_id(TUESDAY, 1)),
    ]
    pending, placed = _split(lessons)
    resources = _resources((MONDAY, TUESDAY))
    rules = TeacherDayRules(
        homeroom_teacher_ids=frozenset({OTHER_TEACHER}), hourly_teacher_ids=frozenset({TEACHER})
    )

    result = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    assert _days_of(result.assignments, TEACHER) == [2]
    assert result.teacher_days == TeacherDayPenalty()
    _assert_legal(result.assignments, resources)


def test_combined_lessons_never_move() -> None:
    """A 合併節's lessons stay where they are even when moving them would
    close a gap."""
    lessons = [
        _lesson(1, 1, TEACHER, _slot_id(MONDAY, 1)),
        _lesson(2, 1, OTHER_TEACHER, _slot_id(MONDAY, 2)),
        _lesson(3, 1, TEACHER, _slot_id(MONDAY, 3)),
        _lesson(4, 2, OTHER_TEACHER, _slot_id(MONDAY, 3)),
    ]
    pending, placed = _split(lessons)
    combined = CombinedLesson(
        key="1", member_lesson_ids=((3,), (4,)), room_id=None, teacher_ids=(TEACHER, OTHER_TEACHER)
    )
    resources = _resources(combined_lessons=[combined])
    rules = TeacherDayRules(homeroom_teacher_ids=frozenset({OTHER_TEACHER}))

    result = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    slot_of = {assignment.lesson_id: assignment.time_slot_id for assignment in result.assignments}
    assert slot_of[3] == slot_of[4] == _slot_id(MONDAY, 3)
    _assert_legal(result.assignments, resources)


def test_without_rules_teachers_days_are_left_alone() -> None:
    pending, placed = _split(
        [
            _lesson(1, 1, TEACHER, _slot_id(MONDAY, 1)),
            _lesson(2, 1, OTHER_TEACHER, _slot_id(MONDAY, 2)),
            _lesson(3, 1, TEACHER, _slot_id(MONDAY, 3)),
        ]
    )

    result = optimize_preferred_periods(placed, pending, _resources(), frozenset())

    assert result.assignments == placed
    assert result.teacher_days == TeacherDayPenalty()


def test_same_input_same_result() -> None:
    monday = [1, 2, 3, 4, 6, 7]
    lessons = [
        _lesson(index + 1, 1, TEACHER, _slot_id(MONDAY, period)) for index, period in enumerate(monday)
    ] + [
        _lesson(index + 11, 1, OTHER_TEACHER, _slot_id(TUESDAY, period)) for index, period in enumerate(monday)
    ]
    pending, placed = _split(lessons)
    resources = _resources((MONDAY, TUESDAY))
    rules = TeacherDayRules()

    first = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)
    second = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    assert first.assignments == second.assignments


def test_an_hourly_teacher_never_gathers_one_requirements_lessons() -> None:
    """The spread guard wins over S13: two lessons of ONE requirement on
    two days stay on two days, even for a 鐘點教師."""
    first, second = _lesson(1, 1, TEACHER, _slot_id(MONDAY, 1)), _lesson(2, 1, TEACHER, _slot_id(TUESDAY, 1))
    same_requirement = [
        (first[0], first[1]),
        (replace(second[0], class_subject_requirement_id=100), replace(second[1], class_subject_requirement_id=100)),
    ]
    pending, placed = _split(same_requirement)
    resources = _resources((MONDAY, TUESDAY))
    rules = TeacherDayRules(hourly_teacher_ids=frozenset({TEACHER}))

    result = optimize_preferred_periods(placed, pending, resources, frozenset(), teacher_day_rules=rules)

    assert _days_of(result.assignments, TEACHER) == [1, 1]
