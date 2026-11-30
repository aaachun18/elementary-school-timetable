"""Reading an 任課分配 .xlsx -- plain functions, no database, no FastAPI.

The file has one row per teacher and subject:

    | 教師   | 科目     | 班級              |
    | 陳○○  | 自然科學 | 301-309           |
    | 林○○  | 英語文   | 301,303、三年五班 |

read_rows() turns the sheet into RawRow values (text only, nothing looked
up); parse_class_expression() turns a 班級 cell into ClassCode / ClassName
references. Matching them against the record's teachers, subjects and
classes is services/assignment_import/service.py's job.

A class code is three digits: the year as people see it (1-9, 高中 1-3)
and the class's position in its grade's name list, e.g. 301 = 三年一班 /
三年甲班 (see school_structure.class_name_options).
"""

import re
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.services.exceptions import InvalidImportFileError

TEACHER_HEADER = "教師"
SUBJECT_HEADER = "科目"
CLASSES_HEADER = "班級"
HEADERS = (TEACHER_HEADER, SUBJECT_HEADER, CLASSES_HEADER)

# The sheet read when the workbook has one by this name (the template's
# first sheet); otherwise the workbook's first sheet.
SHEET_NAME = "任課分配"

MAX_FILE_BYTES = 1024 * 1024  # 1 MB -- a whole school is a few hundred rows
MAX_DATA_ROWS = 2000

# An old Excel 97-2003 (.xls) file starts with the OLE2 signature.
_XLS_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

EMPTY_FILE_MESSAGE = "檔案是空的"
TOO_LARGE_MESSAGE = "檔案太大（上限 1 MB）"
XLS_MESSAGE = "這是舊版 Excel（.xls）檔案，請在 Excel 用「另存新檔」存成 .xlsx 再上傳"
NOT_XLSX_MESSAGE = "無法讀取檔案，請上傳 Excel 活頁簿（.xlsx）"
TOO_MANY_ROWS_MESSAGE = f"資料超過 {MAX_DATA_ROWS} 列，請分成多個檔案匯入"
NO_DATA_MESSAGE = "檔案裡沒有任何任課資料"


@dataclass(frozen=True)
class RawRow:
    """One data row as typed in the sheet (normalized text)."""

    row_number: int  # the Excel row number, header = 1
    teacher: str
    subject: str
    classes: str


@dataclass(frozen=True)
class ClassCode:
    """301 -> ClassCode(year=3, number=1)."""

    year: int
    number: int

    @property
    def text(self) -> str:
        return f"{self.year}{self.number:02d}"


@dataclass(frozen=True)
class ClassName:
    """A class written by its full name, e.g. 三年五班."""

    name: str


ClassRef = ClassCode | ClassName


class ClassExpressionError(ValueError):
    """A 班級 cell that can't be read; the message is Chinese text for the
    user."""


