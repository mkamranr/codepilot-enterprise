import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { get } from "@/lib/api";
import { APPROVAL_LABEL } from "@/lib/status";
import type { Approval } from "@/lib/types";
import { cn, humanize, timeAgo } from "@/lib/utils";
import { ApprovalActions } from "./ApprovalActions";

function PayloadSummary({ a }: { a: Approval }) {
  const p = a.payload as Record<string, unknown>;
  if (a.approval_type === "implementation_plan") return <span>{String(p.summary ?? "")} · {String(p.steps ?? "?")} steps</span>;
  if (a.approval_type === "merge_request") return <span>{(p.files as string[] | undefined)?.length ?? 0} files · tests {String(p.test_status ?? "n/a")} · review {String(p.review_verdict ?? "n/a")}</span>;
  if (a.approval_type === "high_risk_change") return <span>{((p.files as { path: string }[] | undefined) ?? []).map((f) => f.path).join(", ")}</span>;
  if (a.approval_type === "sensitive_command") return <span className="font-mono">{((p.commands as { command: string }[] | undefined) ?? []).map((c) => c.command).join(" · ")}</span>;
  if (a.approval_type === "intervention") return <span>{String(p.reason ?? "")}</span>;
  return null;
}

export function ApprovalCenterPage() {
  const [status, setStatus] = useState("pending");
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["approvals", status],
    queryFn: () => get<Approval[]>("/approvals", { status }),
    refetchInterval: 15_000,
  });
  return (
    <Page>
      <PageHeader title="Approval center" description="Decisions that are holding engineering workflows. Each one is checked against your role and your GitLab access." />
      <div className="mb-4 flex gap-6 border-b">
        {["pending", "approved", "rejected", "changes_requested", "expired"].map((s) => (
          <button key={s} onClick={() => setStatus(s)} className={cn("-mb-px border-b-2 pb-2.5 text-sm font-medium", status === s ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}>{humanize(s)}</button>
        ))}
      </div>
      {error && <ErrorState error={error} retry={refetch} />}
      {isLoading ? <Skeleton className="h-40" /> : !data?.length ? <Card><EmptyState icon={<CheckCircle2 />} title={status === "pending" ? "Nothing waiting for you" : "No approvals"} /></Card> : (
        <div className="space-y-3">
          {data.map((a) => (
            <Card key={a.id} className="px-5 py-4">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="warning">{APPROVAL_LABEL[a.approval_type] ?? a.approval_type}</Badge>
                    {a.priority === "high" && <Badge tone="danger">High priority</Badge>}
                    <span className="text-xs text-muted-foreground">{timeAgo(a.requested_at)}</span>
                  </div>
                  <div className="mt-2 font-medium">{a.title}</div>
                  <Link to={`/tasks/${a.task_id}`} className="mt-0.5 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-primary">
                    {a.task?.title} · {a.task?.project}{a.task?.issue_iid ? ` #${a.task.issue_iid}` : ""} <ChevronRight className="size-3.5" />
                  </Link>
                  <div className="mt-1.5 line-clamp-2 text-xs text-muted-foreground"><PayloadSummary a={a} /></div>
                  {a.status !== "pending" && a.decision?.comment ? <div className="mt-2 text-xs">“{String(a.decision.comment)}” — {String(a.decision.decided_by ?? "")}</div> : null}
                </div>
                {a.status === "pending" ? (
                  a.approval_type === "implementation_plan"
                    ? <Link to={`/tasks/${a.task_id}?tab=plan`} className="text-sm font-medium text-primary">Review plan →</Link>
                    : <ApprovalActions approval={a} size="sm" compact />
                ) : <Badge tone={a.status === "approved" ? "success" : a.status === "rejected" ? "danger" : "neutral"}>{humanize(a.status)}</Badge>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </Page>
  );
}
