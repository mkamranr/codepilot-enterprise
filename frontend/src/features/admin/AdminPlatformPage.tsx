import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Plug, Save, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Switch, Textarea } from "@/components/ui/form";
import { usePermissions } from "@/hooks/useAuth";
import { get, post, put } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import { ConnectionResult, JsonEditor, SecretState, Section, tryParse, useSave } from "./shared";

interface GitLabConfig { id: string; name: string; base_url: string; api_url: string | null; oauth_client_id: string | null; oauth_client_secret_set: boolean; oauth_scopes: string[]; redirect_uri: string | null; effective_redirect_uri: string; api_timeout_seconds: number; connect_timeout_seconds: number; ssl_verify: boolean; ca_cert_configured: boolean; proxy_url: string | null; enabled: boolean; last_connection_check: Record<string, unknown> | null }
interface ExecProfile { id: string; name: string; language: string; image: string; cpu_limit: number; memory_limit_mb: number; pids_limit: number; timeout_seconds: number; network_policy: string; allowed_commands: string[]; default_commands: { kind?: string; command: string; when_exists?: string[] }[]; detect_files: string[]; environment: Record<string, string>; package_install_policy: string; enabled: boolean }
interface PolicyDoc { settings: Record<string, unknown>; effective: Record<string, unknown>; defaults: Record<string, unknown> }
interface Health { status: string; required: { name: string; status: string; latency_ms?: number; error?: string }[]; optional?: { name: string; status: string; latency_ms?: number; error?: string }[]; workers: { running_tasks: number; stalled_tasks: number; failed_tasks: number } }

