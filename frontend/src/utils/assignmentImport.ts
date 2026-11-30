// The wizard's 「匯入任課分配」 (科目需求 step): texts and row tones for the
// preview of an uploaded .xlsx. Pure, no React; the backend decides what
// is wrong with each row (services/assignment_import/service.py).

import type { AssignmentImportPreview, AssignmentImportRow } from "../types/assignmentImport";

export const IMPORT_ASSIGNMENTS_LABEL = "匯入任課分配（Excel）";
export const TEMPLATE_FILENAME = "任課分配範本.xlsx";

export type ImportRowTone = "error" | "overwrite" | "ok";

export function importRowTone(row: AssignmentImportRow): ImportRowTone {
  if (row.status === "error") {
    return "error";
  }
  return row.overwrites.length > 0 ? "overwrite" : "ok";
}

// What the row does, or why it can't, in one line.
export function importRowDetail(row: AssignmentImportRow): string {
  if (row.status === "error") {
    return row.messages.join("；");
  }
  const classes = row.class_names.join("、");
  if (row.overwrites.length === 0) {
    return classes;
  }
  const replaced = row.overwrites
    .map((item) => `${item.class_name}（原為${item.previous_teacher_name || "其他老師"}）`)
    .join("、");
  return `${classes}；將取代：${replaced}`;
}

export function canImport(preview: AssignmentImportPreview): boolean {
  return preview.error_count === 0 && preview.items.length > 0;
}

export function importSummaryText(preview: AssignmentImportPreview): string {
  if (preview.error_count > 0) {
    return `有 ${preview.error_count} 列需要修正，請改好檔案後重新上傳（全部正確才能匯入）`;
  }
  const parts = [`共 ${preview.rows.length} 列、${preview.items.length} 個班級科目可匯入`];
  if (preview.overwrite_count > 0) {
    parts.push(`其中 ${preview.overwrite_count} 個會取代原本的老師`);
  }
  return parts.join("，");
}

export function importResultText(savedCount: number): string {
  return `已匯入 ${savedCount} 個班級科目的指定老師`;
}
