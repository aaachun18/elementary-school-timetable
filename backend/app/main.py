from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.routers.academic_year import router as academic_year_router
from app.routers.assignment_import import router as assignment_import_router
from app.routers.combined_lesson import router as combined_lesson_router
from app.routers.auth import router as auth_router
from app.routers.class_ import router as class_router
from app.routers.class_subject_requirement import (
    router as class_subject_requirement_router,
)
from app.routers.grade import router as grade_router
from app.routers.grade_subject_requirement import (
    router as grade_subject_requirement_router,
)
from app.routers.lesson import router as lesson_router
from app.routers.me import router as me_router
from app.routers.room import router as room_router
from app.routers.schedule import router as schedule_router
from app.routers.schedule_version import router as schedule_version_router
from app.routers.school import router as school_router
from app.routers.semester import router as semester_router
from app.routers.semester_settings import router as semester_settings_router
from app.routers.subject import router as subject_router
from app.routers.teacher import router as teacher_router
from app.routers.time_slot import router as time_slot_router
from app.routers.users import router as users_router
from app.services.block_adjustment import REFUSAL_MESSAGES
from app.services.lesson_placement import PLACEMENT_REFUSAL_MESSAGES
from app.services.exceptions import (
    AccountPermissionError,
    BlockAdjustmentRefusedError,
    CannotSwapWithSelfError,
    ClassInUseError,
    CombinedLessonInUseError,
    CombinedLessonRuleError,
    CopyAcrossAcademicYearsError,
    CopySourceInconsistentError,
    DependentRecordsExistError,
    AccountStateError,
    DuplicateValueError,
    InactiveRoomAssignmentError,
    InactiveTeacherAssignmentError,
    InvalidImportFileError,
    InvalidLessonPatternError,
    InvalidTeacherPeriodsError,
    TeacherNotParticipatingError,
    InvalidReferenceError,
    LessonAlreadyScheduledError,
    LessonNotInVersionError,
    LessonOverProvisionedError,
    PublishedVersionDeleteError,
    RecordStatusError,
    RequirementNotInVersionError,
    PlacementRefusedError,
    ScheduleNotInVersionError,
    ScheduleVersionAlreadyScheduledError,
    SchoolStructureViolationError,
    SettingsLockedError,
    TargetRecordNotFoundError,
    TargetSemesterNotFoundError,
    TimetableLockedError,
)

app = FastAPI(title="Elementary School Timetable System")

# Task 29: the frontend (frontend/, a separate origin during local dev --
# Vite's default port) needs the browser to actually allow its requests
# through. allow_credentials=True + explicit origins (not "*") because the
# frontend sends the JWT in an Authorization header, not cookies, but
# credentials mode still requires a concrete origin list per the Fetch spec
# whenever allow_credentials is on.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(school_router)
app.include_router(grade_router)
app.include_router(subject_router)
app.include_router(room_router)
app.include_router(time_slot_router)
app.include_router(class_router)
app.include_router(academic_year_router)
app.include_router(semester_router)
app.include_router(semester_settings_router)
app.include_router(teacher_router)
app.include_router(grade_subject_requirement_router)
app.include_router(class_subject_requirement_router)
app.include_router(assignment_import_router)
app.include_router(combined_lesson_router)
app.include_router(lesson_router)
app.include_router(schedule_version_router)
app.include_router(schedule_router)
app.include_router(users_router)
app.include_router(me_router)

# Convention: every service-layer delete_xxx()/create_xxx()/update_xxx() that
# can hit a SQLAlchemy IntegrityError raises one of the three exceptions
# below instead (see app/services/exceptions.py) -- never HTTPException,
# since the service layer must stay independent of FastAPI. Routers should
# NOT catch these themselves; the global handlers here are the single place
# that translates them into HTTP responses, so every future router (for the
# other 10 tables) gets this behavior for free.


@app.exception_handler(DependentRecordsExistError)
def handle_dependent_records_exist(
    request: Request, exc: DependentRecordsExistError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        # delete_steps: what to delete first, in order (may be empty).
        content={"detail": "此資料仍被其他資料參照，無法刪除", "delete_steps": exc.steps},
    )


# A class used by 排課紀錄: the frontend offers 停用 instead of the steps.
@app.exception_handler(ClassInUseError)
def handle_class_in_use(request: Request, exc: ClassInUseError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": "此資料仍被其他資料參照，無法刪除",
            "code": "CLASS_IN_USE",
            "record_count": exc.record_count,
            "delete_steps": exc.steps,
        },
    )


