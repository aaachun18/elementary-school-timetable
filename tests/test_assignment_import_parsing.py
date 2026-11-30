from io import BytesIO

import pytest
from openpyxl import Workbook

from app.services.assignment_import.parsing import (
    MAX_DATA_ROWS,
    MAX_FILE_BYTES,
    NO_DATA_MESSAGE,
    NOT_XLSX_MESSAGE,
    SHEET_NAME,
    TOO_LARGE_MESSAGE,
    TOO_MANY_ROWS_MESSAGE,
    XLS_MESSAGE,
    ClassCode,
    ClassExpressionError,
    ClassName,
    RawRow,
    parse_class_expression,
    read_rows,
)
from app.services.exceptions import InvalidImportFileError

# 匯入任課分配: reading the .xlsx and its 班級 cells -- no database.


def xlsx(rows: list[list[object]], *, title: str | None = None) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    if title is not None:
        sheet.title = title
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --- 班級 ---


def test_a_single_code() -> None:
    assert parse_class_expression("301") == [ClassCode(3, 1)]


def test_a_range_of_codes() -> None:
    assert parse_class_expression("301-303") == [ClassCode(3, 1), ClassCode(3, 2), ClassCode(3, 3)]


def test_codes_and_names_mixed_with_commas_and_enumeration_commas() -> None:
    assert parse_class_expression("301,303、三年五班") == [
        ClassCode(3, 1),
        ClassCode(3, 3),
        ClassName("三年五班"),
    ]


def test_full_width_digits_symbols_and_spaces() -> None:
    assert parse_class_expression(" ３０１ － ３０２ ， ４１０ ") == [
        ClassCode(3, 1),
        ClassCode(3, 2),
        ClassCode(4, 10),
    ]


def test_tilde_is_a_range_too() -> None:
    assert parse_class_expression("501~502") == [ClassCode(5, 1), ClassCode(5, 2)]


def test_duplicates_are_dropped_in_order() -> None:
    assert parse_class_expression("302,301-302") == [ClassCode(3, 2), ClassCode(3, 1)]


def test_a_range_across_grades_is_refused() -> None:
    with pytest.raises(ClassExpressionError, match="跨了年級"):
        parse_class_expression("301-405")


def test_a_reversed_range_is_refused() -> None:
    with pytest.raises(ClassExpressionError, match="起點大於終點"):
        parse_class_expression("309-301")


@pytest.mark.parametrize("text", ["300", "001", "301-300"])
def test_year_or_number_zero_is_refused(text: str) -> None:
    with pytest.raises(ClassExpressionError, match="從 1 開始"):
        parse_class_expression(text)


@pytest.mark.parametrize("text", ["31", "3001", "301-9"])
def test_other_digits_are_refused(text: str) -> None:
    with pytest.raises(ClassExpressionError, match="看不懂"):
        parse_class_expression(text)


def test_an_empty_cell_is_refused() -> None:
    with pytest.raises(ClassExpressionError, match="空的"):
        parse_class_expression(" , 、 ")


# --- The workbook ---


def test_reads_rows_by_header_in_any_column_order() -> None:
    content = xlsx(
        [
            ["備註", "班級", "科目", "教師"],
            ["x", "301-302", "自然科學", " 陳老師 "],
            [None, None, None, None],
            ["", 401, "英語文", "林老師"],
        ]
    )

    assert read_rows(content) == [
        RawRow(row_number=2, teacher="陳老師", subject="自然科學", classes="301-302"),
        RawRow(row_number=4, teacher="林老師", subject="英語文", classes="401"),
    ]


def test_prefers_the_sheet_named_like_the_template() -> None:
    workbook = Workbook()
    first = workbook.active
    assert first is not None
    first.append(["說明"])
    data = workbook.create_sheet(SHEET_NAME)
    data.append(["教師", "科目", "班級"])
    data.append(["陳老師", "數學", "301"])
    buffer = BytesIO()
    workbook.save(buffer)

    assert [row.teacher for row in read_rows(buffer.getvalue())] == ["陳老師"]


def test_a_number_cell_read_as_float_keeps_its_digits() -> None:
    rows = read_rows(xlsx([["教師", "科目", "班級"], ["陳老師", "數學", 301.0]]))

    assert rows[0].classes == "301"


def test_missing_headers_are_named() -> None:
    with pytest.raises(InvalidImportFileError, match="「科目」、「班級」"):
        read_rows(xlsx([["教師", "姓名"], ["陳老師", "x"]]))


def test_a_sheet_without_data_is_refused() -> None:
    with pytest.raises(InvalidImportFileError, match=NO_DATA_MESSAGE):
        read_rows(xlsx([["教師", "科目", "班級"]]))


def test_too_many_rows_is_refused() -> None:
    rows: list[list[object]] = [["教師", "科目", "班級"]]
    rows += [["陳老師", "數學", "301"]] * (MAX_DATA_ROWS + 1)

    with pytest.raises(InvalidImportFileError, match=TOO_MANY_ROWS_MESSAGE):
        read_rows(xlsx(rows))


def test_exactly_the_row_limit_is_fine() -> None:
    rows: list[list[object]] = [["教師", "科目", "班級"]]
    rows += [["陳老師", "數學", "301"]] * MAX_DATA_ROWS

    assert len(read_rows(xlsx(rows))) == MAX_DATA_ROWS


def test_a_file_over_the_size_limit_is_refused() -> None:
    with pytest.raises(InvalidImportFileError, match=TOO_LARGE_MESSAGE):
        read_rows(b"x" * (MAX_FILE_BYTES + 1))


def test_an_old_xls_file_gets_its_own_message() -> None:
    with pytest.raises(InvalidImportFileError, match=XLS_MESSAGE):
        read_rows(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)


def test_a_non_excel_file_is_refused() -> None:
    with pytest.raises(InvalidImportFileError, match=NOT_XLSX_MESSAGE):
        read_rows("教師,科目,班級\n".encode())


def test_an_empty_file_is_refused() -> None:
    with pytest.raises(InvalidImportFileError, match="空的"):
        read_rows(b"")
