from typing import Any

from fastapi.testclient import TestClient

from app.services.class_subject_requirement import not_participating_message
from tests.api_helpers import (
    create_enrolled_teacher,
    create_teacher,
    leave_withdrawn_required_teacher,
)
from tests.test_lesson_pattern_batch import URL, _two_classes
from tests.test_scheduler import _create_class, _create_record, _create_subject

# A requirement's 指定老師 must take part in its record (教師設定): the
# scheduler only uses participating teachers, so any other teacher could
# never be scheduled. Checked by the backend on create, single PATCH and
# the batch PATCH (「批次指定老師」 / 匯入任課分配) alike -- the wizard's
# dropdowns only offering participants is not enough. 不指定 (None) is
# always fine.


def _teacher(client: TestClient, requirement_id: int) -> Any:
    return client.get(f"{URL}/{requirement_id}").json()["required_teacher_id"]


def test_create_with_a_non_participating_teacher_is_422(client: TestClient) -> None:
    record_id = _create_record(client, 12001)
    teacher_id = create_teacher(client, "沒參與老師")

    response = client.post(
        f"{URL}/",
        json={
            "schedule_version_id": record_id,
            "class_id": _create_class(client, level=1),
            "subject_id": _create_subject(client, "Subject 12001"),
            "weekly_periods": 2,
            "required_teacher_id": teacher_id,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == not_participating_message("沒參與老師")
    assert client.get(f"{URL}/", params={"schedule_version_id": record_id}).json() == []


def test_create_with_a_participating_teacher_is_fine(client: TestClient) -> None:
    record_id = _create_record(client, 12002)
    teacher_id = create_enrolled_teacher(client, record_id, "參與老師")

    response = client.post(
        f"{URL}/",
        json={
            "schedule_version_id": record_id,
            "class_id": _create_class(client, level=1),
            "subject_id": _create_subject(client, "Subject 12002"),
            "weekly_periods": 2,
            "required_teacher_id": teacher_id,
        },
    )

    assert response.status_code == 201, response.json()


def test_patch_to_a_non_participating_teacher_is_422(client: TestClient) -> None:
    _, first, _ = _two_classes(client, 12003)
    teacher_id = create_teacher(client, "沒參與老師")

    response = client.patch(f"{URL}/{first}", json={"required_teacher_id": teacher_id})

    assert response.status_code == 422
    assert "不是本排課紀錄的參與教師" in response.json()["detail"]
    assert _teacher(client, first) is None


def test_a_teacher_of_another_record_does_not_count(client: TestClient) -> None:
    _, first, _ = _two_classes(client, 12004)
    other_record = _create_record(client, 12005)
    teacher_id = create_enrolled_teacher(client, other_record, "別的紀錄的老師")

    response = client.patch(f"{URL}/{first}", json={"required_teacher_id": teacher_id})

    assert response.status_code == 422
    assert _teacher(client, first) is None


def test_clearing_the_teacher_is_always_fine(client: TestClient) -> None:
    record_id, first, _ = _two_classes(client, 12006)
    teacher_id = create_enrolled_teacher(client, record_id, "參與老師")
    client.patch(f"{URL}/{first}", json={"required_teacher_id": teacher_id})
    leave_withdrawn_required_teacher(client, record_id, teacher_id)

    response = client.patch(f"{URL}/{first}", json={"required_teacher_id": None})

    assert response.status_code == 200
    assert _teacher(client, first) is None


def test_another_field_can_change_while_the_teacher_no_longer_takes_part(
    client: TestClient,
) -> None:
    """Only a teacher being set is checked: a requirement still naming a
    teacher who no longer takes part (older data -- 教師設定 now clears
    them) doesn't block every other edit of the requirement."""
    record_id, first, _ = _two_classes(client, 12007)
    teacher_id = create_enrolled_teacher(client, record_id, "參與老師")
    client.patch(f"{URL}/{first}", json={"required_teacher_id": teacher_id})
    leave_withdrawn_required_teacher(client, record_id, teacher_id)

    response = client.patch(f"{URL}/{first}", json={"lesson_pattern": "2+1"})

    assert response.status_code == 200, response.json()
    assert _teacher(client, first) == teacher_id


def test_batch_with_one_non_participating_teacher_saves_nothing(client: TestClient) -> None:
    record_id, first, second = _two_classes(client, 12008)
    participant = create_enrolled_teacher(client, record_id, "參與老師")
    outsider = create_teacher(client, "沒參與老師")

    response = client.patch(
        f"{URL}/required-teachers",
        json={
            "items": [
                {"id": first, "required_teacher_id": participant},
                {"id": second, "required_teacher_id": outsider},
            ]
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == not_participating_message("沒參與老師")
    assert _teacher(client, first) is None
    assert _teacher(client, second) is None
