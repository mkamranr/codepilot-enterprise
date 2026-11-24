import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RolesTab, UsersTab } from "@/features/admin/AccessPages";
import { AuditTab, exportUrl } from "@/features/admin/AuditPages";
import { SecurityPolicyForm } from "@/features/admin/SecurityPolicyForm";
import type { AdminRole, AdminUser, RolesResponse } from "@/features/admin/securityTypes";
import { SessionsDialog } from "@/features/auth/SessionsDialog";
import { me, mockApi, renderRoute } from "./utils";

const ADMIN_PERMS = ["users.view", "users.manage", "projects.view", "tasks.view", "audit.view", "settings.view"];
const ME = me(ADMIN_PERMS, { id: "u-admin", username: "ann", role: "admin", role_display_name: "Admin" });
const CATALOGUE = [
  { name: "projects.view", group: "Projects", label: "View projects", description: "Browse projects.", sensitive: false },
  { name: "tasks.view", group: "Tasks", label: "View tasks", description: "See tasks.", sensitive: false },
  { name: "audit.view", group: "Administration", label: "View audit log", description: "Read the audit log.", sensitive: true },
  { name: "settings.manage", group: "Administration", label: "Manage settings", description: "Change settings.", sensitive: true },
];
const role = (o: Partial<AdminRole>): AdminRole => ({ id: "r1", name: "viewer", display_name: "Viewer", description: null, permissions: ["projects.view"], is_system: true, user_count: 2, editable: true, deletable: false, read_only_reason: null, ...o });
const ROLES: RolesResponse = { permissions: CATALOGUE.map((c) => c.name), catalogue: CATALOGUE, roles: [
  role({ id: "r0", name: "super_admin", display_name: "Super Admin", permissions: CATALOGUE.map((c) => c.name), editable: false, read_only_reason: "The Super Admin role always has all permissions.", user_count: 1 }),
  role({}),
  role({ id: "r2", name: "release_manager", display_name: "Release manager", is_system: false, deletable: true, user_count: 0, permissions: ["projects.view", "tasks.view"] }),
] };
const user = (o: Partial<AdminUser>): AdminUser => ({ id: "u2", username: "dave", full_name: "Dave Dev", email: "dave@corp.test", avatar_url: null, role: "viewer", role_display_name: "Viewer", is_active: true, is_local: false, locked_until: null, active_sessions: 2, last_login_at: new Date().toISOString(), created_at: null, ...o });

