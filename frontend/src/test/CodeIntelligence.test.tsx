import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CodeIntelligenceTab } from "@/features/projects/CodeIntelligenceTab";
import type { IndexRun, IndexStatus, Project } from "@/lib/types";
import { mockApi, renderRoute } from "./utils";

const PROJECT = { id: "p1", gitlab_project_id: 42, name: "billing", path_with_namespace: "acme/billing", default_branch: "main", web_url: "https://gitlab.test/acme/billing" } as unknown as Project;
const RUN: IndexRun = { id: "r1", branch: "main", status: "completed", mode: "incremental", trigger: "manual", commit_sha: "a1b2c3d4e5f6", previous_commit_sha: null, file_count: 12, symbol_count: 40, chunk_count: 55, embedding_model: null, error: null, stats: { files_added: 12, status: "disabled" }, triggered_by: "jdoe", created_at: new Date().toISOString(), started_at: null, completed_at: new Date().toISOString() };
const status = (o: Partial<IndexStatus>): IndexStatus => ({ available: true, enabled: true, branch: "main", indexed_branches: [], semantic: { enabled: false, model: null, reason: "No embedding model is assigned." }, auto_refresh_minutes: 0, current: null, latest: null, indexed: null, ...o });
const BRANCHES = { items: [{ name: "main", default: true }, { name: "develop", default: false }], total: 2, page: 1, per_page: 20, next_page: null };

describe("code intelligence tab", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("offers indexing for an unindexed branch", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({
      "/api/v1/gitlab/projects/42/branches": BRANCHES,
      "GET /api/v1/projects/p1/index/status": status({}),
      "GET /api/v1/projects/p1/index/history": { items: [] },
      "POST /api/v1/projects/p1/index": { ...RUN, status: "pending" },
    });
    renderRoute(<CodeIntelligenceTab project={PROJECT} />);
    expect(await screen.findByText(/“main” is not indexed yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Index branch/ }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ branch: "main", full: false }));
  });

  it("searches an indexed branch and disables semantic mode without an embedding model", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({
      "/api/v1/gitlab/projects/42/branches": BRANCHES,
      "GET /api/v1/projects/p1/index/status": status({ indexed: RUN, latest: RUN, indexed_branches: ["main"] }),
      "GET /api/v1/projects/p1/index/history": { items: [RUN] },
      "GET /api/v1/projects/p1/repository-summary": { available: true, branch: "main", message: null, analysis: null, index: null },
      "POST /api/v1/projects/p1/search": { branch: "main", commit_sha: "a1b2c3d4e5f6", indexed_at: RUN.completed_at, mode: "keyword", semantic_enabled: false, items: [
        { path: "billing/discounts.py", start_line: 1, end_line: 2, language: "python", chunk_type: "function", symbol_name: "apply_discount", snippet: "def apply_discount(total, percent):\n    return total - total * percent / 100", score: 1, sources: ["keyword"], kind: "chunk", snippet_start_line: 1 }] },
    });
    renderRoute(<CodeIntelligenceTab project={PROJECT} />);
    expect(await screen.findByText("12")).toBeInTheDocument(); // files
    expect(screen.getByText(/Semantic search off/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Semantic" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Keyword" }));
    await user.type(screen.getByLabelText("Search code"), "discount{Enter}");
    expect(await screen.findByText("billing/discounts.py:1-2")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/v1/projects/p1/search")?.body).toMatchObject({ query: "discount", mode: "keyword", branch: "main" });
    expect(screen.getByText("Indexed")).toBeInTheDocument(); // history row
  });
});
