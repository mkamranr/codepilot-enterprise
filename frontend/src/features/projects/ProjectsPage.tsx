import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FolderGit2, MoreHorizontal, Pin, PinOff, Plus, Rocket, Search, Star } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input } from "@/components/ui/form";
import { PROJECT_STATUS, Pill, ProgressLine, ProjectIcon } from "@/components/ui/visuals";
import { usePermissions } from "@/hooks/useAuth";
import { get, post } from "@/lib/api";
import type { Page as PageT, Project, ProjectStatus, ProjectTaskStats, WorkspaceProjects } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";
import { AddProjectDialog } from "./AddProjectDialog";

type Tab = "all" | ProjectStatus | "gitlab";
const TABS: { key: Exclude<Tab, "gitlab">; label: string }[] = [
  { key: "all", label: "All" }, { key: "active", label: "Active" }, { key: "needs_approval", label: "Needs approval" },
  { key: "idle", label: "Idle" }, { key: "not_started", label: "No tasks yet" },
];

const completion = (t?: ProjectTaskStats | null) => (t && t.total ? Math.round((t.completed / t.total) * 100) : 0);

function RowActions({ gitlabId, webUrl, pinned }: { gitlabId: number; webUrl: string | null; pinned: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const pin = useMutation({
    mutationFn: () => post(`/gitlab/projects/${gitlabId}/preferences`, { pinned: !pinned }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["projects"] }),
  });
  const item = "flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted [&_svg]:size-4";
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Project actions"><MoreHorizontal className="size-4" /></DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="end" sideOffset={4} className="z-50 min-w-48 rounded-lg border bg-card p-1 shadow-lg">
          <DropdownMenu.Item className={item} onSelect={() => navigate(`/projects/${gitlabId}`)}><FolderGit2 /> Open workspace</DropdownMenu.Item>
          <DropdownMenu.Item className={item} onSelect={() => navigate(`/projects/${gitlabId}?tab=issues`)}><Rocket /> Start a task</DropdownMenu.Item>
          {webUrl && <DropdownMenu.Item className={item} onSelect={() => window.open(webUrl, "_blank", "noopener")}><ExternalLink /> View in GitLab</DropdownMenu.Item>}
          <DropdownMenu.Item className={item} onSelect={() => pin.mutate()}>{pinned ? <><PinOff /> Remove from workspace</> : <><Pin /> Add to workspace</>}</DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

const th = "px-4 py-3 text-xs font-medium text-muted-foreground";

function WorkspaceTable({ tab }: { tab: Exclude<Tab, "gitlab"> }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["projects", "workspace"], queryFn: () => get<WorkspaceProjects>("/gitlab/projects/workspace"), refetchInterval: 20_000 });
  if (error) return <div className="p-4"><ErrorState error={error} retry={refetch} /></div>;
  if (isLoading || !data) return <div className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12" />)}</div>;
  const rows = data.items.filter((p) => tab === "all" || p.status === tab);
  if (!rows.length) {
    return <EmptyState icon={<FolderGit2 />} title={tab === "all" ? "Your workspace is empty" : "No projects in this state"}
      description={tab === "all" ? "Add a GitLab repository with “New Project”, or browse all GitLab projects you can access." : undefined} />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="border-b text-left"><tr>
          <th className={th}>Project</th><th className={th}>Repository</th><th className={th}>Status</th>
          <th className={cn(th, "w-56")}>Progress</th><th className={th}>Tasks</th><th className={th}>Last Activity</th><th className={cn(th, "text-right")}>Actions</th>
        </tr></thead>
        <tbody className="divide-y">
          {rows.map((p) => (
            <tr key={p.id} className="hover:bg-muted/40">
              <td className="px-4 py-3.5">
                <Link to={`/projects/${p.gitlab_project_id}`} className="flex items-center gap-3 font-semibold hover:text-primary">
                  <ProjectIcon name={p.name} size="sm" />{p.name}{p.favorite && <Star className="size-3.5 fill-warning text-warning" />}
                </Link>
              </td>
              <td className="px-4 py-3.5 text-muted-foreground">{p.path_with_namespace}</td>
              <td className="px-4 py-3.5"><Pill className={PROJECT_STATUS[p.status].className}>{PROJECT_STATUS[p.status].label}</Pill></td>
              <td className="px-4 py-3.5"><ProgressLine value={completion(p.tasks)} /></td>
              <td className="px-4 py-3.5 text-xs text-muted-foreground">{p.tasks ? `${p.tasks.completed}/${p.tasks.total} done${p.tasks.active ? ` · ${p.tasks.active} running` : ""}` : "—"}</td>
              <td className="px-4 py-3.5 text-muted-foreground">{timeAgo(p.last_activity_at)}</td>
              <td className="px-4 py-3.5 text-right"><RowActions gitlabId={p.gitlab_project_id} webUrl={p.web_url} pinned={p.pinned} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function GitLabBrowser() {
  const [params, setParams] = useSearchParams();
  const search = params.get("search") ?? "";
  const [page, setPage] = useState(1);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["projects", "gitlab", search, page],
    queryFn: () => get<PageT<Project>>("/gitlab/projects", { search, page, per_page: 20, order_by: "last_activity_at", sort: "desc" }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <div className="flex items-center gap-3 border-b px-4 py-3">
        <div className="relative w-80">
          <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input placeholder="Search GitLab projects…" className="pl-8" defaultValue={search} aria-label="Search projects"
            onChange={(e) => { setParams({ tab: "gitlab", ...(e.target.value ? { search: e.target.value } : {}) }, { replace: true }); setPage(1); }} />
        </div>
        <span className="ml-auto text-xs text-muted-foreground">{data?.total ?? "—"} projects · listed with your own GitLab permissions</span>
      </div>
      {error && <div className="p-4"><ErrorState error={error} retry={refetch} /></div>}
      {isLoading ? <div className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        : !data?.items.length ? <EmptyState icon={<FolderGit2 />} title="No projects found" /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b text-left"><tr>
                <th className={th}>Project</th><th className={th}>Repository</th><th className={th}>Status</th><th className={th}>Your access</th>
                <th className={th}>Default branch</th><th className={th}>Last Activity</th><th className={cn(th, "text-right")}>Actions</th>
              </tr></thead>
              <tbody className="divide-y">
                {data.items.map((p) => (
                  <tr key={p.gitlab_project_id} className="hover:bg-muted/40">
                    <td className="px-4 py-3.5"><Link to={`/projects/${p.gitlab_project_id}`} className="flex items-center gap-3 font-semibold hover:text-primary"><ProjectIcon name={p.name} size="sm" />{p.name}</Link></td>
                    <td className="px-4 py-3.5 text-muted-foreground">{p.path_with_namespace}</td>
                    <td className="px-4 py-3.5">{p.status && <Pill className={PROJECT_STATUS[p.status].className}>{PROJECT_STATUS[p.status].label}</Pill>}</td>
                    <td className="px-4 py-3.5"><Badge tone={p.access_level >= 30 ? "success" : "neutral"}>{p.access_level_name}</Badge></td>
                    <td className="px-4 py-3.5"><code className="rounded bg-muted px-1.5 py-0.5 text-xs">{p.default_branch ?? "—"}</code></td>
                    <td className="px-4 py-3.5 text-muted-foreground">{timeAgo(p.last_activity_at)}</td>
                    <td className="px-4 py-3.5 text-right"><RowActions gitlabId={p.gitlab_project_id} webUrl={p.web_url} pinned={p.pinned} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {data && (data.next_page || page > 1) && (
        <div className="flex justify-end gap-2 border-t px-4 py-3">
          <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" disabled={!data.next_page} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
    </>
  );
}

export function ProjectsPage() {
  const [params, setParams] = useSearchParams();
  const { has } = usePermissions();
  const tab = ((params.get("tab") as Tab | null) ?? (params.get("search") ? "gitlab" : "all"));
  const { data } = useQuery({ queryKey: ["projects", "workspace"], queryFn: () => get<WorkspaceProjects>("/gitlab/projects/workspace") });
  const tabBtn = (key: Tab, label: string, count?: number) => (
    <button key={key} role="tab" aria-selected={tab === key} onClick={() => setParams(key === "all" ? {} : { tab: key }, { replace: true })}
      className={cn("-mb-px whitespace-nowrap border-b-2 px-1 pb-3 pt-1 text-sm font-medium transition-colors",
        tab === key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}>
      {label}{count != null && ` (${count})`}
    </button>
  );
  return (
    <Page>
      <PageHeader title="Projects" description="Manage and monitor your projects"
        actions={has("projects.view") ? <AddProjectDialog trigger={<Button variant="primary" size="lg"><Plus /> New Project</Button>} /> : null} />
      <div role="tablist" className="mb-5 flex gap-7 overflow-x-auto border-b">
        {TABS.map((t) => tabBtn(t.key, t.label, data?.counts[t.key]))}
        <span className="flex-1" />
        {tabBtn("gitlab", "Browse GitLab")}
      </div>
      <Card>{tab === "gitlab" ? <GitLabBrowser /> : <WorkspaceTable tab={tab} />}</Card>
    </Page>
  );
}
