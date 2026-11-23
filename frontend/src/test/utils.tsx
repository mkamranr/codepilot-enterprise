import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import type { Me, Task, TaskEvent } from "@/lib/types";

type Handler = (url: URL, init?: RequestInit) => unknown;

/** Requests no route matched; src/test/setup.ts fails the test if any remain (catches frontend/backend path drift). */
export const unmatchedRequests: string[] = [];

/** Routes fetch() calls to handlers keyed by "METHOD /api/v1/path" (path without query). */
export function mockApi(routes: Record<string, unknown | Handler>) {
  const calls: { method: string; path: string; body?: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    calls.push({ method, path: url.pathname, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const key = `${method} ${url.pathname}`;
    const route = routes[key] ?? routes[url.pathname];
    if (route === undefined) unmatchedRequests.push(key);
    if (route === undefined) return new Response(JSON.stringify({ error: { code: "not_mocked", message: key } }), { status: 404 });
    const body = typeof route === "function" ? (route as Handler)(url, init) : route;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, calls };
}

export class MockEventSource {
  static instances: MockEventSource[] = [];
  static readonly CLOSED = 2;
  readyState = 1;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  constructor(public url: string) {
    MockEventSource.instances.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  emit(event: TaskEvent) {
    this.onmessage?.({ data: JSON.stringify(event) });
  }
  close() {
    this.readyState = 2;
  }
}

export function renderRoute(ui: ReactElement, { path = "/", route = "/" }: { path?: string; route?: string } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    qc,
    ...render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[route]}>
          <Routes><Route path={path} element={ui} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

export const me = (permissions: string[], overrides: Partial<Me> = {}): Me => ({
  id: "u1", username: "jdoe", full_name: "Jane Doe", email: "jane@example.com", avatar_url: null, role: "developer",
  role_display_name: "Developer", permissions, organization_id: "o1", preferences: {},
  gitlab_accounts: [{ instance_id: "i1", instance_name: "Corp GitLab", gitlab_username: "jdoe", scopes: ["api"], token_expires_at: null, connected_at: "2026-11-23T10:00:00Z" }],
  ...overrides,
});

export const DEV_PERMISSIONS = ["projects.view", "tasks.create", "tasks.view", "tasks.cancel", "tasks.approve_plan", "tasks.approve_changes", "tasks.approve_mr", "reviews.view"];

const stage = (key: string, label: string, status: string, extra: Record<string, unknown> = {}) => ({ key, label, status, ...extra });

export function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: "t1", title: "Fix negative invoice totals", description: "Cap discounts at 100%.", task_type: "bug_fix",
    execution_mode: "supervised", status: "awaiting_approval", progress: 40, current_stage: "plan_approval", current_agent: null,
    project: { id: "p1", gitlab_project_id: 42, name: "billing-service", path_with_namespace: "platform/billing-service", web_url: "https://gitlab.test/platform/billing-service" },
    issue: { iid: 7, title: "Discount above 100%", web_url: "https://gitlab.test/platform/billing-service/-/issues/7" },
    base_branch: "main", working_branch: null, expected_outcome: null, additional_instructions: null,
    acceptance_criteria: ["Discounts above 100% produce a total of 0"], settings: { max_coding_iterations: 3, require_plan_approval: true },
    summary: null, error: null,
    stages: [
      stage("repository_analysis", "Repository Analysis", "completed", { started_at: "2026-11-23T10:00:00Z", completed_at: "2026-11-23T10:00:20Z" }),
      stage("issue_investigation", "Issue Investigation", "completed"),
      stage("architecture", "Architecture", "completed"),
      stage("planning", "Implementation Planning", "completed", { detail: "2 steps" }),
      stage("plan_approval", "Plan Approval", "awaiting", { detail: "Approve implementation plan v1" }),
      stage("branch", "Branch Creation", "pending"), stage("coding", "Coding", "pending"), stage("testing", "Testing", "pending"),
      stage("review", "Code Review", "pending"), stage("mr_approval", "MR Approval", "pending"), stage("merge_request", "Merge Request", "pending"),
    ] as Task["stages"],
    tokens: { input: 1200, output: 400, budget: 2_000_000 }, coding_iterations: 0, cancel_requested: false,
    created_by: "jdoe", user_id: "u1", created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:01:00Z",
    queued_at: "2026-11-23T10:00:00Z", execution_started_at: "2026-11-23T10:00:01Z", execution_completed_at: null,
    last_event_sequence: 12,
    pending_approval: {
      id: "a1", task_id: "t1", approval_type: "implementation_plan", status: "pending", title: "Approve implementation plan v1",
      priority: "normal", payload: { plan_version: 1, steps: 2 }, comments: null, decision: null,
      requested_at: "2026-11-23T10:01:00Z", resolved_at: null, requested_by: null,
    },
    merge_request: null,
    ...overrides,
  };
}

export const event = (sequence: number, type: string, message: string, extra: Partial<TaskEvent> = {}): TaskEvent => ({
  id: `e${sequence}`, sequence, task_id: "t1", event: type, level: "info", agent: null, stage: null, message, data: {},
  timestamp: "2026-11-23T10:00:00Z", ...extra,
});
