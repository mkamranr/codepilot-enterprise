import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, Boxes, Braces, DatabaseZap, ExternalLink, FileCode2, GitCommitHorizontal, Network, RefreshCw, Search, Sparkles, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { ProgressLine } from "@/components/ui/visuals";
import { get, post } from "@/lib/api";
import type { FileDependencies, IndexRun, IndexStatus, Page as PageT, Project, RepositorySummary, SearchHit, SearchMode, SearchResponse } from "@/lib/types";
import { cn, formatDuration, timeAgo } from "@/lib/utils";

const MODES: { value: SearchMode; label: string; hint: string }[] = [
  { value: "hybrid", label: "Hybrid", hint: "Semantic + keyword, fused" },
  { value: "semantic", label: "Semantic", hint: "Meaning, not exact words" },
  { value: "keyword", label: "Keyword", hint: "Full-text over code" },
  { value: "exact", label: "Exact", hint: "Exact substring" },
  { value: "symbol", label: "Symbols", hint: "Functions, classes, methods" },
  { value: "file", label: "Files", hint: "Path lookup" },
];
const RUN_TONE: Record<IndexRun["status"], BadgeTone> = { pending: "info", running: "info", completed: "success", up_to_date: "success", failed: "danger" };
const RUN_LABEL: Record<IndexRun["status"], string> = { pending: "Queued", running: "Indexing", completed: "Indexed", up_to_date: "Up to date", failed: "Failed" };
const PHASES: Record<string, string> = { queued: "Waiting for a worker", resolving: "Checking branch head", downloading: "Downloading repository", scanning: "Scanning files", parsing: "Parsing symbols & chunks", embedding: "Embedding chunks", done: "Done" };
const METHOD_TONE: Record<string, BadgeTone> = { GET: "success", POST: "primary", PUT: "warning", PATCH: "warning", DELETE: "danger" };

interface Branch { name: string; default: boolean }

function short(sha?: string | null) { return sha ? sha.slice(0, 8) : "—"; }

function blobUrl(project: Project, branch: string, path: string, line?: number) {
  return project.web_url ? `${project.web_url}/-/blob/${encodeURIComponent(branch)}/${path}${line ? `#L${line}` : ""}` : undefined;
}

function RunProgress({ run }: { run: IndexRun }) {
  const s = run.stats;
  const pct = s.phase === "embedding" && run.chunk_count ? (100 * (s.chunks_embedded ?? 0)) / Math.max(1, run.chunk_count)
    : s.files_total ? (100 * (s.files_processed ?? 0)) / s.files_total : run.status === "pending" ? 2 : 10;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-sm">
        <span className="flex items-center gap-2 font-medium"><RefreshCw className="size-4 animate-spin text-info" />{PHASES[s.phase ?? "queued"] ?? s.phase}</span>
        <span className="text-xs text-muted-foreground">{s.files_total ? `${s.files_processed ?? 0} / ${s.files_total} files` : ""}{s.chunks_embedded ? ` · ${s.chunks_embedded} chunks embedded` : ""}</span>
      </div>
      <ProgressLine value={pct} />
      <div className="text-xs text-muted-foreground">{run.mode === "full" ? "Full rebuild" : "Incremental"} · started {timeAgo(run.started_at ?? run.created_at)}{run.triggered_by ? ` by @${run.triggered_by}` : ""}</div>
    </div>
  );
}

function Stat({ icon, label, value }: { icon: React.ReactNode; label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 rounded-lg border px-3 py-2.5">
      <span className="flex size-8 items-center justify-center rounded-md bg-primary-soft text-primary [&_svg]:size-4">{icon}</span>
      <div><div className="text-base font-semibold leading-tight">{value}</div><div className="text-xs text-muted-foreground">{label}</div></div>
    </div>
  );
}

