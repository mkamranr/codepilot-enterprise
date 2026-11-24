import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitBranch, KeyRound, Lock, ShieldCheck, Workflow } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { Logo } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/form";
import { ME_KEY, useMe } from "@/hooks/useAuth";
import { get, post } from "@/lib/api";
import type { AuthOptions, PublicInstance } from "@/lib/types";

const ERRORS: Record<string, string> = {
  oauth_state_invalid: "Your sign-in request expired or could not be verified. Please try again.",
  access_denied: "GitLab authorization was cancelled.",
  user_disabled: "Your account has been disabled. Contact an administrator.",
  account_disabled: "Your account has been disabled. Contact an administrator.",
  gitlab_not_configured: "GitLab sign-in is not enabled. Sign in as administrator to configure it.",
};

function GitLabMark() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden>
      <path fill="#E24329" d="m12 21.4 3.7-11.3H8.3z" />
      <path fill="#FC6D26" d="M12 21.4 8.3 10.1H3.1z" />
      <path fill="#FCA326" d="M3.1 10.1 2 13.5c-.1.3 0 .7.3.9l9.7 7z" />
      <path fill="#E24329" d="M3.1 10.1h5.2L6.1 3.2c-.1-.4-.6-.4-.7 0z" />
      <path fill="#FC6D26" d="m12 21.4 3.7-11.3h5.2z" />
      <path fill="#FCA326" d="m20.9 10.1 1.1 3.4c.1.3 0 .7-.3.9L12 21.4z" />
      <path fill="#E24329" d="M20.9 10.1h-5.2l2.2-6.9c.1-.4.6-.4.7 0z" />
    </svg>
  );
}

function LocalLoginForm({ redirect, primary }: { redirect: string; primary: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => post<{ ok: boolean; redirect_to: string }>("/auth/local/login", { username, password, redirect }),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate(r.redirect_to === "/" ? "/dashboard" : r.redirect_to, { replace: true });
    },
  });
  const submit = (e: FormEvent) => { e.preventDefault(); login.mutate(); };
  return (
    <form onSubmit={submit} className="space-y-3 rounded-lg border bg-card p-4" aria-label="Administrator sign in">
      <div className="flex items-center gap-2 text-sm font-medium"><KeyRound className="size-4 text-muted-foreground" /> Administrator sign in</div>
      {login.error && <ErrorState error={login.error} />}
      <Field label="Username"><Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required /></Field>
      <Field label="Password"><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required autoFocus /></Field>
      <Button type="submit" variant={primary ? "primary" : "secondary"} size="lg" className="w-full" loading={login.isPending} disabled={!username || !password}>Sign in</Button>
      <p className="text-xs text-muted-foreground">The administrator account can configure the platform. Working with repositories requires signing in with GitLab.</p>
    </form>
  );
}

export function LoginPage() {
  const [params] = useSearchParams();
  const { data: me } = useMe();
  const { data: instances, error } = useQuery({ queryKey: ["auth", "instances"], queryFn: () => get<PublicInstance[]>("/auth/instances") });
  const { data: options } = useQuery({ queryKey: ["auth", "options"], queryFn: () => get<AuthOptions>("/auth/options") });
  const [instanceId, setInstanceId] = useState<string>("");
  const [showLocal, setShowLocal] = useState(false);
  const redirect = params.get("redirect") ?? "/dashboard";
  const errorCode = params.get("error");
  if (me) return <Navigate to={redirect} replace />;
  const usable = (instances ?? []).filter((i) => i.oauth_configured);
  const selected = instanceId || usable.find((i) => i.is_primary)?.id || usable[0]?.id;
  const loginHref = selected ? `/api/v1/auth/gitlab/login?instance_id=${selected}&redirect=${encodeURIComponent(redirect)}` : undefined;

  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <div className="flex flex-col justify-center px-8 py-12 sm:px-16">
        <div className="mx-auto w-full max-w-sm">
          <Logo />
          <h1 className="mt-10 text-2xl font-bold tracking-tight">Sign in</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">{usable.length || !instances
            ? "Use your GitLab account. CodePilot acts with your GitLab identity and permissions — never a shared token."
            : "GitLab sign-in is not set up yet. Sign in with the administrator account to configure it."}</p>
          <div className="mt-8 space-y-4">
            {errorCode && <ErrorState error={new Error(ERRORS[errorCode] ?? "Sign-in failed. Please try again.")} />}
            {error && <ErrorState error={error} />}
            {usable.length > 1 && (
              <Field label="GitLab instance">
                <Select value={selected} onChange={(e) => setInstanceId(e.target.value)}>
                  {usable.map((i) => <option key={i.id} value={i.id}>{i.name} — {i.base_url}</option>)}
                </Select>
              </Field>
            )}
            {instances && usable.length === 0 && !options?.local_login_enabled && (
              <div className="rounded-md border bg-warning-soft px-3 py-2 text-sm">GitLab sign-in is not configured and no administrator account exists. Set <code>ADMIN_PASSWORD</code> in the server's <code>.env</code> and restart, then sign in here as the administrator.</div>
            )}
            {loginHref && (
              <>
                <Button asChild variant="primary" size="lg" className="w-full"><a href={loginHref}><GitLabMark /> Continue with GitLab</a></Button>
                {usable.length === 1 && <p className="text-center text-xs text-muted-foreground">{usable[0]!.base_url}</p>}
              </>
            )}
            {options?.local_login_enabled && (loginHref && !showLocal
              ? <button type="button" onClick={() => setShowLocal(true)} className="mx-auto flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"><KeyRound className="size-4" /> Sign in as administrator</button>
              : <LocalLoginForm redirect={redirect} primary={!loginHref} />)}
          </div>
        </div>
      </div>
      <div className="hidden flex-col justify-center border-l bg-card px-16 lg:flex">
        <div className="max-w-md space-y-6">
          <h2 className="text-xl font-semibold">Autonomous engineering, under human governance</h2>
          {[
            [<Workflow key="w" />, "Issue to merge request", "Agents analyse, plan, code, test and review — every step visible live."],
            [<ShieldCheck key="s" />, "Approvals where it matters", "Plans, high-risk changes and merge requests wait for your decision."],
            [<Lock key="l" />, "Isolated execution", "Repository code runs only in locked-down sandbox containers."],
            [<GitBranch key="g" />, "Your GitLab permissions", "Branches and MRs are created with your own identity and access."],
          ].map(([icon, title, text]) => (
            <div key={String(title)} className="flex gap-3">
              <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary-soft text-primary [&_svg]:size-5">{icon}</div>
              <div><div className="font-medium">{title}</div><div className="text-sm text-muted-foreground">{text}</div></div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
