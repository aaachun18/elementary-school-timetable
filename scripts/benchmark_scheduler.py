"""Benchmark 自動排課 on one 排課紀錄, read-only.

Reads a record's lessons and settings exactly as 自動排課 does
(app.services.scheduler._build_lessons_and_resources), then runs the
engine itself -- static checks, schedule_forward_checking() and
optimize_preferred_periods() -- once per seed, and prints per seed and in
total: success, failure type, search time, nodes, backtracks, restarts and
the soft constraint scores. Nothing is written to the database (the
session is rolled back), so the record may already be scheduled.

Usage:
    python scripts/benchmark_scheduler.py --version-id 12
    python scripts/benchmark_scheduler.py --version-id 12 --seeds 20 --timeout 90
    python scripts/benchmark_scheduler.py --version-id 12 --seeds 1 --profile
"""

from __future__ import annotations

import argparse
import cProfile
import io
import pstats
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
for path in (REPO_ROOT, BACKEND_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.database import get_session_local  # noqa: E402
from app.models.schedule_version import ScheduleVersion  # noqa: E402
from app.models.school import School  # noqa: E402
from app.services import scheduler as scheduler_service  # noqa: E402
from app.services.school_scope import school_id_of_version  # noqa: E402
from scheduling_engine.algorithms.blocks import build_units  # noqa: E402
from scheduling_engine.algorithms.forward_checking import schedule_forward_checking  # noqa: E402
from scheduling_engine.algorithms.preferred_periods import optimize_preferred_periods  # noqa: E402
from scheduling_engine.static_feasibility import check_static_feasibility  # noqa: E402

DEFAULT_SEEDS = 10


@dataclass
class SeedResult:
    seed: int
    success: bool
    failure_type: str | None
    search_seconds: float
    nodes: int
    backtracks: int
    restarts: int
    homeroom_relaxed: bool
    cross_homeroom_periods: int
    optimize_seconds: float = 0.0
    score_before: int = 0
    score_after: int = 0
    steps: int = 0
    checks: int = 0
    teacher_day_cost: int = 0
    annealing_moves: int = 0
    annealing_improvements: int = 0


def describe_input(db, version: ScheduleVersion) -> tuple[list, object]:
    lessons, resources = scheduler_service._build_lessons_and_resources(db, version)
    school = db.get(School, school_id_of_version(db, version))
    units = build_units(lessons, resources)
    classes = {lesson.class_id for lesson in lessons}
    fixed = sum(1 for lesson in lessons if lesson.time_slot_id is not None)
    unit_sizes = Counter(len(unit.lessons) for unit in units)
    print(f"學校：{school.name if school else '?'}，排課紀錄 id={version.id}（編號 {version.version_number}，{version.status}）")
    print(
        f"  班級 {len(classes)}、課 {len(lessons)} 堂、固定時段 {fixed} 堂、"
        f"連堂區塊 {len(resources.lesson_blocks)} 個、排課單位 {len(units)} 個（大小分布 {dict(sorted(unit_sizes.items()))}）"
    )
    print(
        f"  老師節數上限 {len(resources.teacher_workload_limits)} 位、教室容量 {len(resources.room_capacities)} 間、"
        f"時段 {len(resources.time_slot_ids)} 個、導師 {len(resources.homeroom_teachers)} 位、"
        f"共同排課 {len(resources.combined_lessons)} 組"
    )
    return lessons, resources


def run_one(
    db, version, lessons, resources, seed: int, timeout: float, optimize: bool, annealing_moves: int | None
) -> SeedResult:
    search = schedule_forward_checking(lessons, resources, seed=seed, timeout_seconds=timeout, max_nodes=None)
    result = SeedResult(
        seed=seed,
        success=search.success,
        failure_type=search.failure_type,
        search_seconds=search.elapsed_seconds,
        nodes=search.node_count,
        backtracks=search.backtrack_count,
        restarts=search.restart_count,
        homeroom_relaxed=search.homeroom_rule_relaxed,
        cross_homeroom_periods=search.cross_homeroom_periods,
    )
    if not (optimize and search.success and search.state is not None):
        return result
    soft = scheduler_service.soft_constraint_subjects(db, school_id_of_version(db, version))
    started = time.monotonic()
    improved = optimize_preferred_periods(
        search.state.assignments,
        lessons,
        resources,
        soft.preferred,
        avoided_subject_ids=soft.avoided,
        activity_subject_ids=soft.activity,
        teacher_day_rules=scheduler_service.teacher_day_rules(db, version, resources),
        seed=seed,
        annealing_moves=annealing_moves,
        timeout_seconds=scheduler_service.SOFT_OPTIMIZATION_TIMEOUT_SECONDS,
    )
    result.optimize_seconds = time.monotonic() - started
    result.score_before = improved.score_before
    result.score_after = improved.score_after
    result.steps = improved.steps_taken
    result.checks = improved.checks_used
    result.teacher_day_cost = improved.teacher_days.total
    result.annealing_moves = improved.annealing_moves
    result.annealing_improvements = improved.annealing_improvements
    return result


def print_row(r: SeedResult) -> None:
    status = "成功" if r.success else f"失敗({r.failure_type})"
    line = (
        f"seed={r.seed:<6} {status:<24} 搜尋 {r.search_seconds:6.1f}s  "
        f"節點 {r.nodes:>9,}  回溯 {r.backtracks:>8,}  重來 {r.restarts:>5}"
    )
    if r.homeroom_relaxed:
        line += f"  導師規則放寬(跨班 {r.cross_homeroom_periods})"
    if r.success:
        line += (
            f"  | 最佳化 {r.optimize_seconds:5.1f}s 分數 {r.score_before}→{r.score_after}"
            f"（步 {r.steps}、檢查 {r.checks}、老師日成本 {r.teacher_day_cost}、退火 {r.annealing_moves:,} 步/新高 {r.annealing_improvements}）"
        )
    print(line, flush=True)


def print_summary(results: list[SeedResult]) -> None:
    ok = [r for r in results if r.success]
    print(f"\n成功率：{len(ok)}/{len(results)}")
    failures = Counter(r.failure_type for r in results if not r.success)
    if failures:
        print(f"失敗類型：{dict(failures)}")
    if ok:
        times = [r.search_seconds for r in ok]
        print(
            f"成功者搜尋時間：中位數 {statistics.median(times):.1f}s、最久 {max(times):.1f}s、"
            f"最快 {min(times):.1f}s"
        )
        if any(r.score_before or r.score_after or r.checks for r in ok):
            gains = [r.score_after - r.score_before for r in ok]
            print(
                f"最佳化：時間中位數 {statistics.median(r.optimize_seconds for r in ok):.1f}s、"
                f"分數提升中位數 {statistics.median(gains)}、最終分數中位數 {statistics.median(r.score_after for r in ok)}、"
                f"檢查次數中位數 {statistics.median(r.checks for r in ok)}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version-id", type=int, required=True, help="schedule_versions.id")
    parser.add_argument("--seeds", type=int, default=DEFAULT_SEEDS, help="how many seeds (1..N)")
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=scheduler_service.SCHEDULER_TIMEOUT_SECONDS)
    parser.add_argument("--no-optimize", action="store_true", help="skip the soft constraint step")
    parser.add_argument(
        "--annealing-moves", type=int, default=None, help="simulated annealing steps (default: engine's; 0: hill climbing only)"
    )
    parser.add_argument("--profile", action="store_true", help="cProfile the runs, print the top functions")
    args = parser.parse_args()

    db = get_session_local()()
    try:
        version = db.get(ScheduleVersion, args.version_id)
        if version is None:
            raise SystemExit(f"找不到排課紀錄 id={args.version_id}")
        lessons, resources = describe_input(db, version)
        static = check_static_feasibility(lessons, resources)
        if not static.feasible:
            print(f"靜態檢查不通過（{len(static.violations)} 項），不會進入搜尋：")
            for violation in static.violations[:10]:
                print(f"  - {violation.type}: {violation.message}")
            return

        profiler = cProfile.Profile() if args.profile else None
        results: list[SeedResult] = []
        for seed in range(args.first_seed, args.first_seed + args.seeds):
            if profiler:
                profiler.enable()
            result = run_one(
                db, version, lessons, resources, seed, args.timeout, not args.no_optimize, args.annealing_moves
            )
            if profiler:
                profiler.disable()
            results.append(result)
            print_row(result)
        print_summary(results)
        if profiler:
            out = io.StringIO()
            pstats.Stats(profiler, stream=out).sort_stats("tottime").print_stats(20)
            print(out.getvalue())
    finally:
        db.rollback()
        db.close()


if __name__ == "__main__":
    main()
