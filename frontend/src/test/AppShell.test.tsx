import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { CreateTaskDialog } from "@/features/tasks/CreateTaskDialog";
import { DEV_PERMISSIONS, me, mockApi, renderRoute } from "./utils";

const DASHBOARD = { metrics: { total_tasks: 0, active_tasks: 0, awaiting_approval: 2, completed: 0, failed: 0, merge_requests: 0, success_rate: null }, recent_tasks: [], active_executions: [], pending_approvals: [], recent_activity: [], project_activity: [] };

describe("role-gated navigation", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("hides administration for developers", async () => {
    mockApi({ "/api/v1/auth/me": me(DEV_PERMISSIONS), "/api/v1/dashboard/summary": DASHBOARD, "/api/v1/notifications": { unread: 0, items: [] } });
    renderRoute(<AppShell />);
    expect(await screen.findByText("Jane Doe")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Tasks/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Agents/ })).toBeInTheDocument();
    expect(screen.queryByText("Admin Settings")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Configuration/ })).not.toBeInTheDocument();
    expect(await screen.findByText("2")).toBeInTheDocument(); // pending approvals badge
  });

  it("shows administration for admins", async () => {
    mockApi({
      "/api/v1/auth/me": me([...DEV_PERMISSIONS, "settings.view", "settings.manage", "users.view", "audit.view"], { role: "admin", role_display_name: "Admin" }),
      "/api/v1/dashboard/summary": DASHBOARD, "/api/v1/notifications": { unread: 0, items: [] },
    });
    renderRoute(<AppShell />);
    await userEvent.setup().click(await screen.findByRole("button", { name: /Admin Settings/ }));
    expect(screen.getByRole("link", { name: /Configuration/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Integrations/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Users & Access/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Audit Logs/ })).toBeInTheDocument();
  });
});

describe("create task wizard", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("validates required fields and shows policy-locked approvals", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({
      "/api/v1/gitlab/projects/42/branches": { items: [{ name: "main", default: true, protected: true }], total: 1, page: 1, per_page: 50, next_page: null },
      "/api/v1/gitlab/projects/42/issues": { items: [], total: 0, page: 1, per_page: 50, next_page: null },
      "/api/v1/policies/effective": { workflow: { mandatory: ["require_mr_approval"], max_coding_iterations: 3, allowed_execution_modes: ["assisted", "supervised"], default_execution_mode: "supervised", branch_prefix: "ai-agent/" }, available_execution_modes: ["assisted", "supervised"], locked: ["require_mr_approval"], security: { protected_branch_patterns: ["main"], network_access_policy: "deny" } },
      "POST /api/v1/tasks": { id: "t9" },
    });
    renderRoute(<CreateTaskDialog trigger={<button>New task</button>} project={{ gitlab_project_id: 42, path_with_namespace: "platform/billing-service", default_branch: "main" }} />);
    await user.click(screen.getByRole("button", { name: "New task" }));
    await user.click(await screen.findByRole("button", { name: /Next/ }));
    expect(await screen.findByText("At least 3 characters")).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText(/Fix negative invoice totals/), "Fix negative totals");
    await user.click(screen.getByRole("button", { name: /Next/ }));   // -> Branch
    await user.click(await screen.findByRole("button", { name: /Next/ })); // -> Governance
    expect(await screen.findByText("Required by policy")).toBeInTheDocument();
    expect(screen.queryByText("autonomous")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Next/ }));   // -> Review
    await user.click(await screen.findByRole("button", { name: "Start task" }));
    const created = calls.find((c) => c.method === "POST" && c.path === "/api/v1/tasks");
    expect(created?.body).toMatchObject({ gitlab_project_id: 42, title: "Fix negative totals", base_branch: "main", options: { execution_mode: "supervised" } });
  });
});
