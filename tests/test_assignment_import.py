from dataclasses import dataclass
from io import BytesIO
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.models.grade_class import Class
from app.services.assignment_import.parsing import NOT_XLSX_MESSAGE, SHEET_NAME, read_rows
from tests.api_helpers import (
    create_class,
    create_enrolled_teacher,
    create_grade,
    create_teacher,
    db_of,
)
from tests.conftest import mark_status_in_db
from tests.test_assignment_import_parsing import xlsx
from tests.test_scheduler import _create_record, _create_subject

# 匯入任課分配: POST /schedule-versions/{id}/assignment-import/preview
# (nothing saved) and GET .../template. Saving is the batch PATCH
# /class-subject-requirements/required-teachers, tested on its own
# (test_required_teacher_batch.py) -- here only that a preview's items are
# accepted by it.

REQUIREMENTS_URL = "/api/v1/class-subject-requirements"
HEADER = ["教師", "科目", "班級"]


def _preview_url(record_id: int) -> str:
    return f"/api/v1/schedule-versions/{record_id}/assignment-import/preview"


def _template_url(record_id: int) -> str:
    return f"/api/v1/schedule-versions/{record_id}/assignment-import/template"


@dataclass
class World:
    record_id: int
    science_id: int
    # 三年一班, 三年二班, 三年三班 -> requirement id of 自然科學
    science: dict[str, int]
    english: dict[str, int]  # 三年一班 only
    class_ids: dict[str, int]


def _requirement(client: TestClient, record_id: int, class_id: int, subject_id: int) -> int:
    response = client.post(
        f"{REQUIREMENTS_URL}/",
        json={
            "schedule_version_id": record_id,
            "class_id": class_id,
            "subject_id": subject_id,
            "weekly_periods": 3,
        },
    )
    assert response.status_code == 201, response.json()
    return int(response.json()["id"])


def _world(client: TestClient) -> World:
    """A record with 三年一班–三年三班 taking 自然科學, and 三年一班 also 英語文."""
    record_id = _create_record(client, 11001)
    grade_id = create_grade(client, "三年級", level=3)
    class_ids = {name: create_class(client, grade_id, name) for name in ("三年一班", "三年二班", "三年三班")}
    science_id = _create_subject(client, "自然科學")
    english_id = _create_subject(client, "英語文")
    science = {name: _requirement(client, record_id, cid, science_id) for name, cid in class_ids.items()}
    english = {"三年一班": _requirement(client, record_id, class_ids["三年一班"], english_id)}
    return World(record_id, science_id, science, english, class_ids)


def _upload(client: TestClient, record_id: int, content: bytes) -> Any:
    return client.post(
        _preview_url(record_id),
        files={"file": ("任課分配.xlsx", content, "application/octet-stream")},
    )


def _preview(client: TestClient, record_id: int, rows: list[list[object]]) -> Any:
    response = _upload(client, record_id, xlsx([HEADER, *rows]))
    assert response.status_code == 200, response.json()
    return response.json()


def _teacher_of(client: TestClient, requirement_id: int) -> Any:
    return client.get(f"{REQUIREMENTS_URL}/{requirement_id}").json()["required_teacher_id"]


# --- A good file ---


def test_a_range_names_every_class_and_saves_nothing(client: TestClient) -> None:
    world = _world(client)
    teacher_id = create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301-303"]])

    assert preview["error_count"] == 0
    assert preview["rows"][0]["status"] == "ok"
    assert preview["rows"][0]["class_names"] == ["三年一班", "三年二班", "三年三班"]
    assert sorted(item["id"] for item in preview["items"]) == sorted(world.science.values())
    assert {item["required_teacher_id"] for item in preview["items"]} == {teacher_id}
    # A preview only: nothing is saved.
    assert _teacher_of(client, world.science["三年一班"]) is None


def test_the_items_are_accepted_by_the_batch_patch(client: TestClient) -> None:
    world = _world(client)
    teacher_id = create_enrolled_teacher(client, world.record_id, "陳老師")
    preview = _preview(
        client, world.record_id, [["陳老師", "自然科學", "301,三年三班"], ["陳老師", "英語文", "301"]]
    )

    response = client.patch(f"{REQUIREMENTS_URL}/required-teachers", json={"items": preview["items"]})

    assert response.status_code == 200, response.json()
    assert _teacher_of(client, world.science["三年一班"]) == teacher_id
    assert _teacher_of(client, world.science["三年二班"]) is None
    assert _teacher_of(client, world.science["三年三班"]) == teacher_id
    assert _teacher_of(client, world.english["三年一班"]) == teacher_id