@app.exception_handler(CombinedLessonRuleError)
def handle_combined_lesson_rule(
    request: Request, exc: CombinedLessonRuleError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(CombinedLessonInUseError)
def handle_combined_lesson_in_use(
    request: Request, exc: CombinedLessonInUseError
) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidLessonPatternError)
def handle_invalid_lesson_pattern(
    request: Request, exc: InvalidLessonPatternError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(InvalidTeacherPeriodsError)
def handle_invalid_teacher_periods(
    request: Request, exc: InvalidTeacherPeriodsError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(SchoolStructureViolationError)
def handle_school_structure_violation(
    request: Request, exc: SchoolStructureViolationError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(InvalidImportFileError)
def handle_invalid_import_file(request: Request, exc: InvalidImportFileError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(TeacherNotParticipatingError)
def handle_teacher_not_participating(
    request: Request, exc: TeacherNotParticipatingError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(InvalidReferenceError)
def handle_invalid_reference(
    request: Request, exc: InvalidReferenceError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "關聯的資料不存在，請確認外鍵欄位是否正確"},
    )


@app.exception_handler(DuplicateValueError)
def handle_duplicate_value(
    request: Request, exc: DuplicateValueError
) -> JSONResponse:
    # The message names what is wrong (services/integrity_messages.py).
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(LessonOverProvisionedError)
def handle_lesson_over_provisioned(
    request: Request, exc: LessonOverProvisionedError
) -> JSONResponse:
    detail = "部分需求的課程數量已超過每週節數上限，系統不會自動刪除，請人工確認後處理"
    if any(item.get("includes_fixed_lesson") for item in exc.over_provisioned):
        # Task 28: never let this fact go unmentioned -- a fixed lesson
        # being among the "excess" ones needs a human decision, not a
        # generic over-provisioning message that reads the same either way.
        detail += "。其中包含已手動固定時段的課程，需先手動處理"
    return JSONResponse(
        status_code=409,
        content={
            "detail": detail,
            "over_provisioned": exc.over_provisioned,
        },
    )


@app.exception_handler(SettingsLockedError)
def handle_settings_locked(request: Request, exc: SettingsLockedError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": "只有「尚未排課」的排課紀錄可以修改排課設定，"
            "請先在排課紀錄「複製此次排課設定」再修改"
        },
    )


@app.exception_handler(TimetableLockedError)
def handle_timetable_locked(request: Request, exc: TimetableLockedError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "課表不能直接修改，請先按「手動編輯課表」"},
    )


@app.exception_handler(RecordStatusError)
def handle_record_status(request: Request, exc: RecordStatusError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": exc.message})


@app.exception_handler(AccountStateError)
def handle_account_state(
    request: Request, exc: AccountStateError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(AccountPermissionError)
def handle_account_permission(
    request: Request, exc: AccountPermissionError
) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(ScheduleVersionAlreadyScheduledError)
def handle_schedule_version_already_scheduled(
    request: Request, exc: ScheduleVersionAlreadyScheduledError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": "只有「尚未排課」的排課紀錄可以自動排課，"
            "請先在排課紀錄「複製此次排課設定」再自動排課"
        },
    )


@app.exception_handler(PublishedVersionDeleteError)
def handle_published_version_delete(
    request: Request, exc: PublishedVersionDeleteError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "已發布的排課紀錄無法刪除"},
    )


@app.exception_handler(TargetSemesterNotFoundError)
def handle_target_semester_not_found(
    request: Request, exc: TargetSemesterNotFoundError
) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"detail": "目標學期不存在"},
    )


@app.exception_handler(CopyAcrossAcademicYearsError)
def handle_copy_across_academic_years(
    request: Request, exc: CopyAcrossAcademicYearsError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "目標學期與來源課表不在同一學年，無法複製"},
    )


@app.exception_handler(CopySourceInconsistentError)
def handle_copy_source_inconsistent(
    request: Request, exc: CopySourceInconsistentError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "來源課表含有不屬於這筆排課紀錄的課程，無法複製"},
    )


@app.exception_handler(TargetRecordNotFoundError)
def handle_target_record_not_found(
    request: Request, exc: TargetRecordNotFoundError
) -> JSONResponse:
    # Covers every subclass (reassign-teacher, move-lesson, swap-lessons).
    # Same English detail the corresponding routers' own 404s use, so the
    # frontend's translation table already covers it.
    return JSONResponse(
        status_code=404,
        content={"detail": exc.detail},
    )


@app.exception_handler(RequirementNotInVersionError)
def handle_requirement_not_in_version(
    request: Request, exc: RequirementNotInVersionError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "此排課需求不屬於這筆排課紀錄"},
    )


@app.exception_handler(InactiveTeacherAssignmentError)
def handle_inactive_teacher_assignment(
    request: Request, exc: InactiveTeacherAssignmentError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "無法指派已停用的老師"},
    )


@app.exception_handler(InactiveRoomAssignmentError)
def handle_inactive_room_assignment(
    request: Request, exc: InactiveRoomAssignmentError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "無法指派已停用的教室"},
    )


@app.exception_handler(ScheduleNotInVersionError)
def handle_schedule_not_in_version(
    request: Request, exc: ScheduleNotInVersionError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "此堂課不屬於這份課表"},
    )


@app.exception_handler(CannotSwapWithSelfError)
def handle_cannot_swap_with_self(
    request: Request, exc: CannotSwapWithSelfError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "不能與自己對調"},
    )


@app.exception_handler(BlockAdjustmentRefusedError)
def handle_block_adjustment_refused(
    request: Request, exc: BlockAdjustmentRefusedError
) -> JSONResponse:
    # Task 89: `reason` is additive -- the frontend can tell the cases apart
    # (and match them to move-candidates' unavailable reasons).
    return JSONResponse(
        status_code=409,
        content={"detail": REFUSAL_MESSAGES[exc.reason], "reason": exc.reason},
    )


@app.exception_handler(PlacementRefusedError)
def handle_placement_refused(
    request: Request, exc: PlacementRefusedError
) -> JSONResponse:
    # Task 92: same {detail, reason} shape as a refused block move.
    return JSONResponse(
        status_code=409,
        content={"detail": PLACEMENT_REFUSAL_MESSAGES[exc.reason], "reason": exc.reason},
    )


@app.exception_handler(LessonNotInVersionError)
def handle_lesson_not_in_version(
    request: Request, exc: LessonNotInVersionError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "此課程不屬於這筆排課紀錄"},
    )


@app.exception_handler(LessonAlreadyScheduledError)
def handle_lesson_already_scheduled(
    request: Request, exc: LessonAlreadyScheduledError
) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "此課程在該課表已有排課紀錄，請改用移動"},
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
