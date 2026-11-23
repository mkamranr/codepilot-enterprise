import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, CircleHelp, ExternalLink, Lightbulb } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, Skeleton } from "@/components/ui/feedback";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import type { Artifact, Task, TaskEvent } from "@/lib/types";
import { EventLine } from "./LogsTab";

interface IssueAnalysis {
  problem_statement: string; expected_behavior?: string; actual_behavior?: string; verified_facts?: string[]; assumptions?: string[];
  missing_information?: string[]; root_cause_hypotheses?: { hypothesis: string; confidence: string; evidence?: string[] }[];
  related_files?: string[]; investigation_confidence?: string;
}
interface ArchitectureAnalysis {
  architecture_assessment: string; proposed_solution: string; impacted_modules?: string[]; files_likely_to_change?: string[];
  risks?: string[]; security_implications?: string[]; database_migrations?: { required: boolean; description: string };
}
interface RepositoryAnalysis { project_type?: string; languages?: string[]; frameworks?: string[]; test_frameworks?: string[]; repository_summary?: string; architecture?: string }

function List({ items, icon, empty }: { items?: string[]; icon: ReactNode; empty: string }) {
  if (!items?.length) return <p className="text-xs text-muted-foreground">{empty}</p>;
  return (
    <ul className="space-y-1.5">
      {items.map((x, i) => (
        <li key={i} className="flex gap-2 text-sm [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0">{icon}<span>{x}</span></li>
      ))}
    </ul>
  );
}

const CONFIDENCE_TONE = { high: "success", medium: "warning", low: "danger" } as const;

