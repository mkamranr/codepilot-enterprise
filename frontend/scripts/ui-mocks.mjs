// Mock API responses for scripts/ui-preview.mjs. Shapes follow the real backend responses
// (see backend/tests/api/test_frontend_contract.py). Data is illustrative.
const now = Date.now();
const ago = (min) => new Date(now - min * 60_000).toISOString();
const day = (offset) => new Date(now - offset * 86_400_000).toISOString().slice(0, 10);

const me = {
  id: "u1", username: "sjohnson", full_name: "Sarah Johnson", email: "johnson@acme.com", avatar_url: null, role: "super_admin",
  role_display_name: "Super Admin", organization_id: "o1", organization_name: "Acme Corp", preferences: {},
  permissions: ["projects.view", "tasks.create", "tasks.view", "tasks.view_all", "tasks.cancel", "tasks.approve_plan", "tasks.approve_changes",
    "tasks.approve_mr", "reviews.view", "settings.view", "settings.manage", "users.view", "users.manage", "audit.view", "system.health_view"],
  gitlab_accounts: [{ instance_id: "i1", instance_name: "Acme GitLab", gitlab_username: "sjohnson", scopes: ["api", "read_user"], token_expires_at: null, connected_at: ago(9000) }],
};

const PROJECTS = [
  ["E-commerce Platform", "acme/ecommerce", "active", 42, { total: 18, active: 2, awaiting_approval: 0, completed: 14, failed: 2 }, 120],
  ["AI Recommendation Engine", "acme/recommend", "active", 43, { total: 20, active: 1, awaiting_approval: 0, completed: 13, failed: 1 }, 180],
  ["Mobile API Services", "acme/mobile-api", "needs_approval", 44, { total: 12, active: 0, awaiting_approval: 1, completed: 5, failed: 1 }, 300],
  ["Data Analytics Pipeline", "acme/analytics", "idle", 45, { total: 10, active: 0, awaiting_approval: 0, completed: 8, failed: 2 }, 1440],
  ["User Dashboard v2", "acme/dashboard", "active", 46, { total: 10, active: 1, awaiting_approval: 0, completed: 9, failed: 0 }, 1500],
  ["Notification Service", "acme/notifications", "idle", 47, { total: 6, active: 0, awaiting_approval: 0, completed: 6, failed: 0 }, 2900],
];
const stats = (t, m) => ({ ...t, success_rate: Math.round((t.completed / Math.max(1, t.completed + t.failed)) * 100), last_task_at: ago(m) });
const workspace = PROJECTS.map(([name, path, status, gid, t, m]) => ({
  id: `p${gid}`, gitlab_project_id: gid, name, path_with_namespace: path, description: `${name} service`, default_branch: "main",
  web_url: `https://gitlab.acme.com/${path}`, avatar_url: null, favorite: gid === 42, pinned: true, tasks: stats(t, m), status, last_activity_at: ago(m),
}));
const gitlabProject = (w) => ({
  gitlab_project_id: w.gitlab_project_id, id: w.id, name: w.name, path_with_namespace: w.path_with_namespace, namespace: "acme",
  description: w.gitlab_project_id === 42 ? "Enhance the shopping experience with AI-powered personalization." : w.description,
  visibility: "private", default_branch: "main", last_activity_at: w.last_activity_at, web_url: w.web_url, http_url_to_repo: `${w.web_url}.git`,
  avatar_url: null, access_level: 30, access_level_name: "Developer", indexed_at: null, favorite: w.favorite, pinned: true, tasks: w.tasks, status: w.status,
});
const pickerProjects = [
  { ...gitlabProject(workspace[0]), description: "A high-performance e-commerce platform" },
  { ...gitlabProject(workspace[0]), gitlab_project_id: 90, name: "recommendation", path_with_namespace: "acme/recommendation", description: "AI recommendation engine", pinned: false },
  { ...gitlabProject(workspace[0]), gitlab_project_id: 91, name: "mobile-api", path_with_namespace: "acme/mobile-api", description: "Mobile API services", pinned: false },
  { ...gitlabProject(workspace[0]), gitlab_project_id: 92, name: "billing", path_with_namespace: "acme/billing", description: "Billing and invoicing", pinned: false, access_level: 20, access_level_name: "Reporter" },
];

