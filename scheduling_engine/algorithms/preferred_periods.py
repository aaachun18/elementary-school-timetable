"""Soft constraints, scored together after the search:

- S1 國語文、數學 in the first two teaching periods of the day (第 1–2 節):
  +1 for every such lesson there;
- S2 體育 not in 第 1、4、5 節 (each day's 1st, 4th and 5th teaching
  period -- 第 5 節 is the first one after 午休): -1 for every such lesson
  there;
- S3 (國小) the last period of a class's full days (a day it has lessons
  both before and after a non-teaching break such as 午休) holds an
  activity subject (活動性課程 -- the service decides which subjects those
  are): +1 for every such lesson there.

The teacher-day constraints (S4-S6) look at each teacher's own days
instead of one lesson at a time. They are on only when a TeacherDayRules is
given (the service always gives one); a teacher's "periods" on a day are the
distinct teaching time slots they teach in (a 合併節 they teach to several
classes at once is one period):

- S4 a teacher who is no 導師 (鐘點教師 too) has no gaps: -1 for every
  teaching period of a day between their first and last period that they
  don't teach. Non-teaching periods such as 午休 are not periods at all, so
  第 4 節 and 第 5 節 around 午休 have no gap between them.
- S5 a teacher who is no 鐘點教師 (導師 too) teaches at most
  DAILY_PERIOD_LIMIT (5) periods a day: -1 for every period beyond it; and
  spreads them evenly over the days they teach on: -1 for every period the
  most and the fewest periods of those days differ by beyond
  MAX_DAY_SPREAD (2) -- 6 as 3+3 or 4+2 costs nothing, 5+1 costs 2. A
  teacher needs at least ceil(periods / 5) days: fewer days count the
  missing ones as 0 periods (6 on one day costs 1 beyond 5 plus 4 for the
  spread 6+0, so 5).
- S6 a 鐘點教師 comes in on as few days as possible: -1 for every day they
  teach on beyond the first.

Runs only AFTER the search has produced a complete, legal timetable, and
only ever replaces it by another complete, legal one: every hard constraint
is satisfied first, then -- school-wide -- the total score is raised as far
as the method below gets it; higher is better. Every preference weighs the
same (one lesson, period or day: one point).

Method: hill climbing, then simulated annealing, then hill climbing again
(2026-11-30: hill climbing alone stopped in a dead end -- on a 41-class
school more time raised the score no further). Every phase takes the same
two kinds of step, applied to one scheduling unit (a single lesson, or a
whole lesson block -- algorithms/blocks.py):

- move: the unit goes to a target (one slot, or a window of consecutive
  slots for a block) that its class has free;
- swap: the class's lessons occupying that target trade places with the
  unit -- a single lesson for a single lesson, or one block for a block of
  the same size, or as many single lessons as the block is long.

Every unit keeps its teacher and room; only time slots change. A step's
gain is the score change of the lessons it moves plus the teacher-day score
change of every teacher teaching one of them (nothing else's score depends
on it). Any step taken keeps every real-time hard constraint (the same ones
the search checks: H1-H6, H8, H9, H11-H15 and the block rules) satisfied
for the whole timetable, and doesn't put more of a requirement's separate
(non-block) lessons on one day than it had at the start -- so the spread
across the week never gets worse. Legality is checked on the lessons
sharing a class, teacher, room or requirement with a moved lesson, which
decides it for the whole timetable; the finished timetable is checked whole
once more (a violation there is an engine bug, raised).

- Hill climbing: units are tried where they would score more themselves
  (S1-S3), and -- with TeacherDayRules -- every unit of a teacher whose days
  cost points anywhere they fit; a step is taken only when its gain is
  positive, until none is left.
- Simulated annealing: random steps (seeded), taken when legal and either
  no worse or -- with probability exp(gain / temperature), the temperature
  falling over the moves -- worse, so the timetable can leave the hill
  climbing's dead end. It ends on the best timetable it saw, never worse
  than where it started, and hill climbing runs once more from there.

Fixed lessons (a fixed time slot) and the lessons of a combined lesson
(共同排課, several classes at once) never move. The same input and seed
give the same result (as long as timeout_seconds doesn't cut the work
short); max_checks / timeout_seconds bound the work.

Pure: no database, no FastAPI (AGENTS.md section 4).
"""

import math
import random
import time
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from itertools import chain

from scheduling_engine.algorithms.blocks import (
    block_constraints,
    block_windows,
    build_units,
    teaching_runs,
)
from scheduling_engine.algorithms.resources import (
    SchedulingResources,
    allowed_time_slots_of_class,
    build_real_time_constraints,
)
from scheduling_engine.models.domain import LessonAssignment, joint_keys

