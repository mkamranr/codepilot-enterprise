import { useQuery } from "@tanstack/react-query";
import { ChevronRight, ExternalLink, File, Folder, GitBranch, GitMerge, Lock, Rocket, Search } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, ProgressBar, Skeleton } from "@/components/ui/feedback";
import { Input } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CreateTaskDialog } from "@/features/tasks/CreateTaskDialog";
import { StatusBadge } from "@/features/tasks/components";
import { usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import type { Issue, Page as PageT, Project, TaskRow } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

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

  if (isLoading) return <Page><Skeleton className="h-40" /></Page>;
  if (error || !project) return <Page><ErrorState error={error ?? new Error("Project not found")} /></Page>;
  const canCreate = has("tasks.create") && project.access_level >= 30;

  return (
    <Page>
      <PageHeader
        breadcrumb={<><Link to="/projects" className="hover:text-foreground">Projects</Link><ChevronRight className="size-3" /><span>{project.name}</span></>}
        title={<span className="flex items-center gap-3"><span className="flex size-10 items-center justify-center rounded-lg bg-primary-soft text-lg text-primary">{project.name[0]?.toUpperCase()}</span>{project.name}</span>}
        description={project.description ?? project.path_with_namespace}
        actions={<>
          <Badge tone={project.access_level >= 30 ? "success" : "neutral"}>{project.access_level_name}</Badge>
          {project.web_url && <Button asChild size="sm"><a href={project.web_url} target="_blank" rel="noreferrer">View in GitLab <ExternalLink /></a></Button>}
          {canCreate && <CreateTaskDialog project={project} trigger={<Button size="sm" variant="primary"><Rocket /> New task</Button>} />}
        </>}
      />
      <Tabs value={tab} onValueChange={(t) => setParams({ tab: t }, { replace: true })}>
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="repository">Repository</TabsTrigger>
          <TabsTrigger value="issues">Issues</TabsTrigger>
          <TabsTrigger value="branches">Branches</TabsTrigger>
          <TabsTrigger value="tasks">Tasks</TabsTrigger>
          <TabsTrigger value="mrs">Merge requests</TabsTrigger>
        </TabsList>
        <TabsContent value="overview">
          <div className="grid gap-5 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader title="Recent AI tasks" action={<button className="text-xs font-medium text-primary" onClick={() => setParams({ tab: "tasks" })}>View all →</button>} />
              <CardBody className="pt-0">
                {!tasks.data?.items.length ? <EmptyState icon={<Rocket />} title="No tasks for this project yet" /> : (
                  <div className="divide-y">{tasks.data.items.slice(0, 6).map((t) => (
                    <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-3 py-2.5 text-sm hover:bg-muted/40">
                      <span className="min-w-0 flex-1 truncate font-medium">{t.title}</span>
                      <span className="w-28"><ProgressBar value={t.progress} /></span>
                      <StatusBadge status={t.status} />
                    </Link>
                  ))}</div>
                )}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Repository" />
              <CardBody className="space-y-3 pt-0 text-sm">
                <div className="flex justify-between"><span className="text-muted-foreground">Default branch</span><code className="rounded bg-muted px-1.5 text-xs">{project.default_branch}</code></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Visibility</span><span className="capitalize">{project.visibility}</span></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Branches</span><span>{branches.data?.total ?? "—"}</span></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Last activity</span><span>{timeAgo(project.last_activity_at)}</span></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Semantic index</span><Badge tone="neutral">Not yet available</Badge></div>
              </CardBody>
            </Card>
          </div>
        </TabsContent>
        <TabsContent value="repository"><RepositoryBrowser project={project} /></TabsContent>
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
