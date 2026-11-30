import { apiClient } from "./client";
import type { AssignmentImportPreview } from "../types/assignmentImport";

// 匯入任課分配 (.xlsx) for one 排課紀錄. Saving the preview's items goes
// through updateRequiredTeachers() (api/classSubjectRequirements.ts).

function baseUrl(versionId: number): string {
  return `/api/v1/schedule-versions/${versionId}/assignment-import`;
}

// The template, filled with the record's own teachers, subjects and class codes.
export async function downloadAssignmentTemplate(versionId: number): Promise<Blob> {
  const response = await apiClient.get<Blob>(`${baseUrl(versionId)}/template`, {
    responseType: "blob",
  });
  return response.data;
}

// Reads the uploaded file and reports, row by row, what importing it would do.
export async function previewAssignmentImport(
  versionId: number,
  file: File,
): Promise<AssignmentImportPreview> {
  const form = new FormData();
  form.append("file", file);
  const response = await apiClient.post<AssignmentImportPreview>(`${baseUrl(versionId)}/preview`, form);
  return response.data;
}