export function OverviewTab({ task, events }: { task: Task; events: TaskEvent[] }) {
  const { data: artifacts, isLoading } = useQuery({
    queryKey: taskKeys.artifacts(task.id),
    queryFn: () => get<Record<string, Artifact>>(`/tasks/${task.id}/artifacts`),
  });
  const issue = artifacts?.issue_analysis?.content as IssueAnalysis | undefined;
  const arch = artifacts?.architecture_analysis?.content as ArchitectureAnalysis | undefined;
  const repo = artifacts?.repository_analysis?.content as RepositoryAnalysis | undefined;
  const warnings = events.filter((e) => e.level === "warning" || e.level === "error").slice(-6).reverse();
  const recent = events.filter((e) => e.event !== "task.progress_updated").slice(-8).reverse();

  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_340px]">
      <div className="space-y-5">
        {task.error && (
          <div className="flex gap-3 rounded-lg border border-danger/20 bg-danger-soft px-4 py-3" role="alert">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" />
            <div className="text-sm">
              <div className="font-semibold text-danger">Task failed{task.error.stage ? ` during ${task.error.stage.replace(/_/g, " ")}` : ""}</div>
              <div className="mt-0.5 text-danger/90">{task.error.message}</div>
              <div className="mt-1 font-mono text-xs text-danger/70">{task.error.code}{task.error.retryable ? " · retryable from last checkpoint" : ""}</div>
            </div>
          </div>
        )}

        <Card>
          <CardHeader title="Task" description={task.issue ? `From issue #${task.issue.iid}` : "Manual task"}
            action={task.issue?.web_url ? <a href={task.issue.web_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">View issue <ExternalLink className="size-3" /></a> : null} />
          <CardBody className="space-y-3">
            {task.summary && <p className="text-sm font-medium">{task.summary}</p>}
            {task.description && <p className="whitespace-pre-wrap text-sm text-muted-foreground">{task.description}</p>}
            {task.acceptance_criteria.length > 0 && (
              <div>
                <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Acceptance criteria</div>
                <List items={task.acceptance_criteria} icon={<CheckCircle2 className="text-success" />} empty="" />
              </div>
            )}
          </CardBody>
        </Card>

        {isLoading ? <Skeleton className="h-48" /> : issue ? (
          <Card>
            <CardHeader title="Issue investigation" description="Verified facts are separated from assumptions."
              action={issue.investigation_confidence ? <Badge tone={CONFIDENCE_TONE[issue.investigation_confidence as keyof typeof CONFIDENCE_TONE] ?? "neutral"}>{issue.investigation_confidence} confidence</Badge> : null} />
            <CardBody className="space-y-4">
              <p className="text-sm">{issue.problem_statement}</p>
              {(issue.expected_behavior || issue.actual_behavior) && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="rounded-md bg-success-soft/60 px-3 py-2 text-sm"><div className="text-xs font-semibold text-success">Expected</div>{issue.expected_behavior || "—"}</div>
                  <div className="rounded-md bg-danger-soft/60 px-3 py-2 text-sm"><div className="text-xs font-semibold text-danger">Actual</div>{issue.actual_behavior || "—"}</div>
                </div>
              )}
              <div className="grid gap-5 md:grid-cols-2">
                <div>
                  <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Verified facts</div>
                  <List items={issue.verified_facts} icon={<CheckCircle2 className="text-success" />} empty="No verified facts recorded." />
                </div>
                <div>
                  <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Assumptions</div>
                  <List items={issue.assumptions} icon={<CircleHelp className="text-warning" />} empty="No assumptions." />
                </div>
              </div>
              {issue.root_cause_hypotheses?.length ? (
                <div>
                  <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Root-cause hypotheses</div>
                  <div className="space-y-2">
                    {issue.root_cause_hypotheses.map((h, i) => (
                      <div key={i} className="rounded-md border px-3 py-2">
                        <div className="flex items-start justify-between gap-3 text-sm"><span>{h.hypothesis}</span><Badge tone={CONFIDENCE_TONE[h.confidence as keyof typeof CONFIDENCE_TONE] ?? "neutral"}>{h.confidence}</Badge></div>
                        {h.evidence?.length ? <div className="mt-1 font-mono text-xs text-muted-foreground">{h.evidence.join(" · ")}</div> : null}
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
              {issue.missing_information?.length ? (
                <div className="rounded-md bg-warning-soft px-3 py-2 text-sm">
                  <div className="text-xs font-semibold text-warning">Missing information</div>
                  <ul className="mt-1 list-disc pl-5">{issue.missing_information.map((m, i) => <li key={i}>{m}</li>)}</ul>
                </div>
              ) : null}
            </CardBody>
          </Card>
        ) : null}

        {arch && (
          <Card>
            <CardHeader title="Architecture assessment" />
            <CardBody className="space-y-4 text-sm">
              <p className="text-muted-foreground">{arch.architecture_assessment}</p>
              <div className="flex gap-2 rounded-md bg-primary-soft px-3 py-2"><Lightbulb className="mt-0.5 size-4 shrink-0 text-primary" /><span>{arch.proposed_solution}</span></div>
              {arch.files_likely_to_change?.length ? (
                <div>
                  <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Files likely to change</div>
                  <div className="flex flex-wrap gap-1.5">{arch.files_likely_to_change.map((f) => <code key={f} className="rounded bg-muted px-1.5 py-0.5 text-xs">{f}</code>)}</div>
                </div>
              ) : null}
              {arch.database_migrations?.required && <Badge tone="warning">Database migration required</Badge>}
              {arch.risks?.length ? <List items={arch.risks} icon={<AlertTriangle className="text-warning" />} empty="" /> : null}
            </CardBody>
          </Card>
        )}

        {!isLoading && !issue && !arch && !task.error && (
          <Card><EmptyState title="Analysis in progress" description="Investigation and architecture results appear here as the agents complete them." /></Card>
        )}
      </div>

      <div className="space-y-5">
        {repo && (
          <Card>
            <CardHeader title="Repository" description={repo.project_type} />
            <CardBody className="space-y-2 text-sm">
              {repo.repository_summary && <p className="text-muted-foreground">{repo.repository_summary}</p>}
              <div className="flex flex-wrap gap-1.5">
                {[...(repo.languages ?? []), ...(repo.frameworks ?? []), ...(repo.test_frameworks ?? [])].map((x) => <Badge key={x} tone="outline">{x}</Badge>)}
              </div>
            </CardBody>
          </Card>
        )}
        {warnings.length > 0 && (
          <Card>
            <CardHeader title="Warnings & errors" />
            <CardBody className="space-y-1 pt-0">{warnings.map((e) => <EventLine key={e.sequence} event={e} compact />)}</CardBody>
          </Card>
        )}
        <Card>
          <CardHeader title="Recent activity" />
          <CardBody className="space-y-1 pt-0">
            {recent.length ? recent.map((e) => <EventLine key={e.sequence} event={e} compact />) : <p className="text-xs text-muted-foreground">No activity yet.</p>}
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