# 第 1–2 節: how many of each day's first teaching periods are preferred.
PREFERRED_PERIODS_PER_DAY = 2
# S2: the teaching periods (1 = 第 1 節) 體育 should stay out of.
AVOIDED_TEACHING_PERIODS = (1, 4, 5)
# S5: the most periods a day a teacher who is no 鐘點教師 should teach, and
# how far apart their fullest and emptiest teaching days may be for free.
DAILY_PERIOD_LIMIT = 5
MAX_DAY_SPREAD = 2
# Legality checks (all phases together) and seconds the optimization may
# use at most.
DEFAULT_MAX_CHECKS = 500_000
DEFAULT_TIMEOUT_SECONDS = 15.0
# Simulated annealing: random steps tried per movable unit, and the
# temperature at the first and the last of them. At 1.0 a step costing one
# point is taken about 4 times in 10; at 0.05 practically never (2026-11-30:
# 1.0 scored higher than 2.0 on the 41-class school).
ANNEALING_MOVES_PER_UNIT = 100
ANNEALING_START_TEMPERATURE = 1.0
ANNEALING_END_TEMPERATURE = 0.05
# The share of the time left after the first hill climbing that annealing
# may use; the rest is the final hill climbing's.
ANNEALING_TIME_SHARE = 0.85


@dataclass(frozen=True)
class SoftPreferences:
    """Which subjects each soft constraint is about (see the module
    docstring). An empty set switches that preference off."""

    preferred_subject_ids: frozenset[int] = frozenset()
    avoided_subject_ids: frozenset[int] = frozenset()
    activity_subject_ids: frozenset[int] = frozenset()

    def all_subject_ids(self) -> frozenset[int]:
        return self.preferred_subject_ids | self.avoided_subject_ids | self.activity_subject_ids


@dataclass(frozen=True)
class TeacherDayRules:
    """Who the teacher-day constraints (S4-S6, module docstring) treat
    how: 導師 have no S4 (gaps), 鐘點教師 have S6 (few days) instead of
    S5 (5 a day, evenly spread). Every other teacher is a 專任 teacher who
    is no 導師: S4 and S5."""

    homeroom_teacher_ids: frozenset[int] = frozenset()
    hourly_teacher_ids: frozenset[int] = frozenset()


@dataclass(frozen=True)
class TeacherDayPenalty:
    """What one teacher's days (or every teacher's, added up) cost:
    - gap_periods: S4, untaught teaching periods inside a day;
    - over_daily_limit_periods: S5, periods beyond DAILY_PERIOD_LIMIT a day;
    - uneven_day_periods: S5, how far the fullest and the emptiest teaching
      days differ beyond MAX_DAY_SPREAD;
    - extra_hourly_days: S6, a 鐘點教師's teaching days beyond the first."""

    gap_periods: int = 0
    over_daily_limit_periods: int = 0
    uneven_day_periods: int = 0
    extra_hourly_days: int = 0

    @property
    def total(self) -> int:
        return (
            self.gap_periods
            + self.over_daily_limit_periods
            + self.uneven_day_periods
            + self.extra_hourly_days
        )

    def __add__(self, other: "TeacherDayPenalty") -> "TeacherDayPenalty":
        return TeacherDayPenalty(
            self.gap_periods + other.gap_periods,
            self.over_daily_limit_periods + other.over_daily_limit_periods,
            self.uneven_day_periods + other.uneven_day_periods,
            self.extra_hourly_days + other.extra_hourly_days,
        )


def teacher_day_penalty(
    teacher_id: int,
    slot_ids: Iterable[int | None],
    rules: TeacherDayRules,
    position_of_slot: dict[int, tuple[int, int]],
) -> TeacherDayPenalty:
    """S4-S6 for one teacher teaching in `slot_ids`. position_of_slot:
    teaching time slot -> (weekday, its index among that day's teaching
    periods); slots not in it (non-teaching, or unplaced) are ignored."""
    positions_by_day: dict[int, set[int]] = defaultdict(set)
    for slot_id in slot_ids:
        if slot_id is not None and slot_id in position_of_slot:
            day, index = position_of_slot[slot_id]
            positions_by_day[day].add(index)
    return penalty_of_teaching_days(teacher_id, positions_by_day.values(), rules)


