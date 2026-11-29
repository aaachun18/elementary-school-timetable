import { useState, type ReactElement } from "react";
import { updateRequiredTeachers } from "../../api/classSubjectRequirements";
import { extractApiErrorMessage } from "../../constants/errorMessages";
import type { Class } from "../../types/class";
import type { ClassSubjectRequirement } from "../../types/classSubjectRequirement";
import type { Grade } from "../../types/grade";
import type { Subject } from "../../types/subject";
import type { Choice } from "../../utils/choiceSelect";
import {
  BATCH_ASSIGN_LABEL,
  assignableSubjectIds,
  planTeacherAssignment,
  type TeacherAssignPlan,
} from "../../utils/requiredTeacherAssign";
import { sortBySubject } from "../../utils/subjectOrder";
import ChoiceSelect from "../ChoiceSelect";
import ConfirmDialog from "../ConfirmDialog";
import { BUTTON_GHOST_SM, CHECKBOX, ERROR_TEXT, HELP_TEXT, LABEL, NOTICE, SELECT } from "../../styles/ui";

// 精靈 科目需求's 「批次指定老師」: pick a teacher and a subject, tick the
// classes (a grade at a time with 「全選」), and every ticked class's
// requirement of that subject gets the teacher -- e.g. 陳老師 教 301-309 的
// 自然 in one go. What will happen (replaced / missing / locked) is listed
// before saving (utils/requiredTeacherAssign.ts); saved in one transaction.
export default function BatchAssignTeacherDialog({
  grades,
  classes,
  subjects,
  teachers,
  requirements,
  onSaved,
  onClose,
}: {
  grades: readonly Grade[];
  classes: readonly Class[];
  subjects: readonly Subject[];
  teachers: readonly Choice[];
  requirements: readonly ClassSubjectRequirement[];
  onSaved: (saved: ClassSubjectRequirement[], plan: TeacherAssignPlan) => void;
  onClose: () => void;
}): ReactElement {
  const [teacherId, setTeacherId] = useState<number | null>(null);
  const [subjectId, setSubjectId] = useState<number | null>(null);
  const [classIds, setClassIds] = useState<ReadonlySet<number>>(new Set());
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const allClassIds = classes.map((item) => item.id);
  const offeredSubjects = sortBySubject(
    subjects.filter((subject) => assignableSubjectIds(requirements, allClassIds).has(subject.id)),
    (subject) => subject.name,
  );
  const className = new Map(classes.map((item) => [item.id, item.name]));
  const plan =
    subjectId === null || teacherId === null
      ? null
      : planTeacherAssignment({ requirements, classIds: [...classIds], subjectId, teacherId });

  function toggle(ids: readonly number[], checked: boolean): void {
    setClassIds((previous) => {
      const next = new Set(previous);
      ids.forEach((id) => (checked ? next.add(id) : next.delete(id)));
      return next;
    });
  }

  function names(ids: readonly number[]): string {
    return ids.map((id) => className.get(id) ?? "").join("、");
  }

  async function handleConfirm(): Promise<void> {
    if (plan === null || plan.items.length === 0) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      onSaved(await updateRequiredTeachers(plan.items), plan);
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
      title={BATCH_ASSIGN_LABEL}
      confirmLabel={plan === null ? "指定" : `指定 ${plan.items.length} 個班級`}
      tone="primary"
      busy={isSaving}
      busyLabel="儲存中…"
      confirmDisabled={plan === null || plan.items.length === 0}
      onConfirm={() => void handleConfirm()}
      onCancel={onClose}
    >
      <p className={HELP_TEXT}>選一位老師與科目，再勾選要由他任教的班級，一次完成指定。</p>
      <div className="mb-3 grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          <span className={LABEL}>老師</span>
          <ChoiceSelect
            value={teacherId}
            choices={teachers}
            noneLabel="請選擇老師"
            onChange={setTeacherId}
            ariaLabel="批次指定的老師"
            searchable
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className={LABEL}>科目</span>
          <select
            value={subjectId ?? ""}
            onChange={(event) => setSubjectId(event.target.value === "" ? null : Number(event.target.value))}
            className={`${SELECT} w-full`}
          >
            <option value="">請選擇科目</option>
            {offeredSubjects.map((subject) => (
              <option key={subject.id} value={subject.id}>
                {subject.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <fieldset className="mb-3 flex flex-col gap-2">
        <legend className={LABEL}>班級（已選 {classIds.size} 班）</legend>
        {grades.map((grade) => {
          const gradeClasses = classes.filter((item) => item.grade_id === grade.id);
          if (gradeClasses.length === 0) {
            return null;
          }
          const gradeIds = gradeClasses.map((item) => item.id);
          const allPicked = gradeIds.every((id) => classIds.has(id));
          return (
            <div key={grade.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="w-16 shrink-0 text-sm font-medium text-gray-700">{grade.name}</span>
              <button type="button" onClick={() => toggle(gradeIds, !allPicked)} className={BUTTON_GHOST_SM}>
                {allPicked ? "全不選" : "全選"}
              </button>
              {gradeClasses.map((item) => (
                <label key={item.id} className="flex items-center gap-1 text-sm">
                  <input
                    type="checkbox"
                    checked={classIds.has(item.id)}
                    onChange={(event) => toggle([item.id], event.target.checked)}
                    className={CHECKBOX}
                  />
                  {item.name}
                </label>
              ))}
            </div>
          );
        })}
      </fieldset>
      {plan !== null && classIds.size > 0 && (
        <div className="flex flex-col gap-1">
          {plan.overwrittenClassIds.length > 0 && (
            <p className={NOTICE}>會取代原本的老師：{names(plan.overwrittenClassIds)}</p>
          )}
          {plan.missingClassIds.length > 0 && (
            <p className={NOTICE}>這些班級沒有此科目，會略過：{names(plan.missingClassIds)}</p>
          )}
          {plan.lockedClassIds.length > 0 && (
            <p className={NOTICE}>已鎖定無法修改，會略過：{names(plan.lockedClassIds)}</p>
          )}
          {plan.unchangedClassIds.length > 0 && (
            <p className="text-sm text-gray-500">已經是這位老師：{names(plan.unchangedClassIds)}</p>
          )}
        </div>
      )}
      {error !== null && (
        <p role="alert" className={ERROR_TEXT}>
          {error}
        </p>
      )}
    </ConfirmDialog>
  );
}