export function GitLabTab({ canManage, compact = false }: { canManage: boolean; compact?: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "gitlab"], queryFn: () => get<GitLabConfig | null>("/admin/gitlab") });
  const [form, setForm] = useState({ name: "GitLab", base_url: "", oauth_client_id: "", oauth_client_secret: "", oauth_scopes: "api, read_user", ssl_verify: true, ca_cert_pem: "", proxy_url: "", api_timeout_seconds: 30, enabled: true });
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  useEffect(() => {
    if (data) setForm((f) => ({ ...f, name: data.name, base_url: data.base_url, oauth_client_id: data.oauth_client_id ?? "", oauth_scopes: data.oauth_scopes.join(", "), ssl_verify: data.ssl_verify, proxy_url: data.proxy_url ?? "", api_timeout_seconds: data.api_timeout_seconds, enabled: data.enabled }));
  }, [data]);
  const save = useSave(() => put("/admin/gitlab", {
    ...form, oauth_client_secret: form.oauth_client_secret || null, ca_cert_pem: form.ca_cert_pem || null, proxy_url: form.proxy_url || null,
    oauth_scopes: form.oauth_scopes.split(",").map((s) => s.trim()).filter(Boolean),
  }), [["admin", "gitlab"]], () => setForm((f) => ({ ...f, oauth_client_secret: "", ca_cert_pem: "" })));
  const test = useSave(() => post<Record<string, unknown>>("/admin/gitlab/test-connection"), [["admin", "gitlab"]], setResult);
  if (isLoading) return <Skeleton className="h-80" />;
  return (
    <Section title="GitLab integration" description="Users sign in with GitLab OAuth; every GitLab call uses the signed-in user's own token and permissions.">
      {error && <ErrorState error={error} />}
      {data && (
        <div className="flex flex-wrap items-center gap-4">
          <div className={`flex min-w-[320px] flex-1 items-center gap-3 rounded-lg border px-5 py-4 ${data.last_connection_check?.ok ? "border-success/25 bg-success-soft" : "bg-muted/60"}`}>
            {data.last_connection_check?.ok
              ? <span className="flex size-7 items-center justify-center rounded-full bg-success text-white"><CheckCircle2 className="size-4" /></span>
              : <XCircle className="size-6 text-muted-foreground" />}
            <div className="min-w-0">
              <div className="font-semibold">{data.last_connection_check?.ok ? "Connected to GitLab" : "Connection not verified"}
                <span className={`ml-2 rounded-full px-2 py-0.5 text-xs font-medium ${data.enabled ? "bg-success/15 text-success" : "bg-muted text-muted-foreground"}`}>{data.enabled ? "Sign-in enabled" : "Sign-in disabled"}</span></div>
              <div className="truncate text-xs text-muted-foreground">Instance: <a href={data.base_url} target="_blank" rel="noreferrer" className="text-primary hover:underline">{data.base_url}</a>
                {data.last_connection_check?.at ? ` · checked ${formatDateTime(String(data.last_connection_check.at))}` : ""}</div>
            </div>
          </div>
          {canManage && (
            <div className="flex gap-2">
              <Button size="lg" onClick={() => test.mutate(undefined)} loading={test.isPending}><Plug /> Test connection</Button>
              <Button size="lg" variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save /> Update configuration</Button>
            </div>
          )}
        </div>
      )}
      <ConnectionResult result={result} />
      {save.error && compact && <ErrorState error={save.error} />}
      {!compact && <Card>
        <CardBody className="grid gap-3 pt-5 sm:grid-cols-2">
          <div className="sm:col-span-2 rounded-lg border bg-muted/40 px-4 py-3">
            <Switch label="Enable GitLab sign-in" checked={form.enabled} disabled={!canManage} onChange={(v) => setForm({ ...form, enabled: v })}
              description={form.enabled
                ? (form.oauth_client_id && (data?.oauth_client_secret_set || form.oauth_client_secret) ? "Users see “Continue with GitLab” on the login page." : "Enter the OAuth application ID and secret below to show the GitLab button on the login page.")
                : "GitLab sign-in and GitLab operations are off. Only the local administrator can sign in."} />
          </div>
          <Field label="Display name"><Input disabled={!canManage} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="GitLab URL" required><Input disabled={!canManage} value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} placeholder="https://gitlab.company.internal" /></Field>
          <Field label="OAuth application ID"><Input disabled={!canManage} value={form.oauth_client_id} onChange={(e) => setForm({ ...form, oauth_client_id: e.target.value })} className="font-mono" /></Field>
          <Field label="OAuth application secret" hint={<SecretState set={Boolean(data?.oauth_client_secret_set)} />}>
            <Input type="password" autoComplete="new-password" disabled={!canManage} value={form.oauth_client_secret} onChange={(e) => setForm({ ...form, oauth_client_secret: e.target.value })} placeholder={data?.oauth_client_secret_set ? "Leave empty to keep" : ""} />
          </Field>
          <Field label="Scopes" hint="'api' is required for branches, commits and merge requests."><Input disabled={!canManage} value={form.oauth_scopes} onChange={(e) => setForm({ ...form, oauth_scopes: e.target.value })} /></Field>
          <Field label="Redirect URI (register in GitLab)"><Input readOnly value={data?.effective_redirect_uri ?? ""} className="font-mono text-xs" /></Field>
          <Field label="HTTP proxy"><Input disabled={!canManage} value={form.proxy_url} onChange={(e) => setForm({ ...form, proxy_url: e.target.value })} placeholder="http://proxy.internal:3128" /></Field>
          <Field label="API timeout (s)"><Input type="number" disabled={!canManage} value={form.api_timeout_seconds} onChange={(e) => setForm({ ...form, api_timeout_seconds: Number(e.target.value) })} /></Field>
          <div className="sm:col-span-2"><Switch label="Verify TLS certificates" checked={form.ssl_verify} disabled={!canManage} onChange={(v) => setForm({ ...form, ssl_verify: v })} /></div>
          {form.ssl_verify && <Field label="Custom CA certificate (PEM)" className="sm:col-span-2" hint={data?.ca_cert_configured ? "A custom CA is configured; paste to replace." : "For internal certificate authorities."}><Textarea disabled={!canManage} value={form.ca_cert_pem} onChange={(e) => setForm({ ...form, ca_cert_pem: e.target.value })} className="font-mono text-xs" /></Field>}
          {save.error && <div className="sm:col-span-2"><ErrorState error={save.error} /></div>}
          {canManage && !data && <div className="sm:col-span-2"><Button variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save /> Save configuration</Button></div>}
        </CardBody>
      </Card>}
    </Section>
  );
}