function IndexCard({ project, branch, setBranch, status, branches }: { project: Project; branch: string; setBranch: (b: string) => void; status?: IndexStatus; branches: Branch[] }) {
  const qc = useQueryClient();
  const start = useMutation({
    mutationFn: (full: boolean) => post<IndexRun>(`/projects/${project.id}/index`, { branch, full }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["index", project.id] }),
  });
  const indexed = status?.indexed;
  const current = status?.current;
  const failed = status?.latest?.status === "failed" ? status.latest : null;
  const names = Array.from(new Set([branch, ...branches.map((b) => b.name), ...(status?.indexed_branches ?? [])]));
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2"><DatabaseZap className="size-4 text-primary" />Repository index</span>}
        description="Incremental index of symbols, dependencies and code chunks. Built with your GitLab permissions."
        action={
          <div className="flex items-center gap-2">
            <Select aria-label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)} className="h-9 w-44">
              {names.map((b) => <option key={b} value={b}>{b}{status?.indexed_branches.includes(b) ? " · indexed" : ""}</option>)}
            </Select>
            {status?.enabled !== false && (
              <>
                <Button variant="primary" loading={start.isPending && !start.variables} disabled={Boolean(current)} onClick={() => start.mutate(false)}>
                  <RefreshCw />{indexed ? "Update index" : "Index branch"}
                </Button>
                {indexed && <Button disabled={Boolean(current)} loading={start.isPending && start.variables} onClick={() => start.mutate(true)} title="Re-parse and re-embed every file">Full rebuild</Button>}
              </>
            )}
          </div>
        } />
      <CardBody className="space-y-4">
        {start.error && <ErrorState error={start.error} />}
        {status?.enabled === false && <div className="rounded-md border bg-warning-soft px-3 py-2 text-sm">Repository indexing is disabled by an administrator.</div>}
        {current && <RunProgress run={current} />}
        {failed && !current && (
          <div className="flex items-start gap-2 rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-sm text-danger">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" /><div><b>Last run failed</b> {timeAgo(failed.completed_at)} — {failed.error}</div>
          </div>
        )}
        {indexed ? (
          <>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Stat icon={<FileCode2 />} label="Files" value={indexed.file_count.toLocaleString()} />
              <Stat icon={<Braces />} label="Symbols" value={indexed.symbol_count.toLocaleString()} />
              <Stat icon={<Boxes />} label="Chunks" value={indexed.chunk_count.toLocaleString()} />
              <Stat icon={<GitCommitHorizontal />} label={`Indexed ${timeAgo(indexed.completed_at)}`} value={<span className="font-mono">{short(indexed.commit_sha)}</span>} />
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              {status?.semantic.enabled
                ? <Badge tone="success"><Sparkles />Semantic search on · {status.semantic.model}</Badge>
                : <Badge tone="neutral" title={status?.semantic.reason ?? undefined}><Sparkles />Semantic search off</Badge>}
              {indexed.stats.status === "failed" && <Badge tone="warning" title={indexed.stats.reason ?? undefined}><AlertTriangle />Embedding failed last run</Badge>}
              {status?.auto_refresh_minutes ? <Badge tone="outline">Auto-refresh every {status.auto_refresh_minutes} min</Badge> : null}
              {!status?.semantic.enabled && status?.semantic.reason && <span>{status.semantic.reason}</span>}
            </div>
          </>
        ) : !current && (
          <EmptyState icon={<DatabaseZap />} title={`“${branch}” is not indexed yet`}
            description="Indexing lets you search this repository by meaning, symbol or text, see file dependencies, and gives agents better context. Only changed files are processed on later runs." />
        )}
      </CardBody>
    </Card>
  );
}

function Snippet({ hit }: { hit: SearchHit }) {
  const lines = hit.snippet.split("\n");
  const first = hit.snippet_start_line || hit.start_line;
  return (
    <pre className="overflow-x-auto rounded-md bg-muted/60 py-2 text-xs leading-5">
      {lines.map((ln, i) => (
        <div key={i} className="flex"><span className="w-12 shrink-0 select-none pr-3 text-right text-muted-foreground/70">{first + i}</span><code className="whitespace-pre pr-3">{ln || " "}</code></div>
      ))}
    </pre>
  );
}