def penalty_of_teaching_days(
    teacher_id: int, positions_by_day: Iterable[Collection[int]], rules: TeacherDayRules
) -> TeacherDayPenalty:
    """S4-S6 for one teacher from the periods they teach on each day they
    teach (each day: its teaching period indexes, no repeats; days without a
    period are left out)."""
    days = [indexes for indexes in positions_by_day if indexes]
    if not days:
        return TeacherDayPenalty()
    counts = [len(indexes) for indexes in days]

    gaps = 0
    if teacher_id not in rules.homeroom_teacher_ids:
        gaps = sum(
            max(indexes) - min(indexes) + 1 - len(indexes) for indexes in days
        )
    if teacher_id in rules.hourly_teacher_ids:
        return TeacherDayPenalty(gap_periods=gaps, extra_hourly_days=len(counts) - 1)
    # A teacher needs at least ceil(periods / limit) days; days missing from
    # that count as days of 0 periods for the spread. Otherwise 6 periods on
    # one day (cost 1) would beat 5+1 (cost 2) and one step at a time could
    # never reach 4+2 (cost 0).
    days_needed = -(-sum(counts) // DAILY_PERIOD_LIMIT)
    spread_counts = counts + [0] * max(0, days_needed - len(counts))
    return TeacherDayPenalty(
        gap_periods=gaps,
        over_daily_limit_periods=sum(max(0, count - DAILY_PERIOD_LIMIT) for count in counts),
        uneven_day_periods=max(0, max(spread_counts) - min(spread_counts) - MAX_DAY_SPREAD),
    )


def teaching_slot_positions(resources: SchedulingResources) -> dict[int, tuple[int, int]]:
    """Teaching time slot -> (weekday, its index among that day's teaching
    periods): consecutive indexes are consecutive teaching periods."""
    return {
        slot_id: (day, index)
        for day, day_slots in _teaching_slots_by_day(resources).items()
        for index, slot_id in enumerate(day_slots)
    }


def teacher_day_penalties(
    assignments: Iterable[LessonAssignment],
    rules: TeacherDayRules,
    resources: SchedulingResources,
) -> TeacherDayPenalty:
    """S4-S6 added up over every teacher of `assignments`."""
    slots_by_teacher: dict[int, list[int | None]] = defaultdict(list)
    for assignment in assignments:
        if assignment.teacher_id is not None:
            slots_by_teacher[assignment.teacher_id].append(assignment.time_slot_id)
    positions = teaching_slot_positions(resources)
    total = TeacherDayPenalty()
    for teacher_id in sorted(slots_by_teacher):
        total = total + teacher_day_penalty(teacher_id, slots_by_teacher[teacher_id], rules, positions)
    return total


@dataclass
class PreferredPeriodsResult:
    """The improved timetable (same lessons, teachers and rooms; only time
    slots may differ) and how it scores: the total soft score before and
    after, plus each preference on its own (after):
    - preferred_in_place / preferred_lesson_count: 國語文、數學 in 第 1–2 節;
    - avoided_in_place: 體育 lessons still in 第 1、4、5 節;
    - activity_in_last_periods / last_period_count: full days' last periods
      holding an activity subject, out of how many such periods there are;
    - teacher_days: what the teachers' days still cost (S4-S6; all zero
      without TeacherDayRules). score_before / score_after include it."""

    assignments: list[LessonAssignment]
    score_before: int
    score_after: int
    preferred_lesson_count: int
    steps_taken: int
    checks_used: int
    preferred_in_place: int = 0
    avoided_in_place: int = 0
    activity_in_last_periods: int = 0
    last_period_count: int = 0
    teacher_days: TeacherDayPenalty = field(default_factory=TeacherDayPenalty)
    # Simulated annealing: random steps tried, and how often one of them
    # led to a timetable better than any seen before.
    annealing_moves: int = 0
    annealing_improvements: int = 0


def _teaching_slots_by_day(resources: SchedulingResources) -> dict[int, list[int]]:
    """weekday -> its teaching time slots in period order. A slot without a
    TimeSlotInfo counts as teaching, as elsewhere."""
    teaching = {slot.time_slot_id: slot.is_teaching_period for slot in resources.time_slots}
    by_day: dict[int, list[tuple[int, int]]] = {}
    for position in resources.time_slot_positions:
        if teaching.get(position.time_slot_id, True):
            by_day.setdefault(position.weekday, []).append((position.period, position.time_slot_id))
    return {day: [slot_id for _, slot_id in sorted(slots)] for day, slots in by_day.items()}


def preferred_time_slot_ids(
    resources: SchedulingResources, per_day: int = PREFERRED_PERIODS_PER_DAY
) -> frozenset[int]:
    """Each weekday's first `per_day` teaching periods (第 1–2 節), whatever
    their raw period numbers (period 0 is usually 早自習, not teaching)."""
    return frozenset(
        slot_id
        for day_slots in _teaching_slots_by_day(resources).values()
        for slot_id in day_slots[:per_day]
    )


def avoided_time_slot_ids(
    resources: SchedulingResources, teaching_periods: tuple[int, ...] = AVOIDED_TEACHING_PERIODS
) -> frozenset[int]:
    """S2: each weekday's n-th teaching periods for n in `teaching_periods`
    (第 1、4、5 節), counted like 第 1–2 節 above."""
    return frozenset(
        day_slots[number - 1]
        for day_slots in _teaching_slots_by_day(resources).values()
        for number in teaching_periods
        if number <= len(day_slots)
    )


def last_time_slot_ids_by_class(
    class_ids: set[int], resources: SchedulingResources
) -> dict[int, frozenset[int]]:
    """S3: class -> the last teaching period of each of its full days. A
    full day is one whose teaching periods open to the class (H13) lie in
    more than one run of consecutive teaching periods -- lessons before and
    after 午休; its last period is the latest of them."""
    run_of = {
        slot_id: index for index, run in enumerate(teaching_runs(resources)) for slot_id in run
    }
    by_day = _teaching_slots_by_day(resources)
    result: dict[int, frozenset[int]] = {}
    for class_id in sorted(class_ids):
        allowed = allowed_time_slots_of_class(class_id, resources)
        last_slots: set[int] = set()
        for day_slots in by_day.values():
            open_slots = [slot_id for slot_id in day_slots if allowed is None or slot_id in allowed]
            if len({run_of.get(slot_id) for slot_id in open_slots}) > 1:
                last_slots.add(open_slots[-1])
        result[class_id] = frozenset(last_slots)
    return result


def preferred_period_score(
    assignments: list[LessonAssignment],
    preferred_subject_ids: frozenset[int],
    preferred_slot_ids: frozenset[int],
) -> int:
    return sum(
        1
        for assignment in assignments
        if assignment.subject_id in preferred_subject_ids
        and assignment.time_slot_id in preferred_slot_ids
    )


@dataclass(frozen=True)
class _Scorer:
    """One lesson's soft score in a time slot (see the module docstring)."""

    preferences: SoftPreferences
    preferred_slot_ids: frozenset[int]
    avoided_slot_ids: frozenset[int]
    last_slots_by_class: dict[int, frozenset[int]]

    def lesson_score(self, assignment: LessonAssignment, slot_id: int | None) -> int:
        subject_id = assignment.subject_id
        score = 0
        if subject_id in self.preferences.preferred_subject_ids and slot_id in self.preferred_slot_ids:
            score += 1
        if subject_id in self.preferences.avoided_subject_ids and slot_id in self.avoided_slot_ids:
            score -= 1
        if subject_id in self.preferences.activity_subject_ids and slot_id in self.last_slots_by_class.get(
            assignment.class_id, frozenset()
        ):
            score += 1
        return score

    def total(self, assignments: list[LessonAssignment]) -> int:
        return sum(self.lesson_score(assignment, assignment.time_slot_id) for assignment in assignments)


class _Optimizer:
    def __init__(
        self,
        assignments: list[LessonAssignment],
        pending_lessons: list[LessonAssignment],
        resources: SchedulingResources,
        scorer: _Scorer,
        max_checks: int,
        timeout_seconds: float,
        teacher_day_rules: TeacherDayRules | None = None,
        seed: int = 0,
    ) -> None:
        self.resources = resources
        self.scorer = scorer
        self.teacher_day_rules = teacher_day_rules
        self.slot_positions = teaching_slot_positions(resources)
        self.max_checks = max_checks
        self.deadline = time.monotonic() + timeout_seconds
        self.checks_used = 0
        self.rng = random.Random(seed)
        self.constraints = [
            *build_real_time_constraints(resources, include_teacher_workload=True),
            *block_constraints(resources),
        ]
        self.fixed_lesson_ids = {
            lesson.lesson_id for lesson in pending_lessons if lesson.time_slot_id is not None
        } | set(joint_keys(resources.combined_lessons))
        # lesson_id -> its current assignment (the timetable being improved).
        self.placed = {assignment.lesson_id: assignment for assignment in assignments}
        # Who shares what with a lesson (fixed and combined lessons too:
        # those never move, but they fill the teacher's days and the class's,
        # teacher's and room's time slots). A step's legality depends only
        # on the lessons sharing a class, teacher, room or requirement with
        # a lesson it moves (_neighbourhood()).
        self.lessons_of_teacher: dict[int, list[int]] = defaultdict(list)
        self.lessons_of_class: dict[int, list[int]] = defaultdict(list)
        self.lessons_of_room: dict[int, list[int]] = defaultdict(list)
        self.lessons_of_requirement: dict[int, list[int]] = defaultdict(list)
        for assignment in assignments:
            lesson_id = assignment.lesson_id
            if assignment.teacher_id is not None:
                self.lessons_of_teacher[assignment.teacher_id].append(lesson_id)
            self.lessons_of_class[assignment.class_id].append(lesson_id)
            if assignment.room_id is not None:
                self.lessons_of_room[assignment.room_id].append(lesson_id)
            self.lessons_of_requirement[assignment.class_subject_requirement_id].append(lesson_id)
        # (class, slot) -> the lessons there, kept in step with `placed`.
        self.at: dict[tuple[int, int | None], set[int]] = defaultdict(set)
        for assignment in assignments:
            self.at[(assignment.class_id, assignment.time_slot_id)].add(assignment.lesson_id)
        self.units = [
            tuple(lesson.lesson_id for lesson in unit.lessons)
            for unit in build_units(
                sorted(pending_lessons, key=lambda lesson: lesson.lesson_id), resources
            )
            if all(lesson.lesson_id in self.placed for lesson in unit.lessons)
        ]
        self.unit_of = {lesson_id: unit for unit in self.units for lesson_id in unit}
        self.movable_units = [unit for unit in self.units if self.is_movable(unit)]
        self.blocked_lesson_ids = {
            lesson_id for block in resources.lesson_blocks for lesson_id in block.lesson_ids
        }
        self.weekday_of = {
            position.time_slot_id: position.weekday for position in resources.time_slot_positions
        }
        self.slot_rank = {slot_id: index for index, slot_id in enumerate(resources.time_slot_ids)}
        self.windows_by_size: dict[int, list[tuple[int, ...]]] = {
            1: [(slot_id,) for slot_id in resources.time_slot_ids]
        }
        # The spread guard's ceiling: each requirement's most separate
        # lessons on one day in the starting timetable.
        self.day_limit = {
            requirement_id: self._separate_lessons_on_one_day(requirement_id, {})
            for requirement_id in self.lessons_of_requirement
        }
        # teacher -> their S4-S6 penalty in the current timetable (filled on
        # demand, dropped when a step moves one of their lessons).
        self.penalty_now: dict[int, TeacherDayPenalty] = {}
        # teacher -> weekday -> their teaching period indexes that day, in
        # the current timetable (cached and dropped the same way).
        self.days_now: dict[int, dict[int, frozenset[int]]] = {}
        # Statistics of the annealing phase (see the module docstring).
        self.annealing_moves = 0
        self.annealing_improvements = 0

    # --- bookkeeping ---

    def out_of_budget(self) -> bool:
        return self.checks_used >= self.max_checks or time.monotonic() > self.deadline

    def slot_after(self, lesson_id: int, changes: dict[int, int]) -> int | None:
        """The lesson's time slot once `changes` (lesson -> new slot) apply."""
        if lesson_id in changes:
            return changes[lesson_id]
        return self.placed[lesson_id].time_slot_id

    def _separate_lessons_on_one_day(self, requirement_id: int, changes: dict[int, int]) -> int:
        """The requirement's most non-block lessons on any one day, once
        `changes` apply."""
        per_day: dict[int, int] = defaultdict(int)
        for lesson_id in self.lessons_of_requirement[requirement_id]:
            slot_id = self.slot_after(lesson_id, changes)
            if lesson_id in self.blocked_lesson_ids or slot_id is None:
                continue
            per_day[self.weekday_of.get(slot_id, -1)] += 1
        return max(per_day.values(), default=0)

    def keeps_spread(self, changes: dict[int, int]) -> bool:
        """The spread guard: no requirement gets more separate lessons on
        one day than it had in the starting timetable."""
        requirement_ids = {self.placed[lesson_id].class_subject_requirement_id for lesson_id in changes}
        return all(
            self._separate_lessons_on_one_day(requirement_id, changes) <= self.day_limit[requirement_id]
            for requirement_id in requirement_ids
        )

    def teachers_of(self, lesson_ids: Iterable[int]) -> set[int]:
        teacher_ids: set[int] = set()
        for lesson_id in lesson_ids:
            teacher_id = self.placed[lesson_id].teacher_id
            if teacher_id is not None:
                teacher_ids.add(teacher_id)
        return teacher_ids

    def teacher_penalty(self, teacher_id: int, changes: dict[int, int] | None = None) -> TeacherDayPenalty:
        """The teacher's S4-S6 penalty now (changes None) -- cached until a
        step moves one of their lessons -- or once `changes` apply."""
        if self.teacher_day_rules is None:
            return TeacherDayPenalty()
        if changes is None:
            if teacher_id not in self.penalty_now:
                self.penalty_now[teacher_id] = penalty_of_teaching_days(
                    teacher_id, self._teaching_days(teacher_id).values(), self.teacher_day_rules
                )
            return self.penalty_now[teacher_id]
        # Only the days a moved lesson of the teacher leaves or enters change:
        # recount just those (a period counts while any lesson is in it -- a
        # 合併節 taught to several classes at once is one period).
        days = dict(self._teaching_days(teacher_id))
        touched: set[int] = set()
        for lesson_id in changes:
            if self.placed[lesson_id].teacher_id != teacher_id:
                continue
            for slot_id in (self.placed[lesson_id].time_slot_id, changes[lesson_id]):
                if slot_id in self.slot_positions:
                    touched.add(self.slot_positions[slot_id][0])
        for day in touched:
            days[day] = frozenset(
                self.slot_positions[slot_id][1]
                for lesson_id in self.lessons_of_teacher[teacher_id]
                if (slot_id := self.slot_after(lesson_id, changes)) in self.slot_positions
                and self.slot_positions[slot_id][0] == day
            )
        return penalty_of_teaching_days(teacher_id, days.values(), self.teacher_day_rules)

    def _teaching_days(self, teacher_id: int) -> dict[int, frozenset[int]]:
        """weekday -> the teacher's teaching period indexes that day, now
        (cached like penalty_now)."""
        if teacher_id not in self.days_now:
            days: dict[int, set[int]] = defaultdict(set)
            for lesson_id in self.lessons_of_teacher[teacher_id]:
                slot_id = self.placed[lesson_id].time_slot_id
                if slot_id in self.slot_positions:
                    day, index = self.slot_positions[slot_id]
                    days[day].add(index)
            self.days_now[teacher_id] = {day: frozenset(indexes) for day, indexes in days.items()}
        return self.days_now[teacher_id]

    def teacher_score(self, teacher_ids: set[int], changes: dict[int, int] | None = None) -> int:
        """S4-S6 of these teachers (a penalty, so <= 0)."""
        return -sum(self.teacher_penalty(teacher_id, changes).total for teacher_id in teacher_ids)

    def slots_of(self, unit: tuple[int, ...]) -> tuple[int, ...]:
        return tuple(self.placed[lesson_id].time_slot_id for lesson_id in unit)  # type: ignore[misc]

    def unit_score(self, unit: tuple[int, ...], window: tuple[int, ...]) -> int:
        return sum(
            self.scorer.lesson_score(self.placed[lesson_id], slot_id)
            for lesson_id, slot_id in zip(unit, window, strict=True)
        )

    def is_movable(self, unit: tuple[int, ...]) -> bool:
        return not any(lesson_id in self.fixed_lesson_ids for lesson_id in unit)

    def is_concerned(self, unit: tuple[int, ...]) -> bool:
        """The unit's subject is one any soft constraint is about."""
        return self.placed[unit[0]].subject_id in self.scorer.preferences.all_subject_ids()

    def windows(self, size: int) -> list[tuple[int, ...]]:
        if size not in self.windows_by_size:
            self.windows_by_size[size] = block_windows(size, self.resources)
        return self.windows_by_size[size]

    def total_score(self) -> int:
        """The whole timetable's soft score (higher is better)."""
        lessons = self.placed.values()
        return self.scorer.total(list(lessons)) + self.teacher_score(set(self.lessons_of_teacher))

    # --- candidate steps ---

    def targets(self, unit: tuple[int, ...]) -> list[tuple[int, ...]]:
        """Where the unit itself would score more: single slots, or windows
        of consecutive teaching periods (a block) -- best first, then in
        slot order."""
        current = self.unit_score(unit, self.slots_of(unit))
        scored = [(self.unit_score(unit, window), window) for window in self.windows(len(unit))]
        better = [(gain, window) for gain, window in scored if gain > current]
        better.sort(key=lambda item: (-item[0], self.slot_rank.get(item[1][0], 0)))
        return [window for _, window in better]

    def step_for(
        self, unit: tuple[int, ...], target: tuple[int, ...]
    ) -> dict[int, int] | None:
        """lesson_id -> new time slot for moving `unit` to `target`, plus
        whatever of its class has to trade places with it there -- or None
        when no such simple step exists."""
        class_id = self.placed[unit[0]].class_id
        own_slots = self.slots_of(unit)
        occupying = sorted(
            lesson_id
            for slot_id in target
            for lesson_id in self.at.get((class_id, slot_id), ())
            if lesson_id not in unit
        )
        changes = dict(zip(unit, target, strict=True))
        if not occupying:
            return changes
        others = sorted({self.unit_of[lesson_id] for lesson_id in occupying if lesson_id in self.unit_of})
        if len(occupying) != sum(len(other) for other in others):
            return None  # a lesson the optimizer doesn't know as a unit
        if any(not self.is_movable(other) for other in others):
            return None
        # Everything the others hold must lie inside the target, and they
        # move into the unit's old slots.
        if any(slot_id not in target for other in others for slot_id in self.slots_of(other)):
            return None
        if sum(len(other) for other in others) != len(own_slots):
            return None
        if len(others) == 1:
            changes.update(zip(others[0], own_slots, strict=True))
            return changes
        if all(len(other) == 1 for other in others):
            # Single lessons fill the old slots in order.
            for other, slot_id in zip(others, own_slots, strict=True):
                changes[other[0]] = slot_id
            return changes
        return None

    def gain_of(self, changes: dict[int, int]) -> int:
        """How much the whole timetable's score changes with the step: the
        lessons it moves plus the teacher-day score of their teachers --
        nothing else's score depends on it."""
        teacher_ids = self.teachers_of(changes) if self.teacher_day_rules is not None else set()
        before = sum(
            self.scorer.lesson_score(self.placed[lesson_id], self.placed[lesson_id].time_slot_id)
            for lesson_id in changes
        ) + self.teacher_score(teacher_ids)
        after = sum(
            self.scorer.lesson_score(self.placed[lesson_id], slot_id)
            for lesson_id, slot_id in changes.items()
        ) + self.teacher_score(teacher_ids, changes)
        return after - before

    def _neighbourhood(self, changes: dict[int, int]) -> list[LessonAssignment]:
        """Every lesson sharing a class, teacher, room or requirement with a
        lesson the step moves, as it would be after the step. Every hard
        constraint the optimizer checks (H1-H6, H8, H9, H11-H15, the block
        rules) is about one lesson or about lessons sharing one of these,
        and the timetable is legal before the step -- so the step is legal
        exactly when these lessons are."""
        lesson_ids: set[int] = set()
        for lesson_id in changes:
            assignment = self.placed[lesson_id]
            lesson_ids.update(self.lessons_of_class[assignment.class_id])
            lesson_ids.update(self.lessons_of_requirement[assignment.class_subject_requirement_id])
            if assignment.teacher_id is not None:
                lesson_ids.update(self.lessons_of_teacher[assignment.teacher_id])
            if assignment.room_id is not None:
                lesson_ids.update(self.lessons_of_room[assignment.room_id])
        return [
            replace(self.placed[lesson_id], time_slot_id=changes[lesson_id])
            if lesson_id in changes
            else self.placed[lesson_id]
            for lesson_id in sorted(lesson_ids)
        ]

    def is_legal(self, changes: dict[int, int]) -> bool:
        """The step keeps the spread and every real-time hard constraint.
        Counts as one check (max_checks)."""
        if not self.keeps_spread(changes):
            return False
        self.checks_used += 1
        affected = self._neighbourhood(changes)
        return all(constraint.validate(affected) for constraint in self.constraints)

    def apply(self, changes: dict[int, int]) -> None:
        for teacher_id in self.teachers_of(changes):
            self.penalty_now.pop(teacher_id, None)
            self.days_now.pop(teacher_id, None)
        for lesson_id, slot_id in changes.items():
            old = self.placed[lesson_id]
            self.at[(old.class_id, old.time_slot_id)].discard(lesson_id)
            self.at[(old.class_id, slot_id)].add(lesson_id)
            self.placed[lesson_id] = replace(old, time_slot_id=slot_id)

    def try_step(self, changes: dict[int, int]) -> bool:
        """Applies the step if it raises the score and is legal (and keeps
        the spread); returns whether it did."""
        if self.gain_of(changes) <= 0 or not self.is_legal(changes):
            return False
        self.apply(changes)
        return True

    def improvable_units(self) -> Iterator[tuple[tuple[int, ...], list[tuple[int, ...]]]]:
        """Every movable unit of a concerned subject, with where it would
        score more."""
        for unit in self.movable_units:
            if not self.is_concerned(unit):
                continue
            targets = self.targets(unit)
            if targets:
                yield unit, targets

    def teacher_improvable_units(self) -> Iterator[tuple[tuple[int, ...], list[tuple[int, ...]]]]:
        """S4-S6: every movable unit of a teacher whose days cost points,
        with every other place of its size (in slot order) -- whether one
        is better depends on the teacher's other lessons, so try_step()
        decides."""
        if self.teacher_day_rules is None:
            return
        costly = {
            teacher_id
            for teacher_id in sorted(self.lessons_of_teacher)
            if self.teacher_penalty(teacher_id).total > 0
        }
        for unit in self.movable_units:
            if not self.teachers_of(unit) & costly:
                continue
            current = self.slots_of(unit)
            yield unit, [window for window in self.windows(len(unit)) if window != current]

    # --- the phases ---

    def climb(self) -> int:
        """Hill climbing: take improving steps until none is left (or the
        budget is used up). Returns the steps taken."""
        steps = 0
        improved = True
        while improved and not self.out_of_budget():
            improved = False
            for unit, targets in chain(self.improvable_units(), self.teacher_improvable_units()):
                if self.out_of_budget():
                    break
                for target in targets:
                    changes = self.step_for(unit, target)
                    if changes is not None and self.try_step(changes):
                        steps += 1
                        improved = True
                        break
                    if self.out_of_budget():
                        break
        return steps

    def anneal(self, moves: int) -> None:
        """Simulated annealing from the current timetable: `moves` random
        steps (a random movable unit to a random place of its size), each
        taken when legal and either no worse or -- with probability
        exp(gain / temperature) -- worse, the temperature falling from
        ANNEALING_START_TEMPERATURE to ANNEALING_END_TEMPERATURE. Worse and
        equal steps let the timetable leave a hill climbing's dead end. Ends
        on the best timetable seen (never worse than the start).

        The temperature follows the share of the moves made -- or of the
        annealing's time used, when that is further along: a run the time
        limit would cut short still cools down (and finds its best) instead
        of stopping while hot. Only then does the result depend on the
        machine's speed; otherwise the same seed gives the same result."""
        if not self.movable_units or moves <= 0:
            return
        started = time.monotonic()
        # Leave ANNEALING_TIME_SHARE of the time left for annealing, the rest
        # for the hill climbing after it.
        time_available = max(0.0, (self.deadline - started) * ANNEALING_TIME_SHARE)
        score = 0  # relative to the start
        best_score = 0
        best_slots = {lesson_id: assignment.time_slot_id for lesson_id, assignment in self.placed.items()}
        ratio = ANNEALING_END_TEMPERATURE / ANNEALING_START_TEMPERATURE
        for move in range(moves):
            if self.out_of_budget():
                break
            elapsed_share = (time.monotonic() - started) / time_available if time_available > 0 else 1.0
            progress = max(move / moves, elapsed_share)
            if progress >= 1.0:
                break
            self.annealing_moves += 1
            temperature = ANNEALING_START_TEMPERATURE * ratio**progress
            unit = self.movable_units[self.rng.randrange(len(self.movable_units))]
            places = self.windows(len(unit))
            target = places[self.rng.randrange(len(places))]
            if target == self.slots_of(unit):
                continue
            changes = self.step_for(unit, target)
            if changes is None:
                continue
            gain = self.gain_of(changes)
            if gain < 0 and self.rng.random() >= math.exp(gain / temperature):
                continue
            if not self.is_legal(changes):
                continue
            self.apply(changes)
            score += gain
            if score > best_score:
                best_score = score
                best_slots = {lesson_id: assignment.time_slot_id for lesson_id, assignment in self.placed.items()}
                self.annealing_improvements += 1
        self.apply(
            {
                lesson_id: slot_id  # type: ignore[misc]
                for lesson_id, slot_id in best_slots.items()
                if self.placed[lesson_id].time_slot_id != slot_id
            }
        )

    def run(self, annealing_moves: int) -> int:
        """Hill climbing, then annealing from its result, then hill climbing
        again from the best timetable the annealing found. Returns the hill
        climbing steps taken."""
        steps = self.climb()
        if annealing_moves > 0 and not self.out_of_budget():
            self.anneal(annealing_moves)
            steps += self.climb()
        self.assert_legal()
        return steps

    def assert_legal(self) -> None:
        """The whole timetable once more against every constraint the steps
        were checked against: only lessons near a step were checked
        (_neighbourhood()), so a violation here is an engine bug -- raised,
        never returned."""
        ordered = list(self.placed.values())
        for constraint in self.constraints:
            violations = constraint.explain_violations(ordered)
            if violations:
                raise RuntimeError(
                    f"Soft constraint optimization produced a timetable the hard constraints reject "
                    f"({violations[0].type}) -- engine bug, no timetable returned."
                )


def optimize_preferred_periods(
    assignments: list[LessonAssignment],
    pending_lessons: list[LessonAssignment],
    resources: SchedulingResources,
    preferred_subject_ids: frozenset[int],
    *,
    avoided_subject_ids: frozenset[int] = frozenset(),
    activity_subject_ids: frozenset[int] = frozenset(),
    max_checks: int = DEFAULT_MAX_CHECKS,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    teacher_day_rules: TeacherDayRules | None = None,
    seed: int = 0,
    annealing_moves: int | None = None,
) -> PreferredPeriodsResult:
    """`assignments`: a complete, legal timetable of `pending_lessons` (the
    lessons as handed to the search; a set time_slot_id there = fixed).
    Returns it improved for the soft constraints (see the module
    docstring), in the same order; unchanged when there is nothing to
    prefer. preferred_subject_ids: S1 (國語文、數學); avoided_subject_ids:
    S2 (體育); activity_subject_ids: S3 (活動性課程); teacher_day_rules:
    S4-S6 (None: off). seed: the annealing's random steps; annealing_moves:
    how many (None: ANNEALING_MOVES_PER_UNIT per movable unit, 0: hill
    climbing only)."""
    preferences = SoftPreferences(preferred_subject_ids, avoided_subject_ids, activity_subject_ids)
    preferred_slots = preferred_time_slot_ids(resources)
    last_slots = last_time_slot_ids_by_class(
        {assignment.class_id for assignment in assignments}, resources
    )
    scorer = _Scorer(preferences, preferred_slots, avoided_time_slot_ids(resources), last_slots)

    def teacher_days(placed: list[LessonAssignment]) -> TeacherDayPenalty:
        if teacher_day_rules is None:
            return TeacherDayPenalty()
        return teacher_day_penalties(placed, teacher_day_rules, resources)

    def result_for(
        improved: list[LessonAssignment], steps: int, checks: int, optimizer: "_Optimizer | None" = None
    ) -> PreferredPeriodsResult:
        days_after = teacher_days(improved)
        return PreferredPeriodsResult(
            assignments=improved,
            score_before=scorer.total(assignments) - teacher_days(assignments).total,
            score_after=scorer.total(improved) - days_after.total,
            preferred_lesson_count=sum(
                1 for assignment in improved if assignment.subject_id in preferred_subject_ids
            ),
            steps_taken=steps,
            checks_used=checks,
            preferred_in_place=preferred_period_score(improved, preferred_subject_ids, preferred_slots),
            avoided_in_place=sum(
                1
                for assignment in improved
                if assignment.subject_id in avoided_subject_ids
                and assignment.time_slot_id in scorer.avoided_slot_ids
            ),
            activity_in_last_periods=sum(
                1
                for assignment in improved
                if assignment.subject_id in activity_subject_ids
                and assignment.time_slot_id in last_slots.get(assignment.class_id, frozenset())
            ),
            last_period_count=(
                sum(len(slots) for slots in last_slots.values()) if activity_subject_ids else 0
            ),
            teacher_days=days_after,
            annealing_moves=optimizer.annealing_moves if optimizer else 0,
            annealing_improvements=optimizer.annealing_improvements if optimizer else 0,
        )

    subject_ids = {assignment.subject_id for assignment in assignments}
    if not preferences.all_subject_ids() & subject_ids and teacher_day_rules is None:
        return result_for(list(assignments), 0, 0)
    optimizer = _Optimizer(
        assignments, pending_lessons, resources, scorer, max_checks, timeout_seconds, teacher_day_rules, seed
    )
    if annealing_moves is None:
        annealing_moves = ANNEALING_MOVES_PER_UNIT * len(optimizer.movable_units)
    steps = optimizer.run(annealing_moves)
    improved = [optimizer.placed[assignment.lesson_id] for assignment in assignments]
    return result_for(improved, steps, optimizer.checks_used, optimizer)
