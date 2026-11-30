import type { RequiredTeacherItem } from "./classSubjectRequirement";

// 匯入任課分配 -- POST /schedule-versions/{id}/assignment-import/preview
// (backend/app/schemas/assignment_import.py). Nothing is saved by it.

export interface AssignmentOverwrite {
  class_name: string;
  previous_teacher_name: string;
}

export interface AssignmentImportRow {
  // The Excel row number (header = 1).
  row_number: number;
  teacher_name: string;
  subject_name: string;
  classes_text: string;
  status: "ok" | "error";
  // Why the row can't be imported (status "error").
  messages: string[];
  // The classes the row assigns (status "ok").
  class_names: string[];
  overwrites: AssignmentOverwrite[];
}

export interface AssignmentImportPreview {
  rows: AssignmentImportRow[];
  // The batch for PATCH /class-subject-requirements/required-teachers;
  // empty whenever a row has an error (a file is imported whole or not at all).
  items: RequiredTeacherItem[];
  error_count: number;
  overwrite_count: number;
}
