import { useQuery } from "@tanstack/react-query";
import { Bot, Cpu, History, Plug, Plus, Save, Server } from "lucide-react";
import { useEffect, useState } from "react";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Switch, Textarea } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/hooks/useAuth";
import { get, post, put } from "@/lib/api";
import { formatDateTime, timeAgo } from "@/lib/utils";
import { ConnectionResult, SecretState, Section, useSave } from "./shared";

interface Provider { id: string; name: string; provider_type: string; base_url: string; api_key_set: boolean; timeout_seconds: number; verify_ssl: boolean; ca_cert_configured: boolean; enabled: boolean; last_connection_check: Record<string, unknown> | null }
interface ModelProfile { id: string; provider_id: string; provider_name: string; name: string; model_identifier: string; temperature: number; top_p: number | null; max_output_tokens: number; context_window: number; timeout_seconds: number | null; supports_structured_output: boolean; supports_tools: boolean; supports_streaming: boolean; enabled: boolean }
interface Agent { id: string; name: string; display_name: string; description: string | null; enabled: boolean; model_profile_id: string | null; model_profile_name: string | null; max_iterations: number; max_tokens: number | null; timeout_seconds: number; retry_limit: number; allowed_tools: string[]; required_approval: boolean; configuration: Record<string, unknown>; uses_llm: boolean; active_prompt_version: number | null; updated_at: string }
interface PromptVersion { id: string; version: number; content: string; change_note: string | null; is_active: boolean; created_by: string | null; created_at: string }

