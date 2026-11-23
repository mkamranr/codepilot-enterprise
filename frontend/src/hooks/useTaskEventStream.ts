import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { TaskEvent } from "@/lib/types";

export type StreamState = "connecting" | "live" | "reconnecting" | "closed";

export const taskKeys = {
  task: (id: string) => ["task", id] as const,
  events: (id: string) => ["task", id, "events"] as const,
  plan: (id: string) => ["task", id, "plan"] as const,
  artifacts: (id: string) => ["task", id, "artifacts"] as const,
  changes: (id: string) => ["task", id, "changes"] as const,
  tests: (id: string) => ["task", id, "tests"] as const,
  review: (id: string) => ["task", id, "review"] as const,
  agents: (id: string) => ["task", id, "agents"] as const,
};

/** Which cached resources an event makes stale. */
export function keysForEvent(taskId: string, type: string): (readonly unknown[])[] {
  const k = taskKeys;
  const keys: (readonly unknown[])[] = [];
  if (type.startsWith("task.") || type.startsWith("approval.") || type === "branch.created" || type === "branch.reused"
      || type === "merge_request.created" || type === "repository.synchronized") keys.push(k.task(taskId));
  if (type === "plan.generated" || type.startsWith("approval.")) keys.push(k.plan(taskId), k.artifacts(taskId));
  if (type === "agent.completed") keys.push(k.artifacts(taskId));
  if (type.startsWith("agent.")) keys.push(k.agents(taskId), k.task(taskId));
  if (type.startsWith("code.")) keys.push(k.changes(taskId));
  if (type.startsWith("test.")) keys.push(k.tests(taskId));
  if (type.startsWith("review.")) keys.push(k.review(taskId));
  if (type.startsWith("approval.")) keys.push(["approvals"], ["dashboard"]);
  return keys;
}

/** Merge new events into the cached, sequence-ordered log (idempotent on replays). */
export function mergeEvents(existing: TaskEvent[] | undefined, incoming: TaskEvent[]): TaskEvent[] {
  const bySeq = new Map<number, TaskEvent>();
  for (const e of existing ?? []) bySeq.set(e.sequence, e);
  for (const e of incoming) bySeq.set(e.sequence, e);
  return [...bySeq.values()].sort((a, b) => a.sequence - b.sequence);
}

function applyEvent(qc: QueryClient, taskId: string, ev: TaskEvent, pending: Set<string>) {
  qc.setQueryData<TaskEvent[]>(taskKeys.events(taskId), (old) => mergeEvents(old, [ev]));
  for (const key of keysForEvent(taskId, ev.event)) pending.add(JSON.stringify(key));
}

/**
 * Subscribes to the task's SSE stream. Postgres is the source of truth: the stream replays every event after the
 * last sequence we have (browser EventSource re-sends Last-Event-ID automatically on reconnect).
 */
export function useTaskEventStream(taskId: string | undefined, enabled: boolean) {
  const qc = useQueryClient();
  const [state, setState] = useState<StreamState>("connecting");
  const pending = useRef(new Set<string>());

  useEffect(() => {
    if (!taskId || !enabled || typeof EventSource === "undefined") {
      setState("closed");
      return;
    }
    const cached = qc.getQueryData<TaskEvent[]>(taskKeys.events(taskId));
    const after = cached?.length ? cached[cached.length - 1]!.sequence : 0;
    const source = new EventSource(`/api/v1/tasks/${taskId}/events/stream?after=${after}`, { withCredentials: true });
    setState("connecting");
    source.onopen = () => setState("live");
    source.onerror = () => setState(source.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
    source.onmessage = (msg) => {
      try {
        applyEvent(qc, taskId, JSON.parse(msg.data) as TaskEvent, pending.current);
      } catch {
        /* ignore malformed frames */
      }
    };
    // Batch cache invalidations so a burst of events causes one refetch per resource.
    const flush = window.setInterval(() => {
      if (!pending.current.size) return;
      const keys = [...pending.current];
      pending.current.clear();
      for (const k of keys) {
        const queryKey = JSON.parse(k) as unknown[];
        // task-scoped keys are exact (don't refetch the event log); global lists match all their variants
        void qc.invalidateQueries({ queryKey, exact: queryKey.length > 1 });
      }
    }, 400);
    return () => {
      source.close();
      window.clearInterval(flush);
      setState("closed");
    };
  }, [taskId, enabled, qc]);

  return state;
}
