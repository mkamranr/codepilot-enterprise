import { describe, expect, it } from "vitest";
import { keysForEvent, mergeEvents, taskKeys } from "@/hooks/useTaskEventStream";
import { event } from "./utils";

describe("mergeEvents", () => {
  it("orders by sequence and ignores replayed duplicates", () => {
    const merged = mergeEvents([event(1, "task.created", "a"), event(3, "x", "c")], [event(2, "y", "b"), event(3, "x", "c")]);
    expect(merged.map((e) => e.sequence)).toEqual([1, 2, 3]);
  });
});

describe("keysForEvent", () => {
  it("maps event types to the resources they invalidate", () => {
    expect(keysForEvent("t1", "code.changed")).toContainEqual(taskKeys.changes("t1"));
    expect(keysForEvent("t1", "test.completed")).toContainEqual(taskKeys.tests("t1"));
    expect(keysForEvent("t1", "review.completed")).toContainEqual(taskKeys.review("t1"));
    const approval = keysForEvent("t1", "approval.required");
    expect(approval).toContainEqual(taskKeys.task("t1"));
    expect(approval).toContainEqual(taskKeys.plan("t1"));
    expect(approval).toContainEqual(["approvals"]);
    expect(keysForEvent("t1", "agent.started")).toContainEqual(taskKeys.agents("t1"));
    expect(keysForEvent("t1", "task.progress_updated")).toEqual([taskKeys.task("t1")]);
  });
});
