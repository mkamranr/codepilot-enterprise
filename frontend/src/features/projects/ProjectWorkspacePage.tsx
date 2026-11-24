import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, ChevronRight, ExternalLink, File, Folder, GitBranch, GitMerge, LayoutGrid, Lock, Play, Rocket, Search } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Page } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { GitLabMark, PROJECT_STATUS, Pill, ProgressLine, ProjectIcon, Ring } from "@/components/ui/visuals";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CreateTaskDialog } from "@/features/tasks/CreateTaskDialog";
import { CodeIntelligenceTab } from "./CodeIntelligenceTab";
import { StatusBadge } from "@/features/tasks/components";
import { usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import type { Issue, Page as PageT, Project, TaskEvent, TaskRow } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";

interface Branch { name: string; default: boolean; protected: boolean; merged: boolean; web_url: string | null; commit: { short_id: string; title: string; author_name: string; committed_date: string } }
interface TreeEntry { name: string; path: string; type: "tree" | "blob" }
interface MrRow { iid: number; title: string; state: string; source_branch: string; target_branch: string; author: string | null; labels: string[]; web_url: string; updated_at: string }

function RepositoryBrowser({ project }: { project: Project }) {
  const [path, setPath] = useState("");
  const [file, setFile] = useState<string | null>(null);
  const ref = project.default_branch ?? "main";
  const tree = useQuery({ queryKey: ["projects", project.gitlab_project_id, "tree", path], queryFn: () => get<PageT<TreeEntry>>(`/gitlab/projects/${project.gitlab_project_id}/repository/tree`, { path, ref }) });
  const content = useQuery({
    queryKey: ["projects", project.gitlab_project_id, "file", file], enabled: Boolean(file),
    queryFn: () => get<{ content: string | null; binary: boolean; too_large: boolean; size: number }>(`/gitlab/projects/${project.gitlab_project_id}/repository/files`, { path: file!, ref }),
  });
  const crumbs = path ? path.split("/") : [];
  return (
    <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-1 border-b px-4 py-2.5 text-xs">
          <button className="font-medium text-primary" onClick={() => { setPath(""); setFile(null); }}>{project.name}</button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-1"><ChevronRight className="size-3" />
              <button className="hover:text-primary" onClick={() => setPath(crumbs.slice(0, i + 1).join("/"))}>{c}</button>
            </span>
          ))}
        </div>
        {tree.isLoading ? <Skeleton className="m-3 h-60" /> : tree.error ? <div className="p-3"><ErrorState error={tree.error} /></div> : (
          <ul className="max-h-[560px] overflow-y-auto p-2">
            {tree.data?.items.map((e) => (
              <li key={e.path}>
                <button onClick={() => (e.type === "tree" ? setPath(e.path) : setFile(e.path))}
                  className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-muted ${file === e.path ? "bg-primary-soft" : ""}`}>
                  {e.type === "tree" ? <Folder className="size-4 text-primary" /> : <File className="size-4 text-muted-foreground" />}{e.name}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card className="min-w-0 overflow-hidden">
        {!file ? <EmptyState icon={<File />} title="Select a file" description={`Browsing ${ref} with your GitLab permissions (read-only).`} /> : (
          <>
            <div className="border-b px-4 py-2.5 font-mono text-xs">{file}</div>
            {content.isLoading ? <Skeleton className="m-4 h-80" /> : content.error ? <div className="p-4"><ErrorState error={content.error} /></div>
              : content.data?.binary || content.data?.too_large ? <EmptyState title={content.data.binary ? "Binary file" : "File too large to preview"} />
                : <pre className="max-h-[560px] overflow-auto p-4 font-mono text-xs leading-relaxed">{content.data?.content}</pre>}
          </>
        )}
      </Card>
    </div>
  );
}

function IssuesTab({ project }: { project: Project }) {
  const { has } = usePermissions();
  const [search, setSearch] = useState("");
  const [state, setState] = useState("opened");
  const { data, isLoading, error } = useQuery({
    queryKey: ["projects", project.gitlab_project_id, "issues", state, search],
    queryFn: () => get<PageT<Issue>>(`/gitlab/projects/${project.gitlab_project_id}/issues`, { state, search, per_page: 50 }),
  });
  const canStart = has("tasks.create") && project.access_level >= 30;
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <div className="relative w-72"><Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" /><Input className="pl-8" placeholder="Search issues…" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
        {["opened", "closed", "all"].map((s) => <Button key={s} size="sm" variant={state === s ? "primary" : "ghost"} onClick={() => setState(s)} className="capitalize">{s}</Button>)}
      </div>
      {error ? <div className="p-4"><ErrorState error={error} /></div> : isLoading ? <Skeleton className="m-4 h-40" /> : !data?.items.length ? <EmptyState title="No issues" /> : (
        <ul className="divide-y">
          {data.items.map((i) => (
            <li key={i.iid} className="flex items-center gap-4 px-4 py-3">
              <div className="min-w-0 flex-1">
                <a href={i.web_url} target="_blank" rel="noreferrer" className="font-medium hover:text-primary">{i.title}</a>
                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                  #{i.iid} · opened by {i.author} · {timeAgo(i.created_at)}
                  {i.labels.slice(0, 4).map((l) => <Badge key={l} tone="outline">{l}</Badge>)}
                </div>
              </div>
              {canStart && i.state === "opened" && (
                <CreateTaskDialog project={project} issue={i} trigger={<Button size="sm" variant="primary"><Rocket /> Start AI task</Button>} />
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function ProjectWorkspacePage() {
  const { projectId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const { has } = usePermissions();
  const { data: project, isLoading, error } = useQuery({ queryKey: ["project", projectId], queryFn: () => get<Project>(`/gitlab/projects/${projectId}`) });
  const branches = useQuery({ queryKey: ["projects", Number(projectId), "branches"], queryFn: () => get<PageT<Branch>>(`/gitlab/projects/${projectId}/branches`), enabled: tab === "branches" || tab === "overview" });
  const mrs = useQuery({ queryKey: ["projects", projectId, "mrs"], queryFn: () => get<PageT<MrRow>>(`/gitlab/projects/${projectId}/merge-requests`, { per_page: 30 }), enabled: tab === "mrs" });
  const tasks = useQuery({
    queryKey: ["tasks", "project", project?.id], enabled: Boolean(project?.id),
    queryFn: () => get<PageT<TaskRow>>("/tasks", { project_id: project!.id!, per_page: 50 }),
  });
  const activity = useQuery({
    queryKey: ["activity", "project", project?.id], enabled: Boolean(project?.id) && (tab === "overview" || tab === "activity"),
    queryFn: () => get<PageT<TaskEvent>>("/activity", { project_id: project!.id!, per_page: tab === "activity" ? 100 : 5 }),
    refetchInterval: 15_000,
  });
  const [branch, setBranch] = useState("");

  if (isLoading) return <Page><Skeleton className="h-40" /></Page>;
  if (error || !project) return <Page><ErrorState error={error ?? new Error("Project not found")} /></Page>;
  const canCreate = has("tasks.create") && project.access_level >= 30;
  const stats = project.tasks;
  const status = project.status ?? "not_started";
  const branchUrl = project.web_url ? `${project.web_url}/-/tree/${encodeURIComponent(branch || project.default_branch || "")}` : null;

  return (
    <Page>
      <div className="mb-3 flex items-center gap-1.5 text-xs text-muted-foreground">
        <Link to="/projects" className="hover:text-foreground">Projects</Link><ChevronRight className="size-3" /><span className="text-foreground">{project.name}</span>
      </div>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 items-center gap-4">
          <ProjectIcon name={project.name} size="lg" />
          <div className="min-w-0">
            <h1 className="truncate text-[26px] font-bold leading-tight tracking-tight">{project.name}</h1>
            <p className="mt-1 truncate text-sm text-muted-foreground">{project.description || project.path_with_namespace}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Pill className={cn("py-1.5", PROJECT_STATUS[status].className)}>{PROJECT_STATUS[status].label}</Pill>
          {project.web_url && <Button asChild className="bg-primary-soft text-primary hover:bg-primary/15 border-0"><a href={project.web_url} target="_blank" rel="noreferrer">View in GitLab <ExternalLink /></a></Button>}
          {canCreate && <CreateTaskDialog project={project} trigger={<Button variant="primary"><Rocket /> New task</Button>} />}
        </div>
      </div>
      <Tabs value={tab} onValueChange={(t) => setParams({ tab: t }, { replace: true })}>
        <TabsList>
          <TabsTrigger value="overview"><LayoutGrid />Overview</TabsTrigger>
          <TabsTrigger value="tasks">Tasks</TabsTrigger>
          <TabsTrigger value="activity">Agent Activity</TabsTrigger>
          <TabsTrigger value="mrs">Merge Requests</TabsTrigger>
          <TabsTrigger value="issues">Issues</TabsTrigger>
          <TabsTrigger value="repository">Repository</TabsTrigger>
          <TabsTrigger value="intelligence">Code Intelligence</TabsTrigger>
          <TabsTrigger value="branches">Branches</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-[1fr_1.25fr_1fr]">
            <Card>
              <CardHeader title="Project Health" />
              <CardBody className="space-y-5 pt-1">
                <div className="flex justify-center">
                  <Ring size={140} stroke={14} segments={stats && stats.total ? [
                    { value: stats.completed, color: "hsl(var(--success))" }, { value: stats.active + stats.awaiting_approval, color: "hsl(var(--info))" },
                    { value: stats.failed, color: "hsl(var(--warning))" }, { value: Math.max(0, stats.total - stats.completed - stats.active - stats.awaiting_approval - stats.failed), color: "hsl(220 13% 85%)" },
                  ] : [{ value: 1, color: "hsl(var(--muted))" }]}>
                    <div className="text-2xl font-bold leading-none">{stats?.success_rate != null ? `${stats.success_rate}%` : "—"}</div>
                    <div className="mt-1 text-[11px] text-muted-foreground">Success rate</div>
                  </Ring>
                </div>
                <div className="space-y-3 text-sm">
                  {[["Tasks Completed", stats ? `${stats.completed} / ${stats.total}` : "0 / 0"], ["Running now", stats?.active ?? 0],
                    ["Awaiting approval", stats?.awaiting_approval ?? 0], ["Failed", stats?.failed ?? 0]].map(([k, v]) => (
                    <div key={String(k)} className="flex items-center gap-2.5"><CheckCircle2 className="size-4 text-success" /><span className="flex-1 text-slate-600">{k}</span><span className="font-semibold">{v}</span></div>
                  ))}
                </div>
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Recent Activity" action={<button className="text-xs font-medium text-primary" onClick={() => setParams({ tab: "activity" })}>View all →</button>} />
              <CardBody className="space-y-5 pt-1">
                {!activity.data?.items.length ? <EmptyState icon={<Rocket />} title="No activity yet" description="Agent and approval events for this project appear here." /> :
                  activity.data.items.slice(0, 4).map((e) => (
                    <Link key={e.id} to={`/tasks/${e.task_id}`} className="flex gap-3">
                      <span className={cn("mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full",
                        e.level === "error" ? "bg-danger-soft text-danger" : e.event.startsWith("agent.started") ? "bg-info-soft text-info" : "bg-success-soft text-success")}>
                        {e.event.startsWith("agent.started") ? <Play className="size-3.5" /> : <CheckCircle2 className="size-4" />}
                      </span>
                      <span className="min-w-0 flex-1"><span className="line-clamp-1 text-sm font-semibold">{e.message}</span><span className="line-clamp-1 text-xs text-muted-foreground">{e.task_title}</span></span>
                      <span className="shrink-0 text-xs text-muted-foreground">{timeAgo(e.timestamp)}</span>
                    </Link>
                  ))}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Repository" />
              <CardBody className="space-y-5 pt-1">
                <div className="flex items-center gap-3"><GitLabMark className="size-8" /><span className="truncate font-semibold">{project.path_with_namespace}</span></div>
                <div>
                  <div className="mb-1.5 text-sm font-semibold">Branch</div>
                  <Select aria-label="Branch" value={branch || project.default_branch || ""} onChange={(e) => setBranch(e.target.value)}>
                    {(branches.data?.items ?? [{ name: project.default_branch ?? "main", default: true, protected: false } as Branch]).map((b) => (
                      <option key={b.name} value={b.name}>{b.name}{b.protected ? " (protected)" : ""}</option>
                    ))}
                  </Select>
                </div>
                {branchUrl && <Button asChild variant="primary" size="lg" className="w-full"><a href={branchUrl} target="_blank" rel="noreferrer">Open in GitLab <ArrowRight /></a></Button>}
                <div className="space-y-2 border-t pt-4 text-xs">
                  <div className="flex justify-between"><span className="text-muted-foreground">Visibility</span><span className="capitalize">{project.visibility ?? "—"}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Your access</span><span>{project.access_level_name}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Last activity</span><span>{timeAgo(project.last_activity_at)}</span></div>
                </div>
              </CardBody>
            </Card>
          </div>
          <Card>
            <CardHeader title="Recent AI tasks" action={<button className="text-xs font-medium text-primary" onClick={() => setParams({ tab: "tasks" })}>View all →</button>} />
            <CardBody className="pt-0">
              {!tasks.data?.items.length ? <EmptyState icon={<Rocket />} title="No tasks for this project yet" description={canCreate ? "Start one from an issue or with “New task”." : undefined} /> : (
                <div className="divide-y">{tasks.data.items.slice(0, 6).map((t) => (
                  <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-4 py-3 text-sm hover:bg-muted/40">
                    <span className="min-w-0 flex-1 truncate font-medium">{t.title}</span>
                    <ProgressLine value={t.progress} className="w-44" />
                    <StatusBadge status={t.status} />
                  </Link>
                ))}</div>
              )}
            </CardBody>
          </Card>
        </TabsContent>
        <TabsContent value="activity">
          <Card>
            {!activity.data?.items.length ? <EmptyState title="No activity yet" /> : (
              <ul className="divide-y">{activity.data.items.map((e) => (
                <li key={e.id}><Link to={`/tasks/${e.task_id}`} className="flex items-center gap-3 px-4 py-3 text-sm hover:bg-muted/40">
                  <span className={cn("size-2 shrink-0 rounded-full", e.level === "error" ? "bg-danger" : e.level === "warning" ? "bg-warning" : "bg-primary")} />
                  <span className="min-w-0 flex-1"><span className="block truncate font-medium">{e.message}</span><span className="block truncate text-xs text-muted-foreground">{e.task_title}{e.agent ? ` · ${e.agent.replace(/_/g, " ")}` : ""}</span></span>
                  <span className="shrink-0 text-xs text-muted-foreground">{timeAgo(e.timestamp)}</span>
                </Link></li>
              ))}</ul>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="repository"><RepositoryBrowser project={project} /></TabsContent>
        <TabsContent value="intelligence"><CodeIntelligenceTab project={project} /></TabsContent>
        <TabsContent value="issues"><IssuesTab project={project} /></TabsContent>
        <TabsContent value="branches">
          <Card>
            {branches.isLoading ? <Skeleton className="m-4 h-40" /> : (
              <ul className="divide-y">{branches.data?.items.map((b) => (
                <li key={b.name} className="flex items-center gap-3 px-4 py-3 text-sm">
                  <GitBranch className="size-4 text-muted-foreground" />
                  <span className="font-mono">{b.name}</span>
                  {b.default && <Badge tone="primary">default</Badge>}
                  {b.protected && <Badge tone="warning"><Lock /> protected</Badge>}
                  <span className="ml-auto truncate text-xs text-muted-foreground">{b.commit.short_id} · {b.commit.title} · {timeAgo(b.commit.committed_date)}</span>
                </li>
              ))}</ul>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="tasks">
          <Card>
            {!tasks.data?.items.length ? <EmptyState title="No tasks" /> : (
              <ul className="divide-y">{tasks.data.items.map((t) => (
                <li key={t.id}><Link to={`/tasks/${t.id}`} className="flex items-center gap-3 px-4 py-3 text-sm hover:bg-muted/40">
                  <span className="min-w-0 flex-1 truncate font-medium">{t.title}</span>
                  <span className="text-xs text-muted-foreground">{timeAgo(t.updated_at)}</span>
                  <StatusBadge status={t.status} />
                </Link></li>
              ))}</ul>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="mrs">
          <Card>
            {mrs.isLoading ? <Skeleton className="m-4 h-40" /> : mrs.error ? <div className="p-4"><ErrorState error={mrs.error} /></div> : !mrs.data?.items.length ? <EmptyState icon={<GitMerge />} title="No merge requests" /> : (
              <ul className="divide-y">{mrs.data.items.map((m) => (
                <li key={m.iid} className="flex items-center gap-3 px-4 py-3 text-sm">
                  <GitMerge className="size-4 text-muted-foreground" />
                  <a href={m.web_url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate font-medium hover:text-primary">!{m.iid} {m.title}</a>
                  {m.labels.includes("ai-generated") && <Badge tone="primary">AI-generated</Badge>}
                  <code className="text-xs text-muted-foreground">{m.source_branch} → {m.target_branch}</code>
                  <Badge tone={m.state === "merged" ? "success" : m.state === "opened" ? "info" : "neutral"}>{m.state}</Badge>
                </li>
              ))}</ul>
            )}
          </Card>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
