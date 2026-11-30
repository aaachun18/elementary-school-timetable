import { useState, type ChangeEvent, type ReactElement } from "react";
import { downloadAssignmentTemplate, previewAssignmentImport } from "../../api/assignmentImport";
import { updateRequiredTeachers } from "../../api/classSubjectRequirements";
import { extractApiErrorMessage } from "../../constants/errorMessages";
import type { AssignmentImportPreview } from "../../types/assignmentImport";
import type { ClassSubjectRequirement } from "../../types/classSubjectRequirement";
import {
  IMPORT_ASSIGNMENTS_LABEL,
  TEMPLATE_FILENAME,
  canImport,
  importRowDetail,
  importRowTone,
  importSummaryText,
  type ImportRowTone,
} from "../../utils/assignmentImport";
import ConfirmDialog from "../ConfirmDialog";
import {
  BUTTON_SECONDARY_SM,
  ERROR_TEXT,
  HELP_TEXT,
  LABEL,
  NOTICE,
  SUCCESS_TEXT,
  TABLE,
  TABLE_HEAD_ROW,
  TABLE_WRAPPER,
  TD,
  TH,
} from "../../styles/ui";

const ROW_TONE_CLASS: Record<ImportRowTone, string> = {
  error: "bg-red-50",
  overwrite: "bg-amber-50",
  ok: "",
};

const DETAIL_TONE_CLASS: Record<ImportRowTone, string> = {
  error: "text-red-700",
  overwrite: "text-amber-800",
  ok: "",
};

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

// 精靈 科目需求's 「匯入任課分配（Excel）」: download the template, upload
// the filled file, check the row-by-row preview (errors red, replaced
// teachers amber), then import -- only when no row has an error. The
// preview saves nothing; 匯入 sends its items to the same one-transaction
// batch as 「批次指定老師」, which checks them again.
export default function AssignmentImportDialog({
  versionId,
  onSaved,
  onClose,
}: {
  versionId: number;
  onSaved: (saved: ClassSubjectRequirement[]) => void;
  onClose: () => void;
}): ReactElement {
  const [preview, setPreview] = useState<AssignmentImportPreview | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [isReading, setIsReading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleDownload(): Promise<void> {
    setError(null);
    try {
      saveBlob(await downloadAssignmentTemplate(versionId), TEMPLATE_FILENAME);
    } catch (caught) {
      setError(extractApiErrorMessage(caught));
    }
  }

  async function handleFile(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    // Let the same file be picked again after it has been fixed.
    event.target.value = "";
    if (file === undefined) {
      return;
    }
    setFileName(file.name);
    setPreview(null);
    setError(null);
    setIsReading(true);
    try {
      setPreview(await previewAssignmentImport(versionId, file));
    } catch (caught) {
      setError(extractApiErrorMessage(caught));
    } finally {
      setIsReading(false);
    }
  }

  async function handleConfirm(): Promise<void> {
    if (preview === null || !canImport(preview)) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      onSaved(await updateRequiredTeachers(preview.items));
    } catch (caught) {
      setError(extractApiErrorMessage(caught));
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <ConfirmDialog
      open
      wide
      title={IMPORT_ASSIGNMENTS_LABEL}
      confirmLabel={preview !== null && canImport(preview) ? `匯入 ${preview.items.length} 個班級科目` : "匯入"}
      tone="primary"
      busy={isSaving}
      busyLabel="匯入中…"
      confirmDisabled={preview === null || !canImport(preview) || isReading}
      onConfirm={() => void handleConfirm()}
      onCancel={onClose}
    >
      <p className={HELP_TEXT}>
        用 Excel 一次指定全校的任課老師：一列填一位老師的一個科目，班級可寫 301、301-309 或完整班名。
        上傳後會先預覽，全部正確才能匯入。
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => void handleDownload()} className={BUTTON_SECONDARY_SM}>
          下載範本
        </button>
        <label className="flex flex-wrap items-center gap-2">
          <span className={LABEL}>上傳檔案（.xlsx）</span>
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={(event) => void handleFile(event)}
            disabled={isReading || isSaving}
            className="text-sm"
          />
        </label>
      </div>
      {isReading && <p className="text-sm text-gray-500">讀取 {fileName} 中…</p>}
      {preview !== null && (
        <>
          <p className={preview.error_count > 0 ? `${NOTICE} mb-2` : `${SUCCESS_TEXT} mb-2`} role="status">
            {importSummaryText(preview)}
          </p>
          <div className={`${TABLE_WRAPPER} max-h-80 overflow-y-auto`}>
            <table className={TABLE}>
              <thead>
                <tr className={TABLE_HEAD_ROW}>
                  <th className={TH}>列</th>
                  <th className={TH}>教師</th>
                  <th className={TH}>科目</th>
                  <th className={TH}>班級</th>
                  <th className={TH}>結果</th>
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row) => {
                  const tone = importRowTone(row);
                  return (
                    <tr key={row.row_number} className={ROW_TONE_CLASS[tone]}>
                      <td className={TD}>{row.row_number}</td>
                      <td className={TD}>{row.teacher_name}</td>
                      <td className={TD}>{row.subject_name}</td>
                      <td className={TD}>{row.classes_text}</td>
                      <td className={`${TD} ${DETAIL_TONE_CLASS[tone]}`}>{importRowDetail(row)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
      {error !== null && (
        <p role="alert" className={ERROR_TEXT}>
          {error}
        </p>
      )}
    </ConfirmDialog>
  );
}
