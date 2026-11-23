import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TaskDetailsPage from "@/features/tasks/details/TaskDetailsPage";
import { DEV_PERMISSIONS, MockEventSource, event, makeTask, me, mockApi, renderRoute } from "./utils";

const PLAN = {
  plan: {
    summary: "Clamp discount percentage to 0..100.",
    steps: [
      { step: 1, description: "Clamp percent in apply_discount", files: ["billing/discounts.py"], expected_result: "" },
      { step: 2, description: "Add regression test", files: ["tests/test_discounts.py"], expected_result: "" },
    ],
    risks: ["Callers relying on negative totals"], acceptance_criteria: [], test_strategy: "",
  },
  version: 1, versions: [{ version: 1, updated_at: "2026-11-23T10:01:00Z" }], approvals: [],
};

function setup(task = makeTask(), permissions = DEV_PERMISSIONS) {
  let currentTask = task;
  const api = mockApi({
    "/api/v1/auth/me": me(permissions),
    "/api/v1/tasks/t1": () => currentTask,
    "/api/v1/tasks/t1/events": [event(1, "task.created", "Task created"), event(2, "agent.completed", "Planning Agent completed", { agent: "planning_agent" })],
    "/api/v1/tasks/t1/agents": [{ id: "x1", agent: "planning_agent", stage: "planning", iteration: 1, model: "qwen2.5-coder-32b", prompt_version: 1, status: "completed", tokens_input: 1200, tokens_output: 400, duration_ms: 5100, retry_count: 0, error: null, started_at: "2026-11-23T10:00:30Z", completed_at: "2026-11-23T10:00:35Z" }],
    "/api/v1/tasks/t1/artifacts": {
      issue_analysis: { kind: "issue_analysis", iteration: 1, updated_at: "", content: { problem_statement: "Discounts above 100% produce negative totals.", verified_facts: ["apply_discount does not validate percent"], assumptions: ["Negative percentages are invalid"], investigation_confidence: "high" } },
    },
    "/api/v1/tasks/t1/plan": PLAN,
    "POST /api/v1/approvals/a1/approve": () => { currentTask = { ...currentTask, status: "coding", pending_approval: null }; return { id: "a1" }; },
  });
  const view = renderRoute(<TaskDetailsPage />, { path: "/tasks/:taskId", route: "/tasks/t1" });
  return { ...api, ...view, setTask: (t: typeof currentTask) => { currentTask = t; } };
}

describe("TaskDetailsPage", () => {
  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal("EventSource", MockEventSource);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("renders header, workflow timeline, execution details and the approval banner", async () => {
    setup();
    expect(await screen.findByRole("heading", { name: "Fix negative invoice totals" })).toBeInTheDocument();
    expect(screen.getAllByText("Awaiting approval").length).toBeGreaterThan(0);
    const timeline = screen.getByRole("list", { name: "Workflow stages" });
    expect(within(timeline).getByText("Plan Approval")).toBeInTheDocument();
    expect(within(timeline).getByText("Approve implementation plan v1")).toBeInTheDocument();
    expect(within(timeline).getAllByRole("button")).toHaveLength(11);
    expect(screen.getByRole("status")).toHaveTextContent("checkpoint saved");
    expect(await screen.findByText("qwen2.5-coder-32b")).toBeInTheDocument(); // execution panel model
    // investigation separates verified facts from assumptions
    expect(await screen.findByText("apply_discount does not validate percent")).toBeInTheDocument();
    expect(screen.getByText("Negative percentages are invalid")).toBeInTheDocument();
  });

  it("subscribes to the live stream and appends events to the log", async () => {
    const user = userEvent.setup();
    setup();
    await screen.findByRole("heading", { name: "Fix negative invoice totals" });
    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    expect(MockEventSource.instances[0]!.url).toBe("/api/v1/tasks/t1/events/stream?after=2");
    await user.click(screen.getByRole("tab", { name: /Logs/ }));
    act(() => MockEventSource.instances[0]!.emit(event(3, "agent.started", "Coding Agent started (qwen)", { agent: "coding_agent" })));
    expect(await screen.findByText("Coding Agent started (qwen)")).toBeInTheDocument();
    // replaying the same sequence does not duplicate it
    act(() => MockEventSource.instances[0]!.emit(event(3, "agent.started", "Coding Agent started (qwen)", { agent: "coding_agent" })));
    expect(screen.getAllByText("Coding Agent started (qwen)")).toHaveLength(1);
  });

  it("approves the plan from the Plan tab and records an audit comment", async () => {
    const user = userEvent.setup();
    const { calls } = setup();
    await screen.findByRole("heading", { name: "Fix negative invoice totals" });
    await user.click(screen.getByRole("tab", { name: /Plan/ }));
    expect(await screen.findByText("Clamp percent in apply_discount")).toBeInTheDocument();
    const approveButtons = screen.getAllByRole("button", { name: /^Approve$/ });
    await user.click(approveButtons[0]!);
    await user.type(await screen.findByRole("textbox", { name: /Comment/ }), "Looks right");
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/approvals/a1/approve")).toBe(true));
    const body = calls.find((c) => c.path === "/api/v1/approvals/a1/approve")!.body as { comment: string; edited_plan: unknown };
    expect(body).toEqual({ comment: "Looks right", edited_plan: null });
  });

  it("sends the edited plan when the reviewer edits steps before approving", async () => {
    const user = userEvent.setup();
    const { calls } = setup();
    await screen.findByRole("heading", { name: "Fix negative invoice totals" });
    await user.click(screen.getByRole("tab", { name: /Plan/ }));
    await user.click(await screen.findByRole("button", { name: /Edit plan/ }));
    const step2 = screen.getByRole("textbox", { name: "Step 2 description" });
    await user.clear(step2);
    await user.type(step2, "Add regression tests for 100% and 150%");
    await user.click(screen.getByRole("button", { name: /Approve edited plan/ }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/approvals/a1/approve")).toBe(true));
    const body = calls.find((c) => c.path === "/api/v1/approvals/a1/approve")!.body as { edited_plan: { steps: { description: string }[] } };
    expect(body.edited_plan.steps[1]!.description).toBe("Add regression tests for 100% and 150%");
  });

  it("hides approval actions from users without the permission", async () => {
    setup(makeTask(), ["projects.view", "tasks.view", "reviews.view"]);
    await screen.findByRole("heading", { name: "Fix negative invoice totals" });
    expect(screen.queryByRole("button", { name: /^Approve$/ })).not.toBeInTheDocument();
  });

  it("shows failure details and offers retry from the checkpoint", async () => {
    setup(makeTask({ status: "failed", pending_approval: null, error: { code: "execution_error", message: "Sandbox worker unavailable", retryable: true, stage: "testing" } }));
    expect(await screen.findByText("Sandbox worker unavailable")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry from checkpoint/ })).toBeInTheDocument();
    expect(MockEventSource.instances).toHaveLength(0); // terminal-ish task: no live stream
  });
});
