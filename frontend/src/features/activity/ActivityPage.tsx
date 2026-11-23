import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Select } from "@/components/ui/form";
import { EventLine } from "@/features/tasks/details/LogsTab";
import { get } from "@/lib/api";
import type { Page as PageT, TaskEvent } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const TYPES: Record<string, string> = {
  "": "All events",
  "task.created,task.status_changed,task.completed,task.failed": "Task lifecycle",
  "approval.required,approval.resolved": "Approvals",
  "agent.started,agent.completed,agent.failed": "Agents",
  "branch.created,merge_request.created": "GitLab",
  "test.completed,review.completed": "Tests & reviews",
};

export function ActivityPage() {
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const [params, setParams] = useSearchParams();
  const agent = params.get("agent") ?? "";
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["activity", type, agent, page],
    queryFn: () => get<PageT<TaskEvent>>("/activity", { event_type: type, agent, page, per_page: 50 }),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
  return (
    <Page>
      <PageHeader title="Activity" description="Everything your agents and teammates did across the projects you can access." />
      <Card>
        <div className="flex items-center gap-2 border-b px-4 py-3">
          <Select value={type} onChange={(e) => { setType(e.target.value); setPage(1); }} className="w-56" aria-label="Event type">
            {Object.entries(TYPES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </Select>
          {agent && (
            <button onClick={() => { setParams({}); setPage(1); }} className="inline-flex items-center gap-1.5 rounded-md bg-primary-soft px-2.5 py-1 text-xs font-medium text-primary">
              Agent: {agent.replace(/_/g, " ")} <span aria-hidden>×</span><span className="sr-only">Clear agent filter</span>
            </button>
          )}
          <span className="ml-auto text-xs text-muted-foreground">{data?.total ?? 0} events</span>
        </div>
        {error && <div className="p-4"><ErrorState error={error} retry={refetch} /></div>}
        {isLoading ? <Skeleton className="m-4 h-60" /> : !data?.items.length ? <EmptyState icon={<Activity />} title="No activity" /> : (
          <ul className="divide-y">
            {data.items.map((e) => (
              <li key={e.id} className="flex items-start gap-4 px-4 py-2.5">
                <div className="min-w-0 flex-1">
                  <EventLine event={e} compact />
                  <Link to={`/tasks/${e.task_id}`} className="ml-8 text-xs text-muted-foreground hover:text-primary">{e.task_title} · {e.project}{e.actor ? ` · by ${e.actor}` : ""}</Link>
                </div>
                <span className="shrink-0 text-xs text-muted-foreground">{formatDateTime(e.timestamp)}</span>
              </li>
            ))}
          </ul>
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
