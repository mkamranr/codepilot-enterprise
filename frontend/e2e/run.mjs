// End-to-end suite: drives the production UI bundle against the real backend (scripts/e2e/stack.py) with Chrome.
//
//   node e2e/run.mjs [--base http://127.0.0.1:18080] [--fakes http://127.0.0.1:18081] [--headed]
//
// Uses the locally installed Chrome through playwright-core (no browser download). Screenshots of every
// failure (and of the key screens) go to ../.tmp/e2e. Exit code 0 = all scenarios passed.
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";

const arg = (name, dflt) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : dflt; };
const BASE = arg("base", "http://127.0.0.1:18080");
const FAKES = arg("fakes", "http://127.0.0.1:18081");
const OUT = arg("out", "../.tmp/e2e");
const CHROME = process.env.CHROME_PATH ?? (process.platform === "win32"
  ? "C:/Program Files/Google/Chrome/Application/chrome.exe" : "/usr/bin/google-chrome");
const ADMIN = { username: "admin", password: "E2e-admin-password-1" };
const WORKFLOW_TIMEOUT = 90_000;

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, headless: !process.argv.includes("--headed") });
const results = [];
const shared = {};

function assert(cond, message) { if (!cond) throw new Error(message); }
async function fakes() { return (await fetch(`${FAKES}/_state`)).json(); }

async function newUser() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, baseURL: BASE });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  const problems = [];
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  page.on("response", (r) => { if (r.url().includes("/api/") && r.status() >= 500) problems.push(`${r.status()} ${r.request().method()} ${r.url()}`); });
  return { context, page, problems };
}

async function scenario(name, fn) {
  const user = await newUser();
  const started = Date.now();
  try {
    await fn(user.page);
    assert(user.problems.length === 0, `server/page errors: ${user.problems.join("; ")}`);
    results.push({ name, ok: true, ms: Date.now() - started });
    console.log(`  ok   ${name} (${((Date.now() - started) / 1000).toFixed(1)}s)`);
  } catch (err) {
    const shot = `${OUT}/FAILED-${name.replace(/[^a-z0-9]+/gi, "-")}.png`;
    await user.page.screenshot({ path: shot, fullPage: true }).catch(() => {});
    results.push({ name, ok: false, ms: Date.now() - started, error: String(err?.message ?? err) });
    console.log(`  FAIL ${name}\n       ${String(err?.message ?? err).split("\n")[0]}\n       screenshot: ${shot}`);
  } finally {
    await user.context.close();
  }
}

async function signInAsAdmin(page) {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign in as administrator" }).click();
  const form = page.getByRole("form", { name: "Administrator sign in" });
  await form.getByLabel("Username").fill(ADMIN.username);
  await form.getByLabel("Password").fill(ADMIN.password);
  await form.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/dashboard");
}

async function signInWithGitLab(page) {
  await page.goto("/login");
  await page.getByRole("link", { name: "Continue with GitLab" }).click();   // -> fake GitLab /oauth/authorize -> callback
  await page.waitForURL("**/dashboard");
}

console.log(`CodePilot E2E against ${BASE}`);
await fetch(`${FAKES}/_reset`, { method: "POST" });   // fake GitLab/LLM state from earlier runs

await scenario("unauthenticated users are sent to sign-in", async (page) => {
  await page.goto("/tasks");
  await page.waitForURL("**/login**");
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  const api = await page.request.get("/api/v1/tasks");
  assert(api.status() === 401, `GET /api/v1/tasks without a session returned ${api.status()}`);
});

await scenario("wrong administrator password is rejected", async (page) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign in as administrator" }).click();
  const form = page.getByRole("form", { name: "Administrator sign in" });
  await form.getByLabel("Username").fill(ADMIN.username);
  await form.getByLabel("Password").fill("not-the-password");
  await form.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("alert").or(page.getByText(/invalid|incorrect/i)).first().waitFor();
  assert(page.url().includes("/login"), "should stay on the sign-in page");
});

await scenario("administrator signs in and opens the admin area", async (page) => {
  await signInAsAdmin(page);
  await page.goto("/admin/configuration");
  await page.getByRole("heading", { name: /Configuration|Settings/ }).first().waitFor();
  await page.goto("/admin/users");
  await page.getByRole("cell", { name: /admin/ }).first().waitFor();
  await page.goto("/admin/users?tab=roles");
  await page.getByText("Super Admin").first().waitFor();
  await page.goto("/admin/audit");
  await page.getByText(/auth\.login|Signed in|Sign-in/i).first().waitFor();
  await page.screenshot({ path: `${OUT}/admin-audit.png` });
});