function ProfileDialog({ profile, open, onOpenChange }: { profile?: ExecProfile; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (!open) return;
    const { id: _id, ...rest } = profile ?? { id: "", name: "", language: "", image: "codepilot/sandbox-python:1.0", cpu_limit: 2, memory_limit_mb: 2048, pids_limit: 512, timeout_seconds: 900, network_policy: "none", allowed_commands: [], default_commands: [], detect_files: [], environment: {}, package_install_policy: "deny", enabled: true };
    setText(JSON.stringify(rest, null, 2));
  }, [open, profile]);
  const parsed = tryParse(text);
  const save = useSave((body: unknown) => (profile ? put(`/admin/execution-profiles/${profile.id}`, body) : post("/admin/execution-profiles", body)), [["admin", "profiles"]], () => onOpenChange(false));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={profile ? `Edit ${profile.name}` : "New execution profile"} className="max-w-2xl"
        description="Images must be preloaded on the sandbox host (never pulled). Commands are matched against allow-list templates and run without a shell."
        footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" disabled={!parsed.ok} loading={save.isPending} onClick={() => parsed.ok && save.mutate(parsed.value)}><Save /> Save</Button></>}>
        <JsonEditor value={text} onChange={setText} invalid={!parsed.ok} rows={22} />
        {!parsed.ok && <p className="mt-1 text-xs text-danger">{parsed.error}</p>}
        {save.error && <div className="mt-2"><ErrorState error={save.error} /></div>}
      </DialogContent>
    </Dialog>
  );
}

export function ExecutionTab({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "profiles"], queryFn: () => get<ExecProfile[]>("/admin/execution-profiles") });
  const [editing, setEditing] = useState<ExecProfile | undefined>();
  const [open, setOpen] = useState(false);
  return (
    <Section title="Execution profiles" description="Sandbox containers: non-root, read-only root filesystem, no capabilities, resource limits, network disabled unless allowed."
      action={canManage && <Button size="sm" variant="primary" onClick={() => { setEditing(undefined); setOpen(true); }}>New profile</Button>}>
      {error && <ErrorState error={error} />}
      {isLoading ? <Skeleton className="h-40" /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data?.map((p) => (
            <Card key={p.id}>
              <CardHeader title={p.name} description={<span className="font-mono">{p.image}</span>}
                action={<div className="flex gap-1.5"><Badge tone={p.network_policy === "none" ? "success" : "warning"}>network: {p.network_policy}</Badge><Badge tone={p.enabled ? "success" : "neutral"}>{p.enabled ? "Enabled" : "Disabled"}</Badge></div>} />
              <CardBody className="space-y-2 pt-0 text-xs">
                <div className="flex flex-wrap gap-3 text-muted-foreground"><span>{p.cpu_limit} CPU</span><span>{p.memory_limit_mb} MB</span><span>{p.pids_limit} PIDs</span><span>{p.timeout_seconds}s timeout</span><span>installs: {p.package_install_policy}</span></div>
                <div><span className="text-muted-foreground">Detects: </span>{p.detect_files.join(", ")}</div>
                <div className="space-y-1">{p.default_commands.map((c) => <code key={c.command} className="block rounded bg-muted px-2 py-1">{c.command}</code>)}</div>
                {canManage && <Button size="sm" variant="ghost" onClick={() => { setEditing(p); setOpen(true); }}>Edit</Button>}
              </CardBody>
            </Card>
          ))}
        </div>
      )}
      <ProfileDialog profile={editing} open={open} onOpenChange={setOpen} />
    </Section>
  );
}

