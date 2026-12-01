from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services import scheduler as scheduler_service
from tests.test_scheduler import _build_schedulable_semester

# 自動排課's search limit: only the time (SCHEDULER_TIMEOUT_SECONDS), no
# node limit. A node limit used to stop a hard search (a full timetable
# with 連堂 on different days and fixed slots) around 55 seconds, wasting
# the rest of the 90.


def test_run_scheduler_searches_on_the_time_limit_alone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    real_search = scheduler_service.schedule_forward_checking

    def recording_search(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return real_search(*args, **kwargs)

    monkeypatch.setattr(scheduler_service, "schedule_forward_checking", recording_search)
    _, version_id = _build_schedulable_semester(client, year=3101, weekly_periods=2)

    response = client.post(f"/api/v1/schedule-versions/{version_id}/run-scheduler")

    assert response.status_code == 200, response.json()
    assert len(calls) == 1
    assert calls[0]["timeout_seconds"] == scheduler_service.SCHEDULER_TIMEOUT_SECONDS
    assert calls[0]["max_nodes"] is None


def test_run_scheduler_optimizes_for_thirty_seconds_with_the_search_seed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The soft constraint step gets SOFT_OPTIMIZATION_TIMEOUT_SECONDS (30,
    raised from 15 on 2026-12-01) and the search's seed, so the same seed
    gives the same timetable, optimization included."""
    calls: list[dict[str, Any]] = []
    real_optimize = scheduler_service.optimize_preferred_periods

    def recording_optimize(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return real_optimize(*args, **kwargs)

    monkeypatch.setattr(scheduler_service, "optimize_preferred_periods", recording_optimize)
    _, version_id = _build_schedulable_semester(client, year=3102, weekly_periods=2)

    response = client.post(f"/api/v1/schedule-versions/{version_id}/run-scheduler")

    assert response.status_code == 200, response.json()
    assert len(calls) == 1
    assert scheduler_service.SOFT_OPTIMIZATION_TIMEOUT_SECONDS == 30
    assert calls[0]["timeout_seconds"] == scheduler_service.SOFT_OPTIMIZATION_TIMEOUT_SECONDS
    assert calls[0]["seed"] == response.json()["seed"]
