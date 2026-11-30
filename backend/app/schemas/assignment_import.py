from typing import Literal

from pydantic import BaseModel

from app.schemas.class_subject_requirement import RequiredTeacherItem

RowStatus = Literal["ok", "error"]


class AssignmentOverwrite(BaseModel):
    """A class whose 指定老師 the import would replace."""

    class_name: str
    previous_teacher_name: str


class AssignmentImportRow(BaseModel):
    """One data row of the uploaded sheet and what importing it would do."""

    row_number: int  # the Excel row number (header = 1)
    teacher_name: str
    subject_name: str
    classes_text: str
    status: RowStatus
    # Why the row can't be imported (status "error"), Chinese text.
    messages: list[str]
    # The classes the row assigns, by name (status "ok").
    class_names: list[str]
    overwrites: list[AssignmentOverwrite]


class AssignmentImportPreview(BaseModel):
    """POST /schedule-versions/{id}/assignment-import/preview -- nothing is
    saved. `items` is the batch for PATCH
    /class-subject-requirements/required-teachers; it is empty whenever a
    row has an error, so a file is imported whole or not at all."""

    rows: list[AssignmentImportRow]
    items: list[RequiredTeacherItem]
    error_count: int
    overwrite_count: int
