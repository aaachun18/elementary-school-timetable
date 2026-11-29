from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api_helpers import create_enrolled_teacher
from tests.conftest import mark_status_in_db
from tests.test_lesson_pattern_batch import URL, _two_classes

# PATCH /class-subject-requirements/required-teachers -- the wizard's
# 「批次指定老師」 (one teacher, one subject, many classes, e.g. 301-309 的
# 自然). Every item is checked like a single PATCH; all of them are saved
# in one transaction, or none.


def _teacher(client: TestClient, requirement_id: int) -> Any:
    return client.get(f"{URL}/{requirement_id}").json()["required_teacher_id"]


def test_saves_every_item(client: TestClient) -> None:
    record_id, first, second = _two_classes(client, 10501)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10501")

    response = client.patch(
        f"{URL}/required-teachers",
        json={
            "items": [
                {"id": first, "required_teacher_id": teacher_id},
                {"id": second, "required_teacher_id": teacher_id},
            ]
        },
    )

    assert response.status_code == 200, response.json()
    assert [row["required_teacher_id"] for row in response.json()] == [teacher_id, teacher_id]
    assert _teacher(client, first) == _teacher(client, second) == teacher_id


def test_none_clears_the_teacher(client: TestClient) -> None:
    record_id, first, _ = _two_classes(client, 10502)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10502")
    client.patch(f"{URL}/{first}", json={"required_teacher_id": teacher_id})

    response = client.patch(
        f"{URL}/required-teachers", json={"items": [{"id": first, "required_teacher_id": None}]}
    )

    assert response.status_code == 200
    assert _teacher(client, first) is None


def test_an_unknown_requirement_saves_nothing(client: TestClient) -> None:
    record_id, first, _ = _two_classes(client, 10503)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10503")

    response = client.patch(
        f"{URL}/required-teachers",
        json={
            "items": [
                {"id": first, "required_teacher_id": teacher_id},
                {"id": 999999, "required_teacher_id": teacher_id},
            ]
        },
    )

    assert response.status_code == 404
    assert _teacher(client, first) is None


def test_an_unknown_teacher_saves_nothing(client: TestClient) -> None:
    record_id, first, second = _two_classes(client, 10504)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10504")

    response = client.patch(
        f"{URL}/required-teachers",
        json={
            "items": [
                {"id": first, "required_teacher_id": teacher_id},
                {"id": second, "required_teacher_id": 999999},
            ]
        },
    )

    assert response.status_code == 422
    assert _teacher(client, first) is None
    assert _teacher(client, second) is None


def test_a_requirement_twice_is_refused(client: TestClient) -> None:
    record_id, first, _ = _two_classes(client, 10505)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10505")

    response = client.patch(
        f"{URL}/required-teachers",
        json={
            "items": [
                {"id": first, "required_teacher_id": teacher_id},
                {"id": first, "required_teacher_id": None},
            ]
        },
    )

    assert response.status_code == 422
    assert _teacher(client, first) is None


def test_an_empty_batch_is_refused(client: TestClient) -> None:
    response = client.patch(f"{URL}/required-teachers", json={"items": []})

    assert response.status_code == 422


def test_a_scheduled_record_is_locked(client: TestClient, db_session: Session) -> None:
    record_id, first, _ = _two_classes(client, 10506)
    teacher_id = create_enrolled_teacher(client, record_id, "陳老師 10506")
    mark_status_in_db(db_session, record_id, "AUTO")

    response = client.patch(
        f"{URL}/required-teachers",
        json={"items": [{"id": first, "required_teacher_id": teacher_id}]},
    )

    assert response.status_code == 409
    assert _teacher(client, first) is None


def test_a_teacher_cannot_assign_teachers(teacher_client: TestClient, client: TestClient) -> None:
    _, first, _ = _two_classes(client, 10507)

    response = teacher_client.patch(
        f"{URL}/required-teachers", json={"items": [{"id": first, "required_teacher_id": None}]}
    )

    assert response.status_code == 403
