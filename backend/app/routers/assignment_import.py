from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.dependencies import coordinator_school_id, require_school_member
from app.database import get_db
from app.schemas.assignment_import import AssignmentImportPreview
from app.services.assignment_import.parsing import MAX_FILE_BYTES
from app.services.assignment_import import service as import_service
from app.services.assignment_import.template import (
    TEMPLATE_FILENAME,
    XLSX_MEDIA_TYPE,
    assignment_import_template,
)

# 匯入任課分配 (the wizard's 科目需求 step): download a template, upload a
# filled one for a preview. Saving goes through PATCH
# /class-subject-requirements/required-teachers. 教學組長 only.
router = APIRouter(
    prefix="/api/v1/schedule-versions",
    tags=["assignment_import"],
    dependencies=[Depends(require_school_member)],
)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ScheduleVersion not found")


@router.post(
    "/{schedule_version_id}/assignment-import/preview",
    response_model=AssignmentImportPreview,
)
def preview_assignment_import(
    schedule_version_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    school_id: int = Depends(coordinator_school_id),
) -> AssignmentImportPreview:
    # One byte over the limit is enough for the parser to refuse the file.
    content = file.file.read(MAX_FILE_BYTES + 1)
    preview = import_service.preview_assignment_import(
        db, schedule_version_id, content, school_id=school_id
    )
    if preview is None:
        raise _not_found()
    return preview


@router.get("/{schedule_version_id}/assignment-import/template")
def download_assignment_import_template(
    schedule_version_id: int,
    db: Session = Depends(get_db),
    school_id: int = Depends(coordinator_school_id),
) -> Response:
    content = assignment_import_template(db, schedule_version_id, school_id=school_id)
    if content is None:
        raise _not_found()
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(TEMPLATE_FILENAME)}"
        },
    )
