import { describe, expect, it } from "vitest";
import {
  withdrawnAssignments,
  withdrawnAssignmentsConfirm,
  type AssignedRequirement,
  type AssignmentNames,
} from "./withdrawnTeachers";

const requirements: AssignedRequirement[] = [
  { id: 1, class_id: 31, subject_id: 5, required_teacher_id: 7 },
  { id: 2, class_id: 32, subject_id: 5, required_teacher_id: 7 },
  { id: 3, class_id: 31, subject_id: 6, required_teacher_id: 8 },
  { id: 4, class_id: 31, subject_id: 9, required_teacher_id: null },
  { id: 5, class_id: 32, subject_id: 6, required_teacher_id: 9 },
];

const names: AssignmentNames = {
  teacher: (id) => ({ 7: "陳老師", 9: "林老師" })[id] ?? "?",
  className: (id) => ({ 31: "三年一班", 32: "三年二班" })[id] ?? "?",
  subject: (id) => ({ 5: "自然科學", 6: "英語文" })[id] ?? "?",
};

describe("withdrawnAssignments", () => {
  it("lists the requirements whose teacher is no longer kept", () => {
    const items = withdrawnAssignments(requirements, new Set([8]));

    expect(items.map((item) => item.requirementId)).toEqual([1, 2, 5]);
    expect(items[0]).toEqual({ requirementId: 1, teacherId: 7, classId: 31, subjectId: 5 });
  });

  it("is empty when every assigned teacher is kept", () => {
    expect(withdrawnAssignments(requirements, new Set([7, 8, 9]))).toEqual([]);
  });

  it("ignores requirements without a teacher", () => {
    expect(withdrawnAssignments([requirements[3]], new Set())).toEqual([]);
  });
});

describe("withdrawnAssignmentsConfirm", () => {
  it("is null when nothing changes", () => {
    expect(withdrawnAssignmentsConfirm([], names)).toBeNull();
  });

  it("groups the classes by teacher", () => {
    const confirm = withdrawnAssignmentsConfirm(withdrawnAssignments(requirements, new Set([8])), names);

    expect(confirm).not.toBeNull();
    expect(confirm?.message).toContain("下列 3 個科目需求");
    expect(confirm?.message).toContain("陳老師：三年一班自然科學、三年二班自然科學；林老師：三年二班英語文");
    expect(confirm?.confirmLabel).toBe("儲存並改為不指定");
  });
});