const WORKFLOW_TOGGLES: [string, string, string][] = [
  ["require_plan_approval", "Require plan approval", "Default for supervised tasks."],
  ["require_code_modification_approval", "Require approval before modifying the repository", "Pause before the working branch is created."],
  ["require_code_review", "Automated code review", "Run the Review Agent on every change."],
  ["require_mr_approval", "Require merge request approval", "A human approves before the MR is opened."],
  ["automatic_test_execution", "Automatic test execution", "Run tests in the sandbox after coding."],
  ["comment_on_issue", "Comment on the GitLab issue", "Post a link to the created MR."],
  ["allow_self_approval", "Allow self-approval", "Task creators may approve their own tasks."],
];

export function PoliciesTab({ canManage }: { canManage: boolean }) {
  const wf = useQuery({ queryKey: ["admin", "policy", "workflow"], queryFn: () => get<PolicyDoc>("/admin/workflow-policies") });
  const sec = useQuery({ queryKey: ["admin", "policy", "security"], queryFn: () => get<PolicyDoc>("/admin/security-policies") });
  const [w, setW] = useState<Record<string, unknown> | null>(null);
  const [secText, setSecText] = useState("");
  useEffect(() => { if (wf.data) setW(wf.data.effective); }, [wf.data]);
  useEffect(() => { if (sec.data) setSecText(JSON.stringify(sec.data.effective, null, 2)); }, [sec.data]);
  const saveWf = useSave((s: Record<string, unknown>) => put("/admin/workflow-policies", s), [["admin", "policy", "workflow"], ["policies"]]);
  const parsedSec = tryParse(secText);
  const saveSec = useSave((s: unknown) => put("/admin/security-policies", s), [["admin", "policy", "security"]]);
  if (wf.isLoading || !w) return <Skeleton className="h-80" />;
  const mandatory = new Set((w.mandatory as string[]) ?? []);
  const toggleMandatory = (k: string) => { const m = new Set(mandatory); if (m.has(k)) m.delete(k); else m.add(k); setW({ ...w, mandatory: [...m] }); };
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Section title="Workflow policy" description="Organization defaults. 'Mandatory' settings cannot be relaxed when creating a task.">
        <Card>
          <CardBody className="divide-y pt-3">
            {WORKFLOW_TOGGLES.map(([k, label, desc]) => (
              <div key={k} className="flex items-center gap-3">
                <div className="flex-1"><Switch label={label} description={desc} checked={Boolean(w[k])} disabled={!canManage} onChange={(v) => setW({ ...w, [k]: v })} /></div>
                {k.startsWith("require_") && (
                  <label className="flex items-center gap-1 text-[11px] text-muted-foreground"><input type="checkbox" disabled={!canManage} checked={mandatory.has(k)} onChange={() => toggleMandatory(k)} /> mandatory</label>
                )}
              </div>
            ))}
            <div className="grid gap-3 py-3 sm:grid-cols-2">
              <Field label="Default execution mode"><Select disabled={!canManage} value={String(w.default_execution_mode)} onChange={(e) => setW({ ...w, default_execution_mode: e.target.value })}>{["assisted", "supervised", "autonomous"].map((m) => <option key={m}>{m}</option>)}</Select></Field>
              <Field label="Branch prefix"><Input disabled={!canManage} value={String(w.branch_prefix)} onChange={(e) => setW({ ...w, branch_prefix: e.target.value })} /></Field>
              <Field label="Max coding iterations"><Input type="number" disabled={!canManage} value={Number(w.max_coding_iterations)} onChange={(e) => setW({ ...w, max_coding_iterations: Number(e.target.value) })} /></Field>
              <Field label="Max review cycles"><Input type="number" disabled={!canManage} value={Number(w.max_review_cycles)} onChange={(e) => setW({ ...w, max_review_cycles: Number(e.target.value) })} /></Field>
              <Field label="Token budget per task"><Input type="number" disabled={!canManage} value={Number(w.max_token_budget)} onChange={(e) => setW({ ...w, max_token_budget: Number(e.target.value) })} /></Field>
              <Field label="Blocking review severity"><Select disabled={!canManage} value={String(w.review_blocking_severity)} onChange={(e) => setW({ ...w, review_blocking_severity: e.target.value })}>{["critical", "high", "medium", "low"].map((s) => <option key={s}>{s}</option>)}</Select></Field>
              <Field label="MR labels" className="sm:col-span-2"><Input disabled={!canManage} value={((w.mr_labels as string[]) ?? []).join(", ")} onChange={(e) => setW({ ...w, mr_labels: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} /></Field>
            </div>
            {saveWf.error && <ErrorState error={saveWf.error} />}
            {canManage && <div className="pt-3"><Button variant="primary" loading={saveWf.isPending} onClick={() => saveWf.mutate(w)}><Save /> Save workflow policy</Button></div>}
          </CardBody>
        </Card>
      </Section>
      <Section title="Security policy" description="Protected branches, sensitive files, high-risk change detection, project allow-lists and network policy.">
        <Card>
          <CardBody className="space-y-3 pt-5">
            <JsonEditor value={secText} onChange={setSecText} invalid={!parsedSec.ok} rows={26} />
            {!parsedSec.ok && <p className="text-xs text-danger">{parsedSec.error}</p>}
            {saveSec.error && <ErrorState error={saveSec.error} />}
            {canManage && <Button variant="primary" disabled={!parsedSec.ok} loading={saveSec.isPending} onClick={() => parsedSec.ok && saveSec.mutate(parsedSec.value)}><Save /> Save security policy</Button>}
          </CardBody>
        </Card>
      </Section>
    </div>
  );
}

export function HealthTab({ canManage }: { canManage: boolean }) {
  const { has } = usePermissions();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["admin", "health"], queryFn: () => get<Health>("/admin/system-health"), enabled: has("system.health_view"), refetchInterval: 20_000 });
  const recover = useSave(() => post("/admin/maintenance/recover-stalled"), [["admin", "health"]]);
  if (!has("system.health_view")) return <ErrorState error={new Error("You do not have permission to view system health.")} />;
  if (isLoading) return <Skeleton className="h-60" />;
  if (error || !data) return <ErrorState error={error} retry={refetch} />;
  const rows = [...data.required.map((r) => ({ ...r, required: true })), ...(data.optional ?? []).map((r) => ({ ...r, required: false }))];
  return (
    <Section title="System health" description="Dependencies and workflow workers."
      action={<Badge tone={data.status === "ok" ? "success" : data.status === "degraded" ? "warning" : "danger"} className="text-sm capitalize">{data.status}</Badge>}>
      <div className="grid gap-4 md:grid-cols-3">
        <Card className="px-5 py-4"><div className="text-2xl font-bold">{data.workers.running_tasks}</div><div className="text-xs text-muted-foreground">Running tasks</div></Card>
        <Card className="px-5 py-4"><div className={`text-2xl font-bold ${data.workers.stalled_tasks ? "text-warning" : ""}`}>{data.workers.stalled_tasks}</div><div className="text-xs text-muted-foreground">Stalled (no heartbeat 5 min)</div>
          {canManage && data.workers.stalled_tasks > 0 && <Button size="sm" className="mt-2" loading={recover.isPending} onClick={() => recover.mutate(undefined)}>Recover from checkpoints</Button>}</Card>
        <Card className="px-5 py-4"><div className="text-2xl font-bold">{data.workers.failed_tasks}</div><div className="text-xs text-muted-foreground">Failed tasks</div></Card>
      </div>
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["Component", "Type", "Status", "Latency", "Detail"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y">{rows.map((r) => (
            <tr key={r.name}><td className="px-4 py-2.5 font-medium">{r.name}</td><td className="px-4 py-2.5 text-xs text-muted-foreground">{r.required ? "Required" : "Optional"}</td>
              <td className="px-4 py-2.5"><Badge tone={r.status === "ok" || r.status === "configured" ? "success" : r.status === "disabled" ? "neutral" : "danger"}>{r.status}</Badge></td>
              <td className="px-4 py-2.5 font-mono text-xs">{r.latency_ms != null ? `${r.latency_ms} ms` : "—"}</td><td className="px-4 py-2.5 text-xs text-muted-foreground">{r.error ?? ""}</td></tr>
          ))}</tbody>
        </table>
      </Card>
    </Section>
  );
}
