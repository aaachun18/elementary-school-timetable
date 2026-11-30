from typing import Any

from fastapi.testclient import TestClient

from tests.api_helpers import create_enrolled_teacher, withdraw_teacher
from tests.test_lesson_pattern_batch import URL, _two_classes

# 教師設定 (PUT /schedule-versions/{id}/teachers): a teacher taken out of
# the record's teachers also leaves every requirement naming them as 指定
# 老師 -- those become 不指定 in the same save. A 指定老師 must take part
# (POST/PATCH refuse anyone else), or the lessons could never be scheduled.
# The wizard lists the affected requirements and asks before saving.


def _teacher(client: TestClient, requirement_id: int) -> Any:
    return client.get(f"{URL}/{requirement_id}").json()["required_teacher_id"]


def _assign(client: TestClient, requirement_id: int, teacher_id: int) -> None:
    response = client.patch(f"{URL}/{requirement_id}", json={"required_teacher_id": teacher_id})
    assert response.status_code == 200, response.json()


def test_withdrawing_a_teacher_clears_their_requirements(client: TestClient) -> None:
    record_id, first, second = _two_classes(client, 14001)
    leaving = create_enrolled_teacher(client, record_id, "離開的老師")
    staying = create_enrolled_teacher(client, record_id, "留下的老師")
    _assign(client, first, leaving)
    _assign(client, second, staying)

    withdraw_teacher(client, record_id, leaving)

    assert _teacher(client, first) is None
    assert _teacher(client, second) == staying


def test_withdrawing_every_teacher_clears_every_requirement(client: TestClient) -> None:
    record_id, first, second = _two_classes(client, 14002)
    teacher_id = create_enrolled_teacher(client, record_id, "唯一的老師")
    _assign(client, first, teacher_id)
    _assign(client, second, teacher_id)

    response = client.put(f"/api/v1/schedule-versions/{record_id}/teachers", json={"teachers": []})

    assert response.status_code == 200, response.json()
    assert _teacher(client, first) is None
    assert _teacher(client, second) is None


def test_saving_the_same_teachers_keeps_every_requirement(client: TestClient) -> None:
    record_id, first, _ = _two_classes(client, 14003)
    teacher_id = create_enrolled_teacher(client, record_id, "老師")
    _assign(client, first, teacher_id)
    current = client.get(f"/api/v1/schedule-versions/{record_id}/teachers").json()

    response = client.put(
        f"/api/v1/schedule-versions/{record_id}/teachers",
        json={
            "teachers": [
                {
                    "teacher_id": item["teacher_id"],
                    "min_weekly_periods": item["min_weekly_periods"],
                    "max_weekly_periods": 10,
                    "unavailable_time_slot_ids": item["unavailable_time_slot_ids"],
                }
                for item in current
            ]
        },
    )

    assert response.status_code == 200, response.json()
    assert _teacher(client, first) == teacher_id


def test_another_record_keeps_its_teacher(client: TestClient) -> None:
    """Records keep their own settings: taking a teacher out of one record
    leaves another record's requirements alone."""
    record_a, first_a, _ = _two_classes(client, 14004)
    record_b, first_b, _ = _two_classes(client, 14005)
    teacher_id = create_enrolled_teacher(client, record_a, "兩邊都教的老師")
    client.put(
        f"/api/v1/schedule-versions/{record_b}/teachers",
        json={
            "teachers": [
                {
                    "teacher_id": teacher_id,
                    "min_weekly_periods": 0,
                    "max_weekly_periods": 20,
                    "unavailable_time_slot_ids": [],
                }
            ]
        },
    )
    _assign(client, first_a, teacher_id)
    _assign(client, first_b, teacher_id)

    withdraw_teacher(client, record_a, teacher_id)

    assert _teacher(client, first_a) is None
    assert _teacher(client, first_b) == teacher_id