// ------------------------------------------------------------------ providers
function ProviderDialog({ provider, open, onOpenChange }: { provider?: Provider; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [form, setForm] = useState({ name: "", base_url: "", api_key: "", timeout_seconds: 120, verify_ssl: true, ca_cert_pem: "", enabled: true, clear_api_key: false });
  useEffect(() => {
    if (open) setForm({ name: provider?.name ?? "", base_url: provider?.base_url ?? "", api_key: "", timeout_seconds: provider?.timeout_seconds ?? 120, verify_ssl: provider?.verify_ssl ?? true, ca_cert_pem: "", enabled: provider?.enabled ?? true, clear_api_key: false });
  }, [open, provider]);
  const save = useSave((body: typeof form) => {
    const payload = { ...body, api_key: body.api_key || null, ca_cert_pem: body.ca_cert_pem || null, provider_type: "openai_compatible" };
    return provider ? put(`/admin/ai/providers/${provider.id}`, payload) : post("/admin/ai/providers", payload);
  }, [["admin", "providers"]], () => onOpenChange(false));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={provider ? `Edit ${provider.name}` : "Add AI provider"} description="Any OpenAI-compatible endpoint (vLLM, TGI, LiteLLM…). Changes apply to the next agent step — no restart."
        footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate(form)}><Save /> Save</Button></>}>
        <div className="space-y-3">
          <Field label="Name" required><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="On-prem vLLM" /></Field>
          <Field label="Base URL" required hint="Including /v1, e.g. http://vllm.internal:8000/v1"><Input value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} /></Field>
          <Field label="API key" hint={provider?.api_key_set ? "Leave empty to keep the stored key." : "Optional for unauthenticated vLLM."}>
            <Input type="password" autoComplete="new-password" value={form.api_key} onChange={(e) => setForm({ ...form, api_key: e.target.value })} placeholder={provider?.api_key_set ? "••••••••••••" : ""} />
          </Field>
          <Field label="Timeout (seconds)"><Input type="number" value={form.timeout_seconds} onChange={(e) => setForm({ ...form, timeout_seconds: Number(e.target.value) })} className="w-32" /></Field>
          <Switch label="Verify TLS certificates" checked={form.verify_ssl} onChange={(v) => setForm({ ...form, verify_ssl: v })} />
          {form.verify_ssl && <Field label="Custom CA certificate (PEM)" hint={provider?.ca_cert_configured ? "A CA is configured; paste to replace." : undefined}><Textarea value={form.ca_cert_pem} onChange={(e) => setForm({ ...form, ca_cert_pem: e.target.value })} className="font-mono text-xs" /></Field>}
          <Switch label="Enabled" checked={form.enabled} onChange={(v) => setForm({ ...form, enabled: v })} />
          {save.error && <ErrorState error={save.error} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ProvidersTab({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "providers"], queryFn: () => get<Provider[]>("/admin/ai/providers") });
  const [editing, setEditing] = useState<Provider | undefined>();
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<Record<string, Record<string, unknown>>>({});
  const test = useSave((p: Provider) => post<Record<string, unknown>>(`/admin/ai/providers/${p.id}/test`, {}), [["admin", "providers"]]);
  return (
    <Section title="AI providers" description="OpenAI-compatible inference endpoints. API keys are encrypted at rest and never shown again."
      action={canManage && <Button variant="primary" size="sm" onClick={() => { setEditing(undefined); setOpen(true); }}><Plus /> Add provider</Button>}>
      {error && <ErrorState error={error} />}
      {isLoading ? <Skeleton className="h-32" /> : !data?.length ? <Card><EmptyState icon={<Server />} title="No AI provider configured" description="Add your vLLM endpoint to enable the agents." /></Card> : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.map((p) => (
            <Card key={p.id}>
              <CardHeader title={p.name} description={<span className="font-mono">{p.base_url}</span>} action={<Badge tone={p.enabled ? "success" : "neutral"}>{p.enabled ? "Enabled" : "Disabled"}</Badge>} />
              <CardBody className="space-y-3 pt-0">
                <div className="flex flex-wrap gap-2"><SecretState set={p.api_key_set} label="API key" /><Badge tone="outline">TLS {p.verify_ssl ? "verified" : "not verified"}</Badge><Badge tone="outline">{p.timeout_seconds}s timeout</Badge></div>
                <ConnectionResult result={results[p.id]} />
                {!results[p.id] && p.last_connection_check && <div className="text-xs text-muted-foreground">Last check: {p.last_connection_check.ok ? "ok" : "failed"} · {timeAgo(String(p.last_connection_check.at ?? ""))}</div>}
                {canManage && (
                  <div className="flex gap-2">
                    <Button size="sm" loading={test.isPending && test.variables?.id === p.id} onClick={() => test.mutate(p, { onSuccess: (r) => setResults((s) => ({ ...s, [p.id]: r })) })}><Plug /> Test connection</Button>
                    <Button size="sm" variant="ghost" onClick={() => { setEditing(p); setOpen(true); }}>Edit</Button>
                  </div>
                )}
              </CardBody>
            </Card>
          ))}
        </div>
      )}
      <ProviderDialog provider={editing} open={open} onOpenChange={setOpen} />
    </Section>
  );
}