await scenario("developer signs in with GitLab OAuth", async (page) => {
  await signInWithGitLab(page);
  const me = await (await page.request.get("/api/v1/auth/me")).json();
  assert(me.username === "jdoe", `signed in as ${me.username}`);
  assert(me.role === "developer" || me.role_name === "developer" || /Developer/.test(me.role_display_name ?? ""),
    `first-time GitLab user should get the Developer role, got ${JSON.stringify(me.role ?? me.role_display_name)}`);
  const admin = await page.request.get("/api/v1/admin/users");
  assert(admin.status() === 403, `developer reached /admin/users (${admin.status()})`);
});

await scenario("task runs from creation through plan and MR approval", async (page) => {
  await signInWithGitLab(page);
  await page.goto("/tasks");
  await page.getByRole("button", { name: "New task" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /platform\/billing-service/ }).click();
  await dialog.getByRole("button", { name: "Next" }).click();
  await dialog.getByLabel("Title").fill("Fix negative invoice totals (E2E)");
  await dialog.getByLabel("Description").fill("Discounts above 100% produce negative totals. Cap them.");
  await dialog.getByRole("button", { name: "Next" }).click();
  await dialog.getByRole("button", { name: "Next" }).click();          // base branch: main (default)
  await dialog.getByRole("button", { name: "Next" }).click();          // governance: supervised
  await dialog.getByRole("button", { name: "Start task" }).click();
  await page.waitForURL(/\/tasks\/[0-9a-f-]{36}/);
  shared.taskId = page.url().split("/tasks/")[1].split(/[?#]/)[0];

  // Analysis + planning run live; the plan approval appears without a reload (event stream).
  await page.getByRole("button", { name: "Review plan" }).waitFor({ timeout: WORKFLOW_TIMEOUT });
  await page.getByRole("button", { name: "Review plan" }).click();
  await page.getByText("This plan is waiting for your approval").waitFor();
  await page.getByText("Clamp discount percentage to 0..100").first().waitFor();
  await page.screenshot({ path: `${OUT}/plan-approval.png` });
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve", exact: true }).click();

  // Coding -> testing (sandbox) -> review -> MR approval.
  const banner = page.getByRole("status").filter({ hasText: /merge request/i });
  await banner.waitFor({ timeout: WORKFLOW_TIMEOUT });
  await page.screenshot({ path: `${OUT}/mr-approval.png` });
  const before = await fakes();
  assert(before.merge_requests.length === 0, "no MR may be opened before the MR approval");
  await banner.getByRole("button", { name: "Approve" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve", exact: true }).click();

  await page.getByText("Completed", { exact: true }).first().waitFor({ timeout: WORKFLOW_TIMEOUT });
  await page.screenshot({ path: `${OUT}/task-completed.png`, fullPage: true });

  const state = await fakes();
  assert(state.merge_requests.length === 1, `expected one MR, got ${state.merge_requests.length}`);
  const [mr] = state.merge_requests;
  assert(mr.target_branch === "main" && mr.source_branch !== "main", `MR ${mr.source_branch} -> ${mr.target_branch}`);
  assert(state.commits.length >= 1 && state.commits.every((c) => c.branch === mr.source_branch), "commits go to the work branch only");
  assert(state.commits.flatMap((c) => c.files).includes("billing/discounts.py"), "the planned file was changed");
  for (const schema of ["RepositoryAnalysis", "IssueAnalysis", "ImplementationPlan", "CodingOutput", "ReviewOutput"]) {
    assert(state.llm_calls.includes(schema), `agent output ${schema} was never requested from the LLM`);
  }
  assert(state.unhandled.length === 0, `CodePilot called GitLab endpoints the fake does not implement: ${state.unhandled.join(", ")}`);
  const task = await (await page.request.get(`/api/v1/tasks/${shared.taskId}`)).json();
  assert(task.status === "completed", `task status ${task.status}`);
});

await scenario("administrator sees the task decisions in the audit log", async (page) => {
  assert(shared.taskId, "depends on the task scenario");
  await signInAsAdmin(page);
  const audit = await (await page.request.get("/api/v1/admin/audit-logs", { params: { per_page: "200" } })).json();
  const actions = (audit.items ?? audit).map((e) => e.action);
  for (const a of ["task.created", "approval.approved"]) {
    assert(actions.some((x) => x === a || x.startsWith(a)), `audit log has no ${a} (has: ${[...new Set(actions)].join(", ")})`);
  }
  await page.goto("/approvals");
  await page.getByRole("heading", { name: "Approval center" }).waitFor();
});

await browser.close();
const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} scenarios passed`);
process.exit(failed.length ? 1 : 0);
