import { describe, expect, it } from "vitest";
import type { AssignmentImportPreview, AssignmentImportRow } from "../types/assignmentImport";
import {
  canImport,
  importResultText,
  importRowDetail,
  importRowTone,
  importSummaryText,
} from "./assignmentImport";

function row(overrides: Partial<AssignmentImportRow> = {}): AssignmentImportRow {
  return {
    row_number: 2,
    teacher_name: "陳老師",
    subject_name: "自然科學",
    classes_text: "301-302",
    status: "ok",
    messages: [],
    class_names: ["三年一班", "三年二班"],
    overwrites: [],
    ...overrides,
  };
}

function preview(overrides: Partial<AssignmentImportPreview> = {}): AssignmentImportPreview {
  return {
    rows: [row()],
    items: [
      { id: 1, required_teacher_id: 7 },
      { id: 2, required_teacher_id: 7 },
    ],
    error_count: 0,
    overwrite_count: 0,
    ...overrides,
  };
}

describe("importRowTone", () => {
  it("is error for a row with errors", () => {
    expect(importRowTone(row({ status: "error", messages: ["找不到老師"] }))).toBe("error");
  });

  it("is overwrite when the row replaces a teacher", () => {
    expect(
      importRowTone(row({ overwrites: [{ class_name: "三年二班", previous_teacher_name: "王老師" }] })),
    ).toBe("overwrite");
  });

  it("is ok otherwise", () => {
    expect(importRowTone(row())).toBe("ok");
  });
});

describe("importRowDetail", () => {
  it("joins the error messages", () => {
    expect(importRowDetail(row({ status: "error", messages: ["找不到老師「X」", "找不到科目「Y」"] }))).toBe(
      "找不到老師「X」；找不到科目「Y」",
    );
  });

  it("lists the classes", () => {
    expect(importRowDetail(row())).toBe("三年一班、三年二班");
  });

  it("names the replaced teachers", () => {
    expect(
      importRowDetail(
        row({ overwrites: [{ class_name: "三年二班", previous_teacher_name: "王老師" }] }),
      ),
    ).toBe("三年一班、三年二班；將取代：三年二班（原為王老師）");
  });
});

describe("canImport / importSummaryText", () => {
  it("allows a clean preview", () => {
    expect(canImport(preview())).toBe(true);
    expect(importSummaryText(preview())).toBe("共 1 列、2 個班級科目可匯入");
  });

  it("mentions overwrites", () => {
    expect(importSummaryText(preview({ overwrite_count: 1 }))).toBe(
      "共 1 列、2 個班級科目可匯入，其中 1 個會取代原本的老師",
    );
  });

  it("refuses a preview with errors", () => {
    const withErrors = preview({ error_count: 2, items: [] });
    expect(canImport(withErrors)).toBe(false);
    expect(importSummaryText(withErrors)).toContain("有 2 列需要修正");
  });

  it("refuses a preview with nothing to import", () => {
    expect(canImport(preview({ items: [] }))).toBe(false);
  });
});

describe("importResultText", () => {
  it("counts the saved requirements", () => {
    expect(importResultText(5)).toBe("已匯入 5 個班級科目的指定老師");
  });
});