// ------------------------------------------------------------------ model profiles
function ModelDialog({ model, providers, open, onOpenChange }: { model?: ModelProfile; providers: Provider[]; open: boolean; onOpenChange: (o: boolean) => void }) {
  const empty = { provider_id: providers[0]?.id ?? "", name: "", model_identifier: "", temperature: 0.2, max_output_tokens: 4096, context_window: 32768, supports_structured_output: true, enabled: true, assign_to_unassigned_agents: false };
  const [form, setForm] = useState(empty);
  useEffect(() => {
    if (open) setForm(model ? { ...empty, ...model, assign_to_unassigned_agents: false } : { ...empty, assign_to_unassigned_agents: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, model]);
  const save = useSave((body: typeof form) => (model ? put(`/admin/ai/models/${model.id}`, body) : post("/admin/ai/models", body)),
    [["admin", "models"], ["admin", "agents"]], () => onOpenChange(false));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={model ? `Edit ${model.name}` : "Add model profile"} description="A named model configuration that agents can be assigned to."
        footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate(form)}><Save /> Save</Button></>}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Provider" className="sm:col-span-2"><Select value={form.provider_id} onChange={(e) => setForm({ ...form, provider_id: e.target.value })}>{providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Field label="Profile name" required><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Coder — large" /></Field>
          <Field label="Model identifier" required hint="As served by the endpoint"><Input value={form.model_identifier} onChange={(e) => setForm({ ...form, model_identifier: e.target.value })} className="font-mono" /></Field>
          <Field label="Temperature"><Input type="number" step="0.1" min={0} max={2} value={form.temperature} onChange={(e) => setForm({ ...form, temperature: Number(e.target.value) })} /></Field>
          <Field label="Max output tokens"><Input type="number" value={form.max_output_tokens} onChange={(e) => setForm({ ...form, max_output_tokens: Number(e.target.value) })} /></Field>
          <Field label="Context window (tokens)"><Input type="number" value={form.context_window} onChange={(e) => setForm({ ...form, context_window: Number(e.target.value) })} /></Field>
          <div className="sm:col-span-2">
            <Switch label="Supports structured output (json_schema)" description="Disable for servers without guided decoding; JSON mode + validation is used instead." checked={form.supports_structured_output} onChange={(v) => setForm({ ...form, supports_structured_output: v })} />
            <Switch label="Enabled" checked={form.enabled} onChange={(v) => setForm({ ...form, enabled: v })} />
            {!model && <Switch label="Assign to agents without a model" checked={form.assign_to_unassigned_agents} onChange={(v) => setForm({ ...form, assign_to_unassigned_agents: v })} />}
          </div>
          {save.error && <div className="sm:col-span-2"><ErrorState error={save.error} /></div>}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ModelsTab({ canManage }: { canManage: boolean }) {
  const providers = useQuery({ queryKey: ["admin", "providers"], queryFn: () => get<Provider[]>("/admin/ai/providers") });
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "models"], queryFn: () => get<ModelProfile[]>("/admin/ai/models") });
  const [editing, setEditing] = useState<ModelProfile | undefined>();
  const [open, setOpen] = useState(false);
  return (
    <Section title="Model profiles" description="No model names are hard-coded: agents resolve their model profile at every step."
      action={canManage && <Button variant="primary" size="sm" disabled={!providers.data?.length} onClick={() => { setEditing(undefined); setOpen(true); }}><Plus /> Add model</Button>}>
      {error && <ErrorState error={error} />}
      {isLoading ? <Skeleton className="h-32" /> : !data?.length ? <Card><EmptyState icon={<Cpu />} title="No model profiles" description={providers.data?.length ? "Add a model served by your provider." : "Add an AI provider first."} /></Card> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["Profile", "Model", "Provider", "Context", "Output", "Temp", "Structured", "Status", ""].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y">
              {data.map((m) => (
                <tr key={m.id}>
                  <td className="px-4 py-2.5 font-medium">{m.name}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{m.model_identifier}</td>
                  <td className="px-4 py-2.5">{m.provider_name}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{m.context_window.toLocaleString()}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{m.max_output_tokens.toLocaleString()}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{m.temperature}</td>
                  <td className="px-4 py-2.5">{m.supports_structured_output ? <Badge tone="success">json_schema</Badge> : <Badge>JSON mode</Badge>}</td>
                  <td className="px-4 py-2.5"><Badge tone={m.enabled ? "success" : "neutral"}>{m.enabled ? "Enabled" : "Disabled"}</Badge></td>
                  <td className="px-4 py-2.5">{canManage && <Button size="sm" variant="ghost" onClick={() => { setEditing(m); setOpen(true); }}>Edit</Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <ModelDialog model={editing} providers={providers.data ?? []} open={open} onOpenChange={setOpen} />
    </Section>
  );
}

// ------------------------------------------------------------------ agents & prompts
function AgentEditor({ agent, models, canManage }: { agent: Agent; models: ModelProfile[]; canManage: boolean }) {
  const [form, setForm] = useState(agent);
  useEffect(() => setForm(agent), [agent]);
  const prompts = useQuery({ queryKey: ["admin", "prompts", agent.id], queryFn: () => get<PromptVersion[]>(`/admin/agents/${agent.id}/prompts`), enabled: agent.uses_llm });
  const active = prompts.data?.find((p) => p.is_active);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");
  const [viewing, setViewing] = useState<PromptVersion | null>(null);
  useEffect(() => { if (active) setDraft(active.content); }, [active]);

  const saveAgent = useSave((f: Agent) => put(`/admin/agents/${agent.id}`, {
    display_name: f.display_name, description: f.description, enabled: f.enabled, model_profile_id: f.model_profile_id || null,
    max_iterations: f.max_iterations, max_tokens: f.max_tokens || null, timeout_seconds: f.timeout_seconds, retry_limit: f.retry_limit,
    allowed_tools: f.allowed_tools, required_approval: f.required_approval, configuration: f.configuration,
  }), [["admin", "agents"]]);
  const savePrompt = useSave(() => post(`/admin/agents/${agent.id}/prompts`, { content: draft, change_note: note || null, activate: true }),
    [["admin", "prompts", agent.id], ["admin", "agents"]], () => setNote(""));
  const activate = useSave((v: number) => post(`/admin/agents/${agent.id}/prompts/${v}/activate`), [["admin", "prompts", agent.id], ["admin", "agents"]], () => setViewing(null));
  const dirty = active ? draft.trim() !== active.content.trim() : draft.trim().length > 0;

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader title={agent.display_name} description={agent.description ?? agent.name} action={<Badge tone={agent.enabled ? "success" : "neutral"}>{agent.enabled ? "Enabled" : "Disabled"}</Badge>} />
        <CardBody className="grid gap-3 pt-0 sm:grid-cols-2">
          {agent.uses_llm ? (
            <Field label="Model profile" className="sm:col-span-2">
              <Select value={form.model_profile_id ?? ""} disabled={!canManage} onChange={(e) => setForm({ ...form, model_profile_id: e.target.value || null })}>
                <option value="">— Not assigned (agent cannot run) —</option>
                {models.map((m) => <option key={m.id} value={m.id}>{m.name} · {m.model_identifier}</option>)}
              </Select>
            </Field>
          ) : <div className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground sm:col-span-2">This agent is deterministic (GitLab API operations) and does not use an LLM.</div>}
          <Field label="Timeout (seconds)"><Input type="number" disabled={!canManage} value={form.timeout_seconds} onChange={(e) => setForm({ ...form, timeout_seconds: Number(e.target.value) })} /></Field>
          <Field label="LLM retry limit"><Input type="number" disabled={!canManage} value={form.retry_limit} onChange={(e) => setForm({ ...form, retry_limit: Number(e.target.value) })} /></Field>
          <Field label="Max output tokens override" hint="Empty = model profile default"><Input type="number" disabled={!canManage} value={form.max_tokens ?? ""} onChange={(e) => setForm({ ...form, max_tokens: e.target.value ? Number(e.target.value) : null })} /></Field>
          <Field label="Allowed tools" hint="Can only be narrowed"><Input disabled value={form.allowed_tools.join(", ") || "—"} /></Field>
          <div className="sm:col-span-2"><Switch label="Enabled" checked={form.enabled} disabled={!canManage} onChange={(v) => setForm({ ...form, enabled: v })} /></div>
          {saveAgent.error && <div className="sm:col-span-2"><ErrorState error={saveAgent.error} /></div>}
          {canManage && <div className="sm:col-span-2"><Button variant="primary" size="sm" loading={saveAgent.isPending} onClick={() => saveAgent.mutate(form)}><Save /> Save agent settings</Button></div>}
        </CardBody>
      </Card>

      {agent.uses_llm && (
        <Card>
          <CardHeader title="System prompt" description={`Active version v${agent.active_prompt_version ?? "—"} · a platform security preamble is always appended and cannot be removed.`} />
          <CardBody className="grid gap-4 pt-0 xl:grid-cols-[1fr_260px]">
            <div className="space-y-2">
              <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} disabled={!canManage} rows={18} className="font-mono text-xs leading-relaxed" aria-label="Prompt content" />
              {canManage && (
                <div className="flex items-center gap-2">
                  <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Change note (what and why)" className="flex-1" />
                  <Button variant="primary" size="sm" disabled={!dirty} loading={savePrompt.isPending} onClick={() => savePrompt.mutate(undefined)}><Save /> Save as new version</Button>
                </div>
              )}
              {savePrompt.error && <ErrorState error={savePrompt.error} />}
            </div>
            <div>
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground"><History className="size-3.5" /> Version history</div>
              <ul className="max-h-[420px] space-y-1.5 overflow-y-auto">
                {prompts.data?.map((p) => (
                  <li key={p.id}>
                    <button onClick={() => setViewing(p)} className="w-full rounded-md border px-3 py-2 text-left text-xs hover:bg-muted">
                      <div className="flex items-center justify-between"><span className="font-semibold">v{p.version}</span>{p.is_active && <Badge tone="success">Active</Badge>}</div>
                      <div className="mt-0.5 line-clamp-1 text-muted-foreground">{p.change_note ?? (p.version === 1 ? "Default prompt" : "No note")}</div>
                      <div className="text-muted-foreground">{p.created_by ?? "system"} · {formatDateTime(p.created_at)}</div>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </CardBody>
        </Card>
      )}
      <Dialog open={Boolean(viewing)} onOpenChange={(o) => !o && setViewing(null)}>
        {viewing && (
          <DialogContent title={`${agent.display_name} — prompt v${viewing.version}`} className="max-w-3xl"
            footer={<>
              <Button onClick={() => setViewing(null)}>Close</Button>
              {canManage && !viewing.is_active && <Button variant="primary" loading={activate.isPending} onClick={() => activate.mutate(viewing.version)}>Activate v{viewing.version}</Button>}
            </>}>
            <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 font-mono text-xs">{viewing.content}</pre>
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}

function AgentsTab({ canManage }: { canManage: boolean }) {
  const agents = useQuery({ queryKey: ["admin", "agents"], queryFn: () => get<Agent[]>("/admin/agents") });
  const models = useQuery({ queryKey: ["admin", "models"], queryFn: () => get<ModelProfile[]>("/admin/ai/models") });
  const [selected, setSelected] = useState<string | null>(null);
  if (agents.isLoading) return <Skeleton className="h-64" />;
  if (agents.error) return <ErrorState error={agents.error} />;
  const list = agents.data ?? [];
  const current = list.find((a) => a.id === selected) ?? list[0];
  return (
    <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
      <Card className="h-fit p-2">
        {list.map((a) => (
          <button key={a.id} onClick={() => setSelected(a.id)} className={`flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm ${current?.id === a.id ? "bg-primary-soft text-primary" : "hover:bg-muted"}`}>
            <Bot className="size-4" />
            <span className="min-w-0 flex-1"><span className="block truncate font-medium">{a.display_name}</span>
              <span className="block truncate text-xs text-muted-foreground">{a.uses_llm ? a.model_profile_name ?? "No model assigned" : "Deterministic"}</span></span>
            {a.uses_llm && !a.model_profile_id && <span className="size-2 rounded-full bg-warning" title="No model assigned" />}
          </button>
        ))}
      </Card>
      {current && <AgentEditor agent={current} models={models.data ?? []} canManage={canManage} />}
    </div>
  );
}

export default function AdminAiPage() {
  const { has } = usePermissions();
  const canManage = has("settings.manage");
  return (
    <Page>
      <PageHeader title="AI & Agents" description="Configure inference endpoints, model profiles, agent limits and prompts at runtime — changes apply to the next agent step without rebuilding or restarting." />
      <Tabs defaultValue="providers">
        <TabsList>
          <TabsTrigger value="providers"><Server />Providers</TabsTrigger>
          <TabsTrigger value="models"><Cpu />Model profiles</TabsTrigger>
          <TabsTrigger value="agents"><Bot />Agents & prompts</TabsTrigger>
        </TabsList>
        <TabsContent value="providers"><ProvidersTab canManage={canManage} /></TabsContent>
        <TabsContent value="models"><ModelsTab canManage={canManage} /></TabsContent>
        <TabsContent value="agents"><AgentsTab canManage={canManage} /></TabsContent>
      </Tabs>
    </Page>
  );
}
