// Renders key screens with realistic mock API data and saves screenshots - for visual review against design.png
// without a backend, GitLab or LLM. Uses the locally installed Chrome (playwright-core, no browser download).
//
//   npm run dev -- --port 5180        (in another terminal)
//   node scripts/ui-preview.mjs [--base http://localhost:5180] [--out ../.tmp/ui] [--only dashboard,projects]
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";
import { routes } from "./ui-mocks.mjs";

const arg = (name, dflt) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : dflt; };
const BASE = arg("base", "http://localhost:5180");
const OUT = arg("out", "../.tmp/ui");
const ONLY = arg("only", "")?.split(",").filter(Boolean);
const CHROME = process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

const SCREENS = [
  ["dashboard", "/dashboard"],
  ["projects", "/projects"],
  ["project-detail", "/projects/42"],
  ["agents", "/agents"],
  ["agent-detail", "/agents/coding_agent"],
  ["admin-configuration", "/admin/configuration"],
  ["task-details", "/tasks/t1"],
  ["reports", "/reports"],
  ["tasks", "/tasks"],
  ["approvals", "/approvals"],
  ["code-intelligence", "/projects/42?tab=intelligence", async (page) => { await page.getByLabel("Search code").fill("where are discounts applied to orders?"); await page.getByRole("button", { name: "Search", exact: true }).click(); await page.getByText("services/orders/pricing.py:42-61").waitFor(); await page.getByRole("button", { name: "Dependencies" }).first().click(); await page.getByText("Imported by").waitFor(); }],
  ["admin-indexing", "/admin/configuration?tab=indexing"],
  ["admin-users", "/admin/users"],
  ["admin-roles", "/admin/users?tab=roles", async (page) => { await page.getByRole("button", { name: /Release manager/ }).click(); await page.getByRole("heading", { name: "Release manager" }).waitFor(); }],
  ["admin-sessions-dialog", "/admin/users", async (page) => { await page.getByRole("button", { name: "Sessions of akim" }).click(); await page.getByRole("dialog").getByText("Firefox on macOS").waitFor(); }],
  ["admin-audit", "/admin/audit"],
  ["admin-security-monitoring", "/admin/audit?tab=security"],
  ["admin-security-policy", "/admin/configuration?tab=security"],
  ["admin-general", "/admin/configuration"],
  ["new-project", "/projects", async (page) => { await page.getByRole("button", { name: "New Project" }).click(); const d = page.getByRole("dialog"); await d.getByText("acme/recommendation").waitFor(); await d.getByText("acme/ecommerce").first().click(); }],
];

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
const unmatched = new Set();
await context.route("**/api/v1/**", async (route) => {
  const url = new URL(route.request().url());
  const key = `${route.request().method()} ${url.pathname.replace(/^\/api\/v1/, "")}`;
  const handler = routes.find(([re]) => re.test(key));
  if (!handler) {
    unmatched.add(key);
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ error: { code: "not_mocked", message: key } }) });
  }
  const body = typeof handler[1] === "function" ? handler[1](url, key.match(handler[0])) : handler[1];
  return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
});
// EventSource is not intercepted by route(); stub it so pages don't error.
await context.addInitScript(() => { window.EventSource = class { constructor() { this.readyState = 1; } close() {} }; });

for (const [name, path, act] of SCREENS) {
  if (ONLY?.length && !ONLY.includes(name)) continue;
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(BASE + path, { waitUntil: "networkidle" });
  await page.waitForTimeout(600);
  if (act) { await act(page); await page.waitForTimeout(500); }
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: !act || name === "code-intelligence" });
  console.log(`${name.padEnd(22)} ${errors.length ? "ERRORS: " + errors.join(" | ") : "ok"}`);
  await page.close();
}
if (unmatched.size) console.log("\nUnmocked API calls:\n  " + [...unmatched].join("\n  "));
await browser.close();