def normalize_text(value: object) -> str:
    """A cell value as trimmed text: full-width digits and symbols become
    half-width (NFKC), a whole-number float (301.0) becomes "301", an
    empty cell becomes ""."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return unicodedata.normalize("NFKC", str(value)).strip()


# --- The workbook ---


def read_rows(file_bytes: bytes) -> list[RawRow]:
    """Every non-empty data row of the sheet. InvalidImportFileError (the
    file as a whole is unusable) when it is empty, too large, not an
    .xlsx, lacks a header, or has too many rows."""
    if not file_bytes:
        raise InvalidImportFileError(EMPTY_FILE_MESSAGE)
    if len(file_bytes) > MAX_FILE_BYTES:
        raise InvalidImportFileError(TOO_LARGE_MESSAGE)
    if file_bytes.startswith(_XLS_SIGNATURE):
        raise InvalidImportFileError(XLS_MESSAGE)
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, KeyError) as exc:
        raise InvalidImportFileError(NOT_XLSX_MESSAGE) from exc
    try:
        sheet = (
            workbook[SHEET_NAME] if SHEET_NAME in workbook.sheetnames else workbook.worksheets[0]
        )
        return _rows_of(list(sheet.iter_rows(values_only=True)))
    finally:
        workbook.close()


def _rows_of(values: list[tuple[object, ...]]) -> list[RawRow]:
    if not values:
        raise InvalidImportFileError(_missing_headers_message(list(HEADERS)))
    columns = _header_columns(values[0])
    rows: list[RawRow] = []
    for index, cells in enumerate(values[1:], start=2):
        row = RawRow(
            row_number=index,
            teacher=_cell(cells, columns[TEACHER_HEADER]),
            subject=_cell(cells, columns[SUBJECT_HEADER]),
            classes=_cell(cells, columns[CLASSES_HEADER]),
        )
        if not (row.teacher or row.subject or row.classes):
            continue  # a blank line
        rows.append(row)
        if len(rows) > MAX_DATA_ROWS:
            raise InvalidImportFileError(TOO_MANY_ROWS_MESSAGE)
    if not rows:
        raise InvalidImportFileError(NO_DATA_MESSAGE)
    return rows


def _header_columns(header: tuple[object, ...]) -> dict[str, int]:
    """Header text -> column index, for the three headers (any order,
    extra columns ignored)."""
    found: dict[str, int] = {}
    for index, value in enumerate(header):
        text = normalize_text(value)
        if text in HEADERS and text not in found:
            found[text] = index
    missing = [name for name in HEADERS if name not in found]
    if missing:
        raise InvalidImportFileError(_missing_headers_message(missing))
    return found


def _missing_headers_message(missing: list[str]) -> str:
    names = "、".join(f"「{name}」" for name in missing)
    return f"第 1 列缺少欄位標題 {names}（需要：教師、科目、班級）"


def _cell(cells: tuple[object, ...], column: int) -> str:
    return normalize_text(cells[column]) if column < len(cells) else ""


# --- The 班級 cell ---

_SEPARATORS = re.compile(r"[,、;\s]+")
_RANGE_SYMBOLS = re.compile(r"\s*[-~–—]\s*")
_CODE = re.compile(r"^(\d)(\d{2})$")
_CODE_RANGE = re.compile(r"^(\d)(\d{2})-(\d)(\d{2})$")
_DIGITS_ONLY = re.compile(r"^[\d-]+$")

EMPTY_CLASSES_MESSAGE = "班級欄是空的"


def parse_class_expression(text: str) -> list[ClassRef]:
    """「301-303、三年五班」 -> [301, 302, 303, 三年五班], duplicates
    dropped, order kept. ClassExpressionError for a malformed code."""
    normalized = _RANGE_SYMBOLS.sub("-", normalize_text(text))
    tokens = [token for token in _SEPARATORS.split(normalized) if token]
    if not tokens:
        raise ClassExpressionError(EMPTY_CLASSES_MESSAGE)
    refs: list[ClassRef] = []
    for token in tokens:
        for ref in _parse_token(token):
            if ref not in refs:
                refs.append(ref)
    return refs


def _parse_token(token: str) -> list[ClassRef]:
    code = _CODE.match(token)
    if code:
        return [_class_code(token, int(code.group(1)), int(code.group(2)))]
    code_range = _CODE_RANGE.match(token)
    if code_range:
        return _class_range(token, *(int(part) for part in code_range.groups()))
    if _DIGITS_ONLY.match(token):
        raise ClassExpressionError(
            f"看不懂班級「{token}」：請用三位數代碼（例如 301）或區間（例如 301-309）"
        )
    return [ClassName(token)]


def _class_code(token: str, year: int, number: int) -> ClassCode:
    if year == 0 or number == 0:
        raise ClassExpressionError(f"班級代碼「{token}」不正確：年級和班號都從 1 開始")
    return ClassCode(year, number)


def _class_range(
    token: str, first_year: int, first_number: int, last_year: int, last_number: int
) -> list[ClassRef]:
    if first_year != last_year:
        raise ClassExpressionError(f"班級區間「{token}」跨了年級，請分成兩段（例如 301-309, 401-405）")
    _class_code(token, first_year, first_number)
    _class_code(token, last_year, last_number)
    if first_number > last_number:
        raise ClassExpressionError(f"班級區間「{token}」的起點大於終點")
    return [ClassCode(first_year, number) for number in range(first_number, last_number + 1)]