const AGENTS = [
  ["repository_analyzer", "Repository Analyzer", "Maps repository structure, languages, frameworks and conventions.", "healthy", 48, 98, 41_000],
  ["issue_investigator", "Issue Investigator", "Separates verified facts from assumptions in GitLab issues.", "healthy", 44, 96, 52_000],
  ["architecture_agent", "Architecture Agent", "Assesses design impact and risks before code is written.", "healthy", 39, 97, 63_000],
  ["planning_agent", "Planning Agent", "Produces step-by-step implementation plans for approval.", "busy", 46, 95, 71_000],
  ["coding_agent", "Frontend Developer Agent", "Specialized in UI development and frontend tasks.", "busy", 48, 96, 720_000],
  ["testing_agent", "Testing Agent", "Selects test commands and analyses failures in the sandbox.", "healthy", 51, 92, 180_000],
  ["review_agent", "Code Review Agent", "Reviews changes for correctness, security and maintainability.", "healthy", 47, 94, 95_000],
  ["gitlab_agent", "GitLab Integration Agent", "Creates branches, commits and merge requests with the user's token.", "offline", 40, 100, 4_000],
];
const daily = (seed) => Array.from({ length: 14 }, (_, i) => Math.max(0, Math.round(3 + 2 * Math.sin(i / 2 + seed) + (i % 4))));
const agents = AGENTS.map(([name, display_name, description, status, tasks, sr, avg], i) => ({
  id: `a${i}`, name, display_name, description, enabled: status !== "offline", status, uses_llm: name !== "gitlab_agent",
  model: name === "gitlab_agent" ? null : "qwen2.5-coder-32b-instruct", model_profile: "Qwen Coder 32B",
  current_tasks: status === "busy" ? [{ task_id: "t1", title: name === "coding_agent" ? "Implement responsive navigation menu" : "Add caching layer to product API",
    project: "acme/ecommerce", stage: name === "coding_agent" ? "coding" : "planning", iteration: 1, progress: name === "coding_agent" ? 70 : 35, status: "coding", started_at: ago(120) }] : [],
  stats: { executions: tasks * 2, completed: Math.round(tasks * 2 * sr / 100), failed: Math.round(tasks * 2 * (100 - sr) / 100), tasks_completed: tasks,
    success_rate: sr, avg_duration_ms: avg, tokens: tasks * 18_500, last_active_at: ago(5 + i * 7), daily: daily(i) },
}));

const series = Array.from({ length: 7 }, (_, i) => ({ date: day(6 - i), completed: [12, 19, 15, 24, 18, 28, 32][i], previous: [10, 14, 13, 17, 16, 20, 22][i] }));
const taskRow = (id, title, status, progress, project, agent, m) => ({ id, title, task_type: "feature", status, progress, execution_mode: "supervised", current_agent: agent,
  current_stage: null, project: { id: "p42", gitlab_project_id: 42, name: project.split("/")[1], path_with_namespace: project }, issue_iid: 128, created_by: "sjohnson", created_at: ago(m + 60), updated_at: ago(m) });
const rows = [
  taskRow("t1", "Implement responsive navigation menu", "coding", 70, "acme/ecommerce", "coding_agent", 3),
  taskRow("t2", "Add caching layer to product API", "planning", 35, "acme/ecommerce", "planning_agent", 12),
  taskRow("t3", "Fix API response format for orders", "awaiting_approval", 45, "acme/mobile-api", null, 40),
  taskRow("t4", "Personalized recommendations widget", "completed", 100, "acme/recommend", null, 120),
  taskRow("t5", "Migrate charts to new design tokens", "failed", 60, "acme/dashboard", null, 400),
];
const ev = (i, event, message, extra = {}) => ({ id: `e${i}`, sequence: i, task_id: "t1", event, level: "info", agent: null, stage: null, message, data: {}, timestamp: ago(i * 7), task_title: rows[i % rows.length].title, project: "acme/ecommerce", actor: null, ...extra });
const activity = [
  ev(1, "merge_request.created", "PR #1245 merged", { task_title: "Add personalized recommendations" }),
  ev(2, "agent.started", "Agent started", { task_title: "Implement caching layer", agent: "coding_agent" }),
  ev(3, "task.status_changed", "Task completed", { task_title: "Fix API response format" }),
  ev(4, "test.completed", "Tests passed (128 / 128)", { task_title: "Implement responsive navigation menu" }),
  ev(5, "approval.resolved", "Plan approved by Sarah Johnson", { task_title: "Add caching layer to product API" }),
];
const approval = { id: "a1", task_id: "t3", approval_type: "implementation_plan", status: "pending", title: "Approve implementation plan v1", priority: "normal",
  payload: { plan_version: 1, steps: 4 }, comments: null, decision: null, requested_at: ago(40), resolved_at: null, requested_by: null,
  task: { id: "t3", title: "Fix API response format for orders", status: "awaiting_approval", project: "acme/mobile-api", issue_iid: 77 } };

