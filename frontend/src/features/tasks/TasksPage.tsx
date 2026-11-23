import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ListChecks, Rocket, Search } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, ProgressBar, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import { AGENT_LABEL, TASK_STATUS, TASK_TYPE_LABEL } from "@/lib/status";
import type { Page as PageT, TaskRow } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";
import { CreateTaskDialog } from "./CreateTaskDialog";
import { ModeBadge, StatusBadge } from "./components";

const GROUPS: Record<string, string> = {
  all: "", active: "queued,initializing,analyzing,planning,coding,testing,reviewing,fixing,creating_mr",
  waiting: "awaiting_approval,awaiting_mr_approval", completed: "completed", failed: "failed", cancelled: "cancelled",
};

export function TasksPage() {
  const { has } = usePermissions();
  const [params, setParams] = useSearchParams();
  const group = params.get("status") ?? "all";
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["tasks", group, search, type, page],
    queryFn: () => get<PageT<TaskRow>>("/tasks", { status: GROUPS[group], search, task_type: type, page, per_page: 25 }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });

  return (
    <Page>
      <PageHeader title="Tasks" description="Engineering tasks executed by your AI agents."
        actions={has("tasks.create") ? <CreateTaskDialog trigger={<Button variant="primary"><Rocket /> New task</Button>} /> : null} />
      <div className="mb-4 flex flex-wrap items-center gap-6 border-b">
        {Object.keys(GROUPS).map((g) => (
          <button key={g} onClick={() => { setParams({ status: g }); setPage(1); }}
            className={cn("-mb-px border-b-2 pb-2.5 text-sm font-medium capitalize", group === g ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {g === "waiting" ? "Awaiting approval" : g}
          </button>
        ))}
      </div>
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
          <div className="relative w-72">
            <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
            <Input placeholder="Search tasks…" className="pl-8" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
          </div>
          <Select value={type} onChange={(e) => setType(e.target.value)} className="w-44" aria-label="Task type">
            <option value="">All types</option>
            {Object.entries(TASK_TYPE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </Select>
          <span className="ml-auto text-xs text-muted-foreground">{data?.total ?? 0} tasks</span>
        </div>
        {error && <div className="p-4"><ErrorState error={error} retry={refetch} /></div>}
        {isLoading ? <div className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10" />)}</div>
          : !data?.items.length ? <EmptyState icon={<ListChecks />} title="No tasks found" description="Create a task from a GitLab issue or a description of the change." /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b text-left text-xs text-muted-foreground">
                  <tr>{["Task", "Project", "Status", "Progress", "Agent", "Mode", "Created by", "Updated"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr>
                </thead>
                <tbody className="divide-y">
                  {data.items.map((t) => (
                    <tr key={t.id} className="hover:bg-muted/40">
                      <td className="max-w-sm px-4 py-3">
                        <Link to={`/tasks/${t.id}`} className="block truncate font-medium hover:text-primary">{t.title}</Link>
                        <span className="text-xs text-muted-foreground">{TASK_TYPE_LABEL[t.task_type] ?? t.task_type}{t.issue_iid ? ` · #${t.issue_iid}` : ""}</span>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">{t.project.path_with_namespace}</td>
                      <td className="px-4 py-3"><StatusBadge status={t.status} /></td>
                      <td className="w-36 px-4 py-3"><div className="flex items-center gap-2"><ProgressBar value={t.progress} tone={t.status === "failed" ? "danger" : t.status === "completed" ? "success" : "primary"} /><span className="w-8 font-mono text-xs text-muted-foreground">{t.progress}%</span></div></td>
                      <td className="px-4 py-3 text-xs">{t.current_agent && TASK_STATUS[t.status]?.live ? AGENT_LABEL[t.current_agent] ?? t.current_agent : "—"}</td>
                      <td className="px-4 py-3"><ModeBadge mode={t.execution_mode} /></td>
                      <td className="px-4 py-3 text-xs">{t.created_by ?? "—"}</td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">{timeAgo(t.updated_at)}</td>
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
      </Card>
    </Page>
  );
}
