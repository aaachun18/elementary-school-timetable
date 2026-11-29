// The wizard's 「批次指定老師」 (科目需求 step): one teacher for one subject in
// many classes at once -- e.g. 陳老師 teaches 自然 in 301-309 -- instead of
// picking the teacher class by class. Pure, no React; the backend checks
// every item again and saves them in one transaction.

import type { RequiredTeacherItem } from "../types/classSubjectRequirement";

export interface AssignRequirement {
  id: number;
  class_id: number;
  subject_id: number;
  required_teacher_id?: number | null;
  is_locked: boolean;
}

export interface TeacherAssignPlan {
  // What to send: only requirements whose teacher actually changes.
  items: RequiredTeacherItem[];
  // Picked classes that have no requirement of this subject (nothing to set).
  missingClassIds: number[];
  // Picked classes whose requirement is locked (already scheduled).
  lockedClassIds: number[];
  // Picked classes that already had ANOTHER teacher -- replaced.
  overwrittenClassIds: number[];
  // Picked classes that already had this teacher.
  unchangedClassIds: number[];
}

export function planTeacherAssignment({
  requirements,
  classIds,
  subjectId,
  teacherId,
}: {
  requirements: readonly AssignRequirement[];
  classIds: readonly number[];
  subjectId: number;
  // null: clear the teacher (不指定).
  teacherId: number | null;
}): TeacherAssignPlan {
  const plan: TeacherAssignPlan = {
    items: [],
    missingClassIds: [],
    lockedClassIds: [],
    overwrittenClassIds: [],
    unchangedClassIds: [],
  };
  for (const classId of new Set(classIds)) {
    const requirement = requirements.find((item) => item.class_id === classId && item.subject_id === subjectId);
    if (requirement === undefined) {
      plan.missingClassIds.push(classId);
      continue;
    }
    if (requirement.is_locked) {
      plan.lockedClassIds.push(classId);
      continue;
    }
    const current = requirement.required_teacher_id ?? null;
    if (current === teacherId) {
      plan.unchangedClassIds.push(classId);
      continue;
    }
    if (current !== null) {
      plan.overwrittenClassIds.push(classId);
    }
    plan.items.push({ id: requirement.id, required_teacher_id: teacherId });
  }
  return plan;
}

// The subjects offered: those at least one of the given classes has a
// requirement of, so picking one never leaves every class 「無此科目」.
export function assignableSubjectIds(
  requirements: readonly AssignRequirement[],
  classIds: readonly number[],
): Set<number> {
  const picked = new Set(classIds);
  return new Set(requirements.filter((item) => picked.has(item.class_id)).map((item) => item.subject_id));
}

export const BATCH_ASSIGN_LABEL = "批次指定老師";

// 「已指定 9 個班級（其中 2 班原本是其他老師）」.
export function assignResultText(plan: TeacherAssignPlan): string {
  const parts = [`已指定 ${plan.items.length} 個班級`];
  if (plan.overwrittenClassIds.length > 0) {
    parts.push(`其中 ${plan.overwrittenClassIds.length} 班原本是其他老師`);
  }
  return parts.length === 1 ? parts[0] : `${parts[0]}（${parts.slice(1).join("，")}）`;
}