const stage = (key, label, status, extra = {}) => ({ key, label, status, ...extra });
const task = {
  ...rows[0], description: "Make the storefront navigation usable on small screens with full keyboard and screen-reader support.",
  project: { id: "p42", gitlab_project_id: 42, name: "ecommerce", path_with_namespace: "acme/ecommerce", web_url: "https://gitlab.acme.com/acme/ecommerce" },
  issue: { iid: 128, title: "Navigation unusable on mobile", web_url: "https://gitlab.acme.com/acme/ecommerce/-/issues/128" },
  base_branch: "main", working_branch: "ai-agent/128-responsive-navigation", expected_outcome: null, additional_instructions: null,
  acceptance_criteria: ["Menu collapses below 768px", "Fully keyboard accessible"], settings: { max_coding_iterations: 3 }, summary: null, error: null,
  stages: [stage("repository_analysis", "Repository Analysis", "completed", { started_at: ago(130), completed_at: ago(128) }), stage("issue_investigation", "Issue Investigation", "completed"),
    stage("architecture", "Architecture", "completed"), stage("planning", "Implementation Planning", "completed", { detail: "4 steps" }), stage("plan_approval", "Plan Approval", "completed", { detail: "Approved by Sarah Johnson" }),
    stage("branch", "Branch Creation", "completed"), stage("coding", "Coding", "running", { iteration: 1, started_at: ago(20) }), stage("testing", "Testing", "pending"),
    stage("review", "Code Review", "pending"), stage("mr_approval", "MR Approval", "pending"), stage("merge_request", "Merge Request", "pending")],
  tokens: { input: 182_000, output: 41_000, budget: 2_000_000 }, coding_iterations: 1, cancel_requested: false, user_id: "u1",
  queued_at: ago(131), execution_started_at: ago(130), execution_completed_at: null, last_event_sequence: 5, pending_approval: null, merge_request: null,
};

const page = (items) => ({ items, total: items.length, page: 1, per_page: 50, next_page: null });

