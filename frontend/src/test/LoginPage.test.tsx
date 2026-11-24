import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "@/features/auth/LoginPage";
import { mockApi, renderRoute } from "./utils";

const unauthenticated = () => new Response(JSON.stringify({ error: { code: "authentication_error", message: "Authentication required." } }), { status: 401 });
const INSTANCE = { id: "i1", name: "GitLab", base_url: "https://gitlab.example.com", is_primary: true, oauth_configured: true };

describe("login page", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("offers the administrator form when GitLab sign-in is not configured", async () => {
    const user = userEvent.setup();
    const { calls } = mockApi({
      "/api/v1/auth/me": unauthenticated,
      "/api/v1/auth/instances": [],
      "/api/v1/auth/options": { local_login_enabled: true, gitlab_login_enabled: false },
      "POST /api/v1/auth/local/login": { ok: true, redirect_to: "/dashboard" },
    });
    renderRoute(<LoginPage />, { path: "/login", route: "/login" });
    expect(await screen.findByRole("form", { name: "Administrator sign in" })).toBeInTheDocument();
    expect(screen.queryByText(/Continue with GitLab/)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Password"), "correct-horse-battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await vi.waitFor(() => expect(calls.find((c) => c.path === "/api/v1/auth/local/login")?.body).toMatchObject({ username: "admin", password: "correct-horse-battery" }));
  });

  it("shows GitLab first and keeps administrator sign-in behind a link", async () => {
    const user = userEvent.setup();
    mockApi({
      "/api/v1/auth/me": unauthenticated,
      "/api/v1/auth/instances": [INSTANCE],
      "/api/v1/auth/options": { local_login_enabled: true, gitlab_login_enabled: true },
    });
    renderRoute(<LoginPage />, { path: "/login", route: "/login" });
    expect(await screen.findByRole("link", { name: /Continue with GitLab/ })).toHaveAttribute("href", expect.stringContaining("/api/v1/auth/gitlab/login?instance_id=i1"));
    expect(screen.queryByRole("form", { name: "Administrator sign in" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /Sign in as administrator/ }));
    expect(screen.getByRole("form", { name: "Administrator sign in" })).toBeInTheDocument();
  });
});