describe("admin security screens", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("edits a role's permissions without offering ones the admin lacks", async () => {
    const u = userEvent.setup();
    const { calls } = mockApi({ "/api/v1/auth/me": ME, "GET /api/v1/admin/roles": ROLES, "PUT /api/v1/admin/roles/r1": role({ permissions: ["projects.view", "audit.view"] }) });
    renderRoute(<RolesTab />);
    await u.click(await screen.findByRole("button", { name: /Viewer/ }));
    expect(screen.getByRole("checkbox", { name: "Manage settings" })).toBeDisabled(); // not held by the admin
    await u.click(screen.getByRole("checkbox", { name: "View audit log" }));
    expect(screen.getByText("+ audit.view")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: /Save role/ }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ display_name: "Viewer", description: "", permissions: ["audit.view", "projects.view"] }));
    // super admin is read-only with an explanation
    await u.click(screen.getByRole("button", { name: /Super Admin/ }));
    expect(screen.getByText(/always has all permissions/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save role/ })).not.toBeInTheDocument();
  });

  it("creates a custom role with a derived key", async () => {
    const u = userEvent.setup();
    const { calls } = mockApi({ "/api/v1/auth/me": ME, "GET /api/v1/admin/roles": ROLES, "POST /api/v1/admin/roles": role({ id: "r9", name: "qa_lead", display_name: "QA lead", is_system: false }) });
    renderRoute(<RolesTab />);
    await u.click(await screen.findByRole("button", { name: /New role/ }));
    const dialog = await screen.findByRole("dialog");
    await u.type(within(dialog).getByPlaceholderText("Release manager"), "QA lead");
    await u.click(within(dialog).getByRole("button", { name: "Create role" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ name: "qa_lead", display_name: "QA lead", permissions: ["projects.view", "tasks.view"] }));
  });

  it("confirms before disabling a user and shows lock state", async () => {
    const u = userEvent.setup();
    const { calls } = mockApi({
      "/api/v1/auth/me": ME, "GET /api/v1/admin/roles": ROLES,
      "GET /api/v1/admin/users": { items: [user({}), user({ id: "u3", username: "lou", full_name: "Lou", locked_until: new Date(Date.now() + 600_000).toISOString(), is_local: true }), user({ id: "u-admin", username: "ann", full_name: "Ann" })], total: 3, page: 1, per_page: 25, next_page: null },
      "PUT /api/v1/admin/users/u2": user({ is_active: false }),
      "POST /api/v1/admin/users/u3/unlock": user({ id: "u3" }),
    });
    renderRoute(<UsersTab />);
    expect(await screen.findByText(/Locked until/)).toBeInTheDocument();
    expect(screen.getByText("Local account")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Disable/ })).toHaveLength(2); // not for the admin's own row
    await u.click(screen.getAllByRole("button", { name: /Disable/ })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/signed out immediately/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    await u.click(within(dialog).getByRole("button", { name: "Disable" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ is_active: false }));
    await u.click(screen.getByRole("button", { name: /Unlock/ }));
    await vi.waitFor(() => expect(calls.some((c) => c.path === "/api/v1/admin/users/u3/unlock")).toBe(true));
  });

  it("filters the audit log and exports with the same filters", async () => {
    const u = userEvent.setup();
    const { fetchMock } = mockApi({ "GET /api/v1/admin/audit-logs": { items: [{ id: "a1", created_at: "2026-11-24T10:00:00Z", action: "auth.login_failed", user: null, outcome: "failure", resource_type: "session", resource_id: null, ip_address: "203.0.113.9", metadata: { username: "bob" } }], total: 1, page: 1, per_page: 50, next_page: null } });
    renderRoute(<AuditTab />);
    expect(await screen.findByText("auth.login_failed")).toBeInTheDocument();
    await u.selectOptions(screen.getByLabelText("Outcome"), "failure");
    await u.selectOptions(screen.getByLabelText("Action"), "auth.");
    await vi.waitFor(() => {
      const last = new URL(String(fetchMock.mock.calls.at(-1)?.[0]), "http://localhost");
      expect(last.searchParams.get("outcome")).toBe("failure");
      expect(last.searchParams.get("action")).toBe("auth.");
    });
    const csv = screen.getByRole("link", { name: /CSV/ });
    expect(csv.getAttribute("href")).toContain("outcome=failure");
    expect(csv.getAttribute("href")).toContain("format=csv");
    expect(exportUrl({ q: "", action: "", outcome: "", user: "", date_from: "2026-11-01", date_to: "" }, "json")).toMatch(/format=json&date_from=2026-1[01]-/);
  });

  it("saves the security policy from the structured form", async () => {
    const u = userEvent.setup();
    const effective = { secret_scanning_enabled: true, network_access_policy: "deny", protected_branch_patterns: ["main"], sensitive_file_patterns: [".env"], dependency_file_patterns: [], migration_patterns: [], security_path_patterns: [], allowed_group_paths: [], allowed_project_ids: [], max_file_size_kb: 512, max_repository_size_mb: 500, max_concurrent_tasks_per_user: 3, require_approval_dependency_changes: true, require_approval_migrations: true, require_approval_security_changes: true, restrict_autonomous_execution: true };
    const { calls } = mockApi({ "GET /api/v1/admin/security-policies": { settings: effective, effective, defaults: effective }, "PUT /api/v1/admin/security-policies": { settings: effective, effective, defaults: effective } });
    renderRoute(<SecurityPolicyForm canManage />);
    await u.selectOptions(await screen.findByLabelText("Sandbox network access"), "approval");
    await u.type(screen.getByLabelText("Protected branches"), "\nrelease/*");
    await u.type(screen.getByLabelText("Allowed GitLab project ids"), "42\nabc\n7");
    await u.click(screen.getByRole("button", { name: /Save security policy/ }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({
      network_access_policy: "approval", protected_branch_patterns: ["main", "release/*"], allowed_project_ids: [42, 7], secret_scanning_enabled: true }));
  });

  it("lets users sign out their other sessions", async () => {
    const u = userEvent.setup();
    const sessions = [
      { id: "s1", ip_address: "10.0.0.5", user_agent: "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0", created_at: "2026-11-24T08:00:00Z", last_seen_at: "2026-11-24T10:00:00Z", expires_at: "2026-11-24T20:00:00Z", current: true },
      { id: "s2", ip_address: "10.0.0.9", user_agent: "Mozilla/5.0 (X11; Linux) Firefox/121.0", created_at: "2026-11-23T08:00:00Z", last_seen_at: "2026-11-23T10:00:00Z", expires_at: "2026-11-23T20:00:00Z", current: false },
    ];
    const { calls } = mockApi({ "GET /api/v1/auth/sessions": sessions, "POST /api/v1/auth/sessions/revoke-others": { revoked: 1 } });
    renderRoute(<SessionsDialog open onOpenChange={() => {}} />);
    expect(await screen.findByText("Chrome on Windows")).toBeInTheDocument();
    expect(screen.getByText("Firefox on Linux")).toBeInTheDocument();
    expect(screen.getByText("This session")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "End session" })).toHaveLength(1);
    await u.click(screen.getByRole("button", { name: /Sign out other sessions \(1\)/ }));
    await vi.waitFor(() => expect(calls.some((c) => c.path === "/api/v1/auth/sessions/revoke-others")).toBe(true));
  });
});