def test_a_class_already_taught_by_another_teacher_is_marked(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")
    other_id = create_enrolled_teacher(client, world.record_id, "王老師")
    client.patch(f"{REQUIREMENTS_URL}/{world.science['三年二班']}", json={"required_teacher_id": other_id})

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301-302"]])

    assert preview["error_count"] == 0
    assert preview["overwrite_count"] == 1
    assert preview["rows"][0]["overwrites"] == [
        {"class_name": "三年二班", "previous_teacher_name": "王老師"}
    ]


def test_the_same_teacher_named_twice_for_a_class_is_fine(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(
        client, world.record_id, [["陳老師", "自然科學", "301"], ["陳老師", "自然科學", "301-302"]]
    )

    assert preview["error_count"] == 0
    assert len(preview["items"]) == 2


# --- Rows with errors ---


def _messages(preview: Any, index: int = 0) -> str:
    row = preview["rows"][index]
    assert row["status"] == "error"
    return " ".join(row["messages"])


def test_an_unknown_teacher(client: TestClient) -> None:
    world = _world(client)

    preview = _preview(client, world.record_id, [["沒這人", "自然科學", "301"]])

    assert "找不到老師「沒這人」" in _messages(preview)
    assert preview["items"] == []


def test_a_teacher_not_taking_part_in_the_record(client: TestClient) -> None:
    world = _world(client)
    create_teacher(client, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301"]])

    assert "不是本排課紀錄的參與教師" in _messages(preview)


def test_two_participating_teachers_with_the_same_name(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301"]])

    assert "有 2 位參與教師都叫「陳老師」" in _messages(preview)


def test_an_unknown_subject(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然", "301"]])

    assert "找不到科目「自然」" in _messages(preview)


def test_an_unknown_class_code_and_name(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "305,三年九班"]])

    messages = _messages(preview)
    assert "本排課紀錄沒有班級代碼 305" in messages
    assert "本排課紀錄沒有班級「三年九班」" in messages


def test_a_malformed_class_cell(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301-402"]])

    assert "跨了年級" in _messages(preview)


def test_a_class_without_the_subject(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")

    preview = _preview(client, world.record_id, [["陳老師", "英語文", "301-302"]])

    assert "三年二班沒有「英語文」的科目需求" in _messages(preview)


def test_one_class_given_to_two_teachers_in_the_file(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")
    create_enrolled_teacher(client, world.record_id, "王老師")

    preview = _preview(
        client, world.record_id, [["陳老師", "自然科學", "301-302"], ["王老師", "自然科學", "302"]]
    )

    assert preview["rows"][0]["status"] == "ok"
    assert "三年二班的「自然科學」已在第 2 列指定給「陳老師」" in _messages(preview, 1)
    assert preview["error_count"] == 1
    assert preview["items"] == []  # imported whole or not at all


def test_empty_cells(client: TestClient) -> None:
    world = _world(client)

    preview = _preview(client, world.record_id, [["", "", "301"]])

    messages = _messages(preview)
    assert "教師欄是空的" in messages
    assert "科目欄是空的" in messages


def test_a_code_matching_two_classes_asks_for_the_full_name(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")
    grade_id = client.get(f"/api/v1/classes/{world.class_ids['三年一班']}").json()["grade_id"]
    # 三年甲班 is also the grade's first class (another name style).
    db = db_of(client)
    stem = Class(grade_id=grade_id, name="三年甲班", name_style="HEAVENLY_STEM")
    db.add(stem)
    db.commit()
    _requirement(client, world.record_id, stem.id, world.science_id)

    preview = _preview(client, world.record_id, [["陳老師", "自然科學", "301"]])

    assert "對應到多個班" in _messages(preview)


# --- The file and the record ---


def test_a_non_excel_file_is_422(client: TestClient) -> None:
    world = _world(client)

    response = _upload(client, world.record_id, "教師,科目,班級\n".encode())

    assert response.status_code == 422
    assert response.json()["detail"] == NOT_XLSX_MESSAGE


def test_a_missing_header_is_422(client: TestClient) -> None:
    world = _world(client)

    response = _upload(client, world.record_id, xlsx([["教師", "科目"], ["陳老師", "數學"]]))

    assert response.status_code == 422
    assert "「班級」" in response.json()["detail"]


def test_a_scheduled_record_is_409(client: TestClient, db_session: Session) -> None:
    world = _world(client)
    mark_status_in_db(db_session, world.record_id, "AUTO")

    response = _upload(client, world.record_id, xlsx([HEADER, ["陳老師", "自然科學", "301"]]))

    assert response.status_code == 409


def test_an_unknown_record_is_404(client: TestClient) -> None:
    response = _upload(client, 999999, xlsx([HEADER, ["陳老師", "自然科學", "301"]]))

    assert response.status_code == 404


def test_a_teacher_account_cannot_preview_or_download(
    client: TestClient, teacher_client: TestClient
) -> None:
    world = _world(client)

    assert _upload(teacher_client, world.record_id, xlsx([HEADER, ["a", "b", "301"]])).status_code == 403
    assert teacher_client.get(_template_url(world.record_id)).status_code == 403


# --- The template ---


def test_the_template_lists_the_record_and_reads_back(client: TestClient) -> None:
    world = _world(client)
    create_enrolled_teacher(client, world.record_id, "陳老師")
    create_teacher(client, "不參與老師")

    response = client.get(_template_url(world.record_id))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(BytesIO(response.content))
    assert workbook.sheetnames[0] == SHEET_NAME
    assert [cell.value for cell in workbook[SHEET_NAME][1]] == HEADER
    assert [row[0] for row in workbook["參與教師"].iter_rows(min_row=2, values_only=True)] == ["陳老師"]
    assert [row[0] for row in workbook["科目"].iter_rows(min_row=2, values_only=True)] == [
        "自然科學",
        "英語文",
    ]
    assert list(workbook["班級代碼"].iter_rows(min_row=2, values_only=True)) == [
        ("301", "三年一班"),
        ("302", "三年二班"),
        ("303", "三年三班"),
    ]

    # Filled in and uploaded again, it previews cleanly.
    sheet = workbook[SHEET_NAME]
    sheet.append(["陳老師", "自然科學", "301-303"])
    buffer = BytesIO()
    workbook.save(buffer)
    assert len(read_rows(buffer.getvalue())) == 1
    preview = _upload(client, world.record_id, buffer.getvalue()).json()
    assert preview["error_count"] == 0
    assert len(preview["items"]) == 3


def test_the_template_of_an_unknown_record_is_404(client: TestClient) -> None:
    assert client.get(_template_url(999999)).status_code == 404
