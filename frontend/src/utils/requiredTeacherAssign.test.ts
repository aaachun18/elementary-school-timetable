import { describe, expect, it } from "vitest";
import {
  assignResultText,
  assignableSubjectIds,
  planTeacherAssignment,
  type AssignRequirement,
} from "./requiredTeacherAssign";

const SCIENCE = 7;
const ENGLISH = 8;
const CHEN = 100;
const LIN = 200;

function requirement(id: number, classId: number, subjectId: number, teacherId: number | null = null, isLocked = false): AssignRequirement {
  return { id, class_id: classId, subject_id: subjectId, required_teacher_id: teacherId, is_locked: isLocked };
}

describe("planTeacherAssignment", () => {
  it("assigns the teacher to every picked class with the subject", () => {
    const requirements = [requirement(1, 301, SCIENCE), requirement(2, 302, SCIENCE), requirement(3, 303, SCIENCE)];

    const plan = planTeacherAssignment({ requirements, classIds: [301, 302, 303], subjectId: SCIENCE, teacherId: CHEN });

    expect(plan.items).toEqual([
      { id: 1, required_teacher_id: CHEN },
      { id: 2, required_teacher_id: CHEN },
      { id: 3, required_teacher_id: CHEN },
    ]);
    expect(plan.overwrittenClassIds).toEqual([]);
  });

  it("only touches the picked subject", () => {
    const requirements = [requirement(1, 301, SCIENCE), requirement(2, 301, ENGLISH)];

    const plan = planTeacherAssignment({ requirements, classIds: [301], subjectId: SCIENCE, teacherId: CHEN });

    expect(plan.items).toEqual([{ id: 1, required_teacher_id: CHEN }]);
  });

  it("reports overwritten, unchanged, missing and locked classes", () => {
    const requirements = [
      requirement(1, 301, SCIENCE, LIN),
      requirement(2, 302, SCIENCE, CHEN),
      requirement(3, 303, SCIENCE, null, true),
      requirement(4, 304, ENGLISH),
    ];

    const plan = planTeacherAssignment({ requirements, classIds: [301, 302, 303, 304], subjectId: SCIENCE, teacherId: CHEN });

    expect(plan.items).toEqual([{ id: 1, required_teacher_id: CHEN }]);
    expect(plan.overwrittenClassIds).toEqual([301]);
    expect(plan.unchangedClassIds).toEqual([302]);
    expect(plan.lockedClassIds).toEqual([303]);
    expect(plan.missingClassIds).toEqual([304]);
  });

  it("clears the teacher with null and ignores a class picked twice", () => {
    const requirements = [requirement(1, 301, SCIENCE, LIN), requirement(2, 302, SCIENCE)];

    const plan = planTeacherAssignment({ requirements, classIds: [301, 301, 302], subjectId: SCIENCE, teacherId: null });

    expect(plan.items).toEqual([{ id: 1, required_teacher_id: null }]);
    expect(plan.unchangedClassIds).toEqual([302]);
  });
});

describe("assignableSubjectIds", () => {
  it("lists subjects of the picked classes only", () => {
    const requirements = [requirement(1, 301, SCIENCE), requirement(2, 401, ENGLISH)];

    expect(assignableSubjectIds(requirements, [301])).toEqual(new Set([SCIENCE]));
  });
});

describe("assignResultText", () => {
  it("mentions replaced teachers", () => {
    const requirements = [requirement(1, 301, SCIENCE, LIN), requirement(2, 302, SCIENCE)];
    const plan = planTeacherAssignment({ requirements, classIds: [301, 302], subjectId: SCIENCE, teacherId: CHEN });

    expect(assignResultText(plan)).toBe("已指定 2 個班級（其中 1 班原本是其他老師）");
  });

  it("is short when nothing was replaced", () => {
    const plan = planTeacherAssignment({ requirements: [requirement(1, 301, SCIENCE)], classIds: [301], subjectId: SCIENCE, teacherId: CHEN });

    expect(assignResultText(plan)).toBe("已指定 1 個班級");
  });
});
