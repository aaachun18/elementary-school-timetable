// 精靈 教師設定: a teacher taken out of the record also leaves every 科目需求
// naming them as 指定老師 -- the backend makes those 不指定 in the same save
// (services/semester_settings.py). Before saving, the wizard lists them and
// asks. Pure, no React.

import type { ConfirmText } from "./confirmText";
import { CANCEL_LABEL } from "./confirmText";

export interface AssignedRequirement {
  id: number;
  class_id: number;
  subject_id: number;
  required_teacher_id?: number | null;
}

export interface WithdrawnAssignment {
  requirementId: number;
  teacherId: number;
  classId: number;
  subjectId: number;
}

// Requirements whose 指定老師 is not among the teachers being saved.
export function withdrawnAssignments(
  requirements: readonly AssignedRequirement[],
  keptTeacherIds: ReadonlySet<number>,
): WithdrawnAssignment[] {
  return requirements
    .filter(
      (requirement) =>
        requirement.required_teacher_id !== undefined &&
        requirement.required_teacher_id !== null &&
        !keptTeacherIds.has(requirement.required_teacher_id),
    )
    .map((requirement) => ({
      requirementId: requirement.id,
      teacherId: requirement.required_teacher_id as number,
      classId: requirement.class_id,
      subjectId: requirement.subject_id,
    }));
}

export interface AssignmentNames {
  teacher: (teacherId: number) => string;
  className: (classId: number) => string;
  subject: (subjectId: number) => string;
}

// 「王老師：三年一班自然科學、三年二班自然科學」 per teacher, in the order
// the teachers first appear.
function linesByTeacher(items: readonly WithdrawnAssignment[], names: AssignmentNames): string[] {
  const byTeacher = new Map<number, string[]>();
  for (const item of items) {
    const list = byTeacher.get(item.teacherId) ?? [];
    list.push(`${names.className(item.classId)}${names.subject(item.subjectId)}`);
    byTeacher.set(item.teacherId, list);
  }
  return [...byTeacher.entries()].map(([teacherId, list]) => `${names.teacher(teacherId)}：${list.join("、")}`);
}

// null: nothing would change, save without asking.
export function withdrawnAssignmentsConfirm(
  items: readonly WithdrawnAssignment[],
  names: AssignmentNames,
): ConfirmText | null {
  if (items.length === 0) {
    return null;
  }
  return {
    title: "取消參與的老師有指定的課",
    message:
      `下列 ${items.length} 個科目需求的指定老師不再參與這次排課，儲存後會改為「不指定」` +
      `（之後可以在「科目需求」重新指定）。${linesByTeacher(items, names).join("；")}`,
    confirmLabel: "儲存並改為不指定",
    cancelLabel: CANCEL_LABEL,
    tone: "primary",
  };
}