export const routes = [
  [/^GET \/auth\/me$/, me],
  [/^GET \/notifications$/, { unread: 2, items: [{ id: "n1", type: "approval", title: "Plan awaiting your approval", body: "Fix API response format for orders", link: "/tasks/t3", read: false, created_at: ago(40) }] }],
  [/^GET \/dashboard\/summary$/, {
    metrics: { total_tasks: 76, active_tasks: 4, awaiting_approval: 1, completed: 55, failed: 6, merge_requests: 41, success_rate: 90.2 },
    recent_tasks: rows, active_executions: rows.slice(0, 2), pending_approvals: [approval], recent_activity: activity,
    project_activity: PROJECTS.map(([, path, , , t]) => ({ project: path, ...t })), period: "7d",
    period_metrics: { tasks_created: 34, tasks_completed: 28, avg_completion_seconds: 16_320, merge_requests: 21,
      trends: { tasks_created: 12, tasks_completed: 22, avg_completion_seconds: -8, merge_requests: 15 } },
    series, agent_status: { healthy: 5, busy: 2, offline: 1 },
  }],
  [/^GET \/agents$/, agents],
  [/^GET \/agents\/([a-z_]+)$/, (_u, m) => {
    const a = agents.find((x) => x.name === m[1]) ?? agents[4];
    return { ...a, configuration: { max_iterations: 3, max_tokens: null, timeout_seconds: 600, retry_limit: 2, allowed_tools: ["read_file", "write_file", "search_code"], required_approval: false, active_prompt_version: 3, model_profile_id: "m1", settings: {} },
      recent_executions: rows.slice(0, 4).map((r, i) => ({ id: `x${i}`, task_id: r.id, task_title: r.title, project: r.project.path_with_namespace, stage: "coding", iteration: 1, status: i === 0 ? "running" : i === 3 ? "failed" : "completed", model: a.model, tokens: 21_000 + i * 3000, duration_ms: 400_000 + i * 90_000, error: null, started_at: ago(i * 90 + 5) })) };
  }],
  [/^GET \/gitlab\/projects\/workspace$/, { items: workspace, counts: { all: 6, active: 3, needs_approval: 1, idle: 2, not_started: 0 } }],
  [/^GET \/gitlab\/projects$/, (u) => page(u.searchParams.get("per_page") === "20" && !u.searchParams.get("order_by") ? pickerProjects : workspace.map(gitlabProject))],
  [/^GET \/gitlab\/projects\/(\d+)$/, (_u, m) => gitlabProject(workspace.find((w) => String(w.gitlab_project_id) === m[1]) ?? workspace[0])],
  [/^GET \/gitlab\/projects\/\d+\/branches$/, page([{ name: "main", default: true, protected: true, merged: false, web_url: "", commit: { id: "a1", short_id: "a1b2c3d", title: "Merge branch 'feature/cart'", author_name: "Sam", committed_date: ago(200) } },
    { name: "develop", default: false, protected: true, merged: false, web_url: "", commit: { id: "b2", short_id: "b2c3d4e", title: "Update deps", author_name: "Sam", committed_date: ago(500) } }])],
  [/^GET \/gitlab\/projects\/\d+\/merge-requests$/, page([])],
  [/^GET \/gitlab\/projects\/\d+\/issues$/, page([])],
  [/^GET \/activity$/, page(activity)],
  [/^GET \/tasks$/, { ...page(rows), total: rows.length }],
  [/^GET \/tasks\/t1$/, task],
  [/^GET \/tasks\/t1\/events$/, activity.map((e) => ({ ...e, task_id: "t1" }))],
  [/^GET \/tasks\/t1\/agents$/, agents.slice(0, 5).map((a, i) => ({ id: `ae${i}`, agent: a.name, stage: "x", iteration: 1, model: a.model, prompt_version: 1, status: i === 4 ? "running" : "completed", tokens_input: 30_000, tokens_output: 8_000, duration_ms: 40_000, retry_count: 0, error: null, started_at: ago(130 - i * 20), completed_at: i === 4 ? null : ago(125 - i * 20) }))],
  [/^GET \/tasks\/t1\/artifacts$/, {}],
  [/^GET \/tasks\/t1\/plan$/, { plan: null, version: null, versions: [], approvals: [] }],
  [/^GET \/approvals$/, [approval]],
  [/^GET \/policies\/effective$/, { workflow: { mandatory: ["require_mr_approval"], max_coding_iterations: 3, allowed_execution_modes: ["assisted", "supervised"], default_execution_mode: "supervised", branch_prefix: "ai-agent/" }, available_execution_modes: ["assisted", "supervised"], locked: ["require_mr_approval"], security: { protected_branch_patterns: ["main"], network_access_policy: "deny" } }],
  [/^GET \/admin\/gitlab$/, { id: "i1", name: "Acme GitLab", base_url: "https://gitlab.acme.com", api_url: null, oauth_client_id: "abc123", oauth_client_secret_set: true, oauth_scopes: ["api", "read_user"], redirect_uri: null, effective_redirect_uri: "https://codepilot.acme.com/api/v1/auth/gitlab/callback", api_timeout_seconds: 30, connect_timeout_seconds: 10, ssl_verify: true, ca_cert_configured: false, proxy_url: null, enabled: true, last_connection_check: { ok: true, at: ago(30) } }],
  [/^GET \/admin\/system-health$/, { status: "ok", required: [{ name: "database", status: "ok", latency_ms: 2.1 }, { name: "redis", status: "ok", latency_ms: 0.8 }], optional: [{ name: "qdrant", status: "ok", latency_ms: 3.2 }, { name: "llm:vLLM", status: "ok", latency_ms: 41 }], workers: { running_tasks: 4, stalled_tasks: 0, failed_tasks: 6 } }],
];