function SearchPanel({ project, branch, semanticEnabled, onDeps }: { project: Project; branch: string; semanticEnabled: boolean; onDeps: (path: string) => void }) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const search = useMutation({ mutationFn: (v: { query: string; mode: SearchMode }) => post<SearchResponse>(`/projects/${project.id}/search`, { ...v, branch, limit: 25 }) });
  const submit = (e?: FormEvent) => { e?.preventDefault(); if (query.trim() || mode === "file" || mode === "symbol") search.mutate({ query, mode }); };
  const pick = (m: SearchMode) => { setMode(m); if (search.data || query.trim()) search.mutate({ query, mode: m }); };
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2"><Search className="size-4 text-primary" />Code search</span>}
        description={search.data ? `${search.data.items.length} results on ${search.data.branch} @ ${short(search.data.commit_sha)}` : `Searching ${branch}`} />
      <CardBody className="space-y-3">
        <form onSubmit={submit} className="flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input aria-label="Search code" value={query} onChange={(e) => setQuery(e.target.value)} className="pl-9"
              placeholder={mode === "semantic" || mode === "hybrid" ? "e.g. where are discounts applied to invoices?" : mode === "symbol" ? "Function or class name" : mode === "file" ? "Path fragment" : "Text to find"} />
          </div>
          <Button type="submit" variant="primary" loading={search.isPending}>Search</Button>
        </form>
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Search mode">
          {MODES.map((m) => {
            const off = m.value === "semantic" && !semanticEnabled;
            return (
              <button key={m.value} type="button" role="radio" aria-checked={mode === m.value} disabled={off} title={off ? "Assign an embedding model in Admin Settings to enable semantic search" : m.hint}
                onClick={() => pick(m.value)}
                className={cn("rounded-full border px-3 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                  mode === m.value ? "border-primary bg-primary-soft text-primary" : "hover:bg-muted")}>
                {m.label}
              </button>
            );
          })}
        </div>
        {search.error && <ErrorState error={search.error} />}
        {search.data && search.data.items.length === 0 && <EmptyState icon={<Search />} title="No matches" description="Try another mode or fewer words." />}
        <ul className="space-y-3">
          {search.data?.items.map((h, i) => (
            <li key={`${h.path}:${h.start_line}:${i}`} className="rounded-lg border p-3">
              <div className="flex items-start gap-2">
                <a href={blobUrl(project, branch, h.path, h.start_line)} target="_blank" rel="noreferrer" className="min-w-0 break-all font-mono text-sm font-medium text-primary hover:underline">
                  {h.path}{h.kind !== "file" ? `:${h.start_line}${h.end_line !== h.start_line ? `-${h.end_line}` : ""}` : ""}
                </a>
                <span className="ml-auto flex shrink-0 items-center gap-1">
                  <Button size="sm" variant="ghost" onClick={() => onDeps(h.path)}><Network />Dependencies</Button>
                  {project.web_url && <Button size="sm" variant="ghost" asChild><a href={blobUrl(project, branch, h.path, h.start_line)} target="_blank" rel="noreferrer" aria-label="Open in GitLab"><ExternalLink /></a></Button>}
                </span>
              </div>
              <div className="mb-2 mt-1 flex flex-wrap items-center gap-1.5">
                {h.symbol_name && <Badge tone="primary">{h.chunk_type} {h.symbol_name}</Badge>}
                {!h.symbol_name && h.chunk_type && <Badge>{h.chunk_type}</Badge>}
                {h.sources.map((s) => <Badge key={s} tone={s === "semantic" ? "info" : "outline"}>{s}</Badge>)}
              </div>
              {h.kind === "chunk" ? <Snippet hit={h} /> : <div className="text-xs text-muted-foreground">{h.snippet}</div>}
            </li>
          ))}
        </ul>
      </CardBody>
    </Card>
  );
}

function DependencyPanel({ project, branch, path, onClose, onOpen }: { project: Project; branch: string; path: string; onClose: () => void; onOpen: (p: string) => void }) {
  const deps = useQuery({ queryKey: ["index", project.id, "deps", branch, path], queryFn: () => get<FileDependencies>(`/projects/${project.id}/dependencies`, { path, branch }) });
  const list = (items: string[], icon: React.ReactNode, empty: string) => items.length === 0 ? <div className="text-xs text-muted-foreground">{empty}</div> : (
    <ul className="space-y-1">{items.map((p) => <li key={p}><button onClick={() => onOpen(p)} className="flex items-center gap-1.5 text-left font-mono text-xs hover:text-primary">{icon}{p}</button></li>)}</ul>
  );
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2"><Network className="size-4 text-primary" />Dependencies</span>} description={<span className="font-mono">{path}</span>}
        action={<Button size="sm" variant="ghost" onClick={onClose} aria-label="Close dependencies"><X /></Button>} />
      <CardBody className="space-y-4 text-sm">
        {deps.isLoading ? <Skeleton className="h-32" /> : deps.error ? <ErrorState error={deps.error} /> : deps.data && (
          <>
            <div><div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Imports</div>{list(deps.data.imports.map((d) => d.path), <ArrowUpRight className="size-3.5" />, "No internal imports.")}</div>
            <div><div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Imported by</div>{list(deps.data.imported_by, <ArrowDownLeft className="size-3.5" />, "Nothing imports this file.")}</div>
            <div><div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">External packages</div>
              {deps.data.external.length ? <div className="flex flex-wrap gap-1.5">{deps.data.external.map((m) => <Badge key={m} tone="outline" className="font-mono">{m}</Badge>)}</div> : <div className="text-xs text-muted-foreground">None.</div>}</div>
            {project.web_url && <a href={blobUrl(project, branch, path)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">Open in GitLab <ExternalLink className="size-3" /></a>}
          </>
        )}
      </CardBody>
    </Card>
  );
}

const ROLE_LABEL: Record<string, string> = { source: "Source", test: "Tests", api: "API", model: "Data models", config: "Config", docs: "Docs", build: "Build" };
const LANG_COLORS = ["bg-primary", "bg-info", "bg-success", "bg-warning", "bg-danger", "bg-muted-foreground"];

function SummaryCard({ summary }: { summary?: RepositorySummary }) {
  const s = summary?.index?.summary;
  if (!s) return null;
  const totalLang = s.languages.reduce((n, l) => n + l.files, 0) || 1;
  return (
    <Card>
      <CardHeader title="Repository summary" description={`From the index at ${short(summary?.index?.commit_sha)}`} />
      <CardBody className="space-y-5">
        <div>
          <div className="flex h-2.5 overflow-hidden rounded-full bg-muted">
            {s.languages.slice(0, 6).map((l, i) => <div key={l.language} className={LANG_COLORS[i]} style={{ width: `${(100 * l.files) / totalLang}%` }} title={`${l.language}: ${l.files} files`} />)}
          </div>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
            {s.languages.slice(0, 6).map((l, i) => <span key={l.language} className="flex items-center gap-1.5"><span className={cn("size-2 rounded-full", LANG_COLORS[i])} />{l.language} <span className="text-muted-foreground">{l.files} files · {l.lines.toLocaleString()} lines</span></span>)}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {Object.entries(s.roles).sort((a, b) => b[1] - a[1]).map(([role, n]) => <Badge key={role} tone="outline">{ROLE_LABEL[role] ?? role} · {n}</Badge>)}
        </div>
        {s.frameworks.length > 0 && <div><div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Frameworks</div><div className="flex flex-wrap gap-1.5">{s.frameworks.map((f) => <Badge key={f} tone="primary">{f}</Badge>)}</div></div>}
        {s.api_endpoints.count > 0 && (
          <div>
            <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">API endpoints ({s.api_endpoints.count})</div>
            <ul className="space-y-1">{s.api_endpoints.items.slice(0, 8).map((e, i) => (
              <li key={i} className="flex items-center gap-2 text-xs"><Badge tone={METHOD_TONE[e.method] ?? "neutral"} className="w-14 justify-center font-mono">{e.method}</Badge><span className="font-mono">{e.path}</span><span className="ml-auto truncate text-muted-foreground">{e.file}:{e.line}</span></li>
            ))}</ul>
          </div>
        )}
        {s.data_models.count > 0 && (
          <div><div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Data models ({s.data_models.count})</div>
            <div className="flex flex-wrap gap-1.5">{s.data_models.items.slice(0, 16).map((m) => <Badge key={`${m.file}:${m.name}`} tone="outline" title={`${m.file}:${m.line}`} className="font-mono">{m.name}</Badge>)}</div></div>
        )}
        <div className="grid grid-cols-3 gap-3 border-t pt-4 text-center text-xs">
          <div><div className="text-base font-semibold">{s.test_files}</div><div className="text-muted-foreground">Test files</div></div>
          <div><div className="text-base font-semibold">{s.dependencies.internal ?? 0}</div><div className="text-muted-foreground">Internal imports</div></div>
          <div><div className="text-base font-semibold">{s.dependencies.external ?? 0}</div><div className="text-muted-foreground">External imports</div></div>
        </div>
      </CardBody>
    </Card>
  );
}

function HistoryCard({ project, branch, live }: { project: Project; branch: string; live: boolean }) {
  const runs = useQuery({ queryKey: ["index", project.id, "history", branch], queryFn: () => get<{ items: IndexRun[] }>(`/projects/${project.id}/index/history`, { branch }), refetchInterval: live ? 3000 : false });
  const items = runs.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Card className="overflow-hidden">
      <CardHeader title="Index history" description="Each run processes only files that changed since the previous one." />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-y bg-muted/40 text-left text-xs text-muted-foreground">
            <tr><th className="px-5 py-2 font-medium">Status</th><th className="px-3 py-2 font-medium">Commit</th><th className="px-3 py-2 font-medium">Run</th><th className="px-3 py-2 font-medium">Changes</th><th className="px-3 py-2 font-medium">Embedded</th><th className="px-3 py-2 font-medium">Duration</th><th className="px-3 py-2 font-medium">By</th><th className="px-5 py-2 font-medium">When</th></tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.id} className="border-b last:border-0">
                <td className="px-5 py-2.5"><Badge tone={RUN_TONE[r.status]} title={r.error ?? undefined}>{RUN_LABEL[r.status]}</Badge></td>
                <td className="px-3 py-2.5 font-mono text-xs">{short(r.commit_sha)}</td>
                <td className="px-3 py-2.5 text-xs">{r.mode === "full" ? "Full" : "Incremental"}{r.trigger === "auto" ? " · auto" : ""}</td>
                <td className="px-3 py-2.5 text-xs">
                  {r.status === "completed" ? <span className="space-x-2"><span className="text-success">+{r.stats.files_added ?? 0}</span><span className="text-warning">~{r.stats.files_changed ?? 0}</span><span className="text-danger">−{r.stats.files_removed ?? 0}</span></span> : "—"}
                </td>
                <td className="px-3 py-2.5 text-xs">{r.stats.chunks_embedded ?? 0}</td>
                <td className="px-3 py-2.5 text-xs">{r.stats.duration_ms != null ? formatDuration(r.stats.duration_ms) : "—"}</td>
                <td className="px-3 py-2.5 text-xs">{r.triggered_by ? `@${r.triggered_by}` : "—"}</td>
                <td className="px-5 py-2.5 text-xs text-muted-foreground">{timeAgo(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** Project → Code Intelligence: index status/progress, hybrid code search, dependencies, summary, history. */
export function CodeIntelligenceTab({ project }: { project: Project }) {
  const [branch, setBranch] = useState(project.default_branch ?? "main");
  const [depsPath, setDepsPath] = useState<string | null>(null);
  const branches = useQuery({ queryKey: ["projects", project.gitlab_project_id, "branches"], queryFn: () => get<PageT<Branch>>(`/gitlab/projects/${project.gitlab_project_id}/branches`) });
  const status = useQuery({
    queryKey: ["index", project.id, "status", branch], enabled: Boolean(project.id),
    queryFn: () => get<IndexStatus>(`/projects/${project.id}/index/status`, { branch }),
    refetchInterval: (q) => (q.state.data?.current ? 2000 : false),
  });
  const indexedCommit = status.data?.indexed?.commit_sha;
  const summary = useQuery({
    queryKey: ["index", project.id, "summary", branch, indexedCommit], enabled: Boolean(indexedCommit),
    queryFn: () => get<RepositorySummary>(`/projects/${project.id}/repository-summary`, { branch }),
  });
  if (!project.id) return <EmptyState icon={<DatabaseZap />} title="Project not registered yet" description="Open the project once with GitLab access to enable indexing." />;
  if (status.error) return <ErrorState error={status.error} retry={() => status.refetch()} />;
  const ready = Boolean(status.data?.indexed);
  return (
    <div className="space-y-6">
      {status.isLoading ? <Skeleton className="h-40" /> : <IndexCard project={project} branch={branch} setBranch={(b) => { setBranch(b); setDepsPath(null); }} status={status.data} branches={branches.data?.items ?? []} />}
      {ready && (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
          <SearchPanel project={project} branch={branch} semanticEnabled={Boolean(status.data?.semantic.enabled)} onDeps={setDepsPath} />
          <div className="space-y-6">
            {depsPath && <DependencyPanel project={project} branch={branch} path={depsPath} onClose={() => setDepsPath(null)} onOpen={setDepsPath} />}
            <SummaryCard summary={summary.data} />
          </div>
        </div>
      )}
      <HistoryCard project={project} branch={branch} live={Boolean(status.data?.current)} />
    </div>
  );
}
