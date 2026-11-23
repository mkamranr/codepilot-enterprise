import { AlertCircle, AlertTriangle, ArrowDownToLine, Info, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/form";
import { AGENT_LABEL } from "@/lib/status";
import type { TaskEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

const LEVEL_ICON = {
  debug: <Info className="size-3.5 text-muted-foreground" />,
  info: <Info className="size-3.5 text-info" />,
  warning: <AlertTriangle className="size-3.5 text-warning" />,
  error: <AlertCircle className="size-3.5 text-danger" />,
};

export function EventLine({ event, compact }: { event: TaskEvent; compact?: boolean }) {
  const t = new Date(event.timestamp);
  return (
    <div className={cn("flex items-start gap-2.5 rounded px-2 py-1 text-sm", event.level === "error" && "bg-danger-soft/50", event.level === "warning" && "bg-warning-soft/40")}>
      <span className="mt-0.5 shrink-0">{LEVEL_ICON[event.level] ?? LEVEL_ICON.info}</span>
      {!compact && <span className="shrink-0 font-mono text-xs leading-5 text-muted-foreground">{t.toLocaleTimeString(undefined, { hour12: false })}</span>}
      <span className="min-w-0 flex-1 leading-5">
        {event.agent && <span className="mr-1.5 text-xs font-semibold text-primary">{AGENT_LABEL[event.agent] ?? event.agent}</span>}
        <span className={compact ? "line-clamp-2" : "break-words"}>{event.message}</span>
      </span>
      {!compact && <span className="shrink-0 font-mono text-[11px] leading-5 text-muted-foreground/70">{event.event}</span>}
    </div>
  );
}

const ROW_HEIGHT = 30;
const OVERSCAN = 20;

/** Virtualized chronological log with live tail (events arrive via the SSE stream). */
export function LogsTab({ events, live }: { events: TaskEvent[]; live: boolean }) {
  const [level, setLevel] = useState("all");
  const [agent, setAgent] = useState("all");
  const [query, setQuery] = useState("");
  const [follow, setFollow] = useState(true);
  const [showProgress, setShowProgress] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(560);

  const filtered = useMemo(() => {
    const q = query.toLowerCase();
    return events.filter((e) =>
      (showProgress || e.event !== "task.progress_updated")
      && (level === "all" || (level === "warning" ? e.level === "warning" || e.level === "error" : e.level === level))
      && (agent === "all" || e.agent === agent)
      && (!q || e.message.toLowerCase().includes(q) || e.event.includes(q)));
  }, [events, level, agent, query, showProgress]);
  const agents = useMemo(() => [...new Set(events.map((e) => e.agent).filter(Boolean))] as string[], [events]);

  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => setHeight(el.clientHeight)) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);
  useEffect(() => {
    if (follow && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [filtered.length, follow]);

  const start = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
  const end = Math.min(filtered.length, Math.ceil((scrollTop + height) / ROW_HEIGHT) + OVERSCAN);

  return (
    <Card className="flex flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <div className="relative w-64">
          <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search logs…" className="pl-8" aria-label="Search logs" />
        </div>
        <Select value={level} onChange={(e) => setLevel(e.target.value)} className="w-36" aria-label="Level">
          <option value="all">All levels</option><option value="info">Info</option><option value="warning">Warnings & errors</option><option value="error">Errors</option>
        </Select>
        <Select value={agent} onChange={(e) => setAgent(e.target.value)} className="w-48" aria-label="Agent">
          <option value="all">All agents</option>
          {agents.map((a) => <option key={a} value={a}>{AGENT_LABEL[a] ?? a}</option>)}
        </Select>
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground"><input type="checkbox" checked={showProgress} onChange={(e) => setShowProgress(e.target.checked)} /> Progress events</label>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <span>{filtered.length} events</span>
          {live && <span className="inline-flex items-center gap-1.5 text-success"><span className="size-1.5 animate-pulse-dot rounded-full bg-success" />Live</span>}
          <button onClick={() => setFollow((f) => !f)} className={cn("inline-flex items-center gap-1 rounded px-2 py-1", follow ? "bg-primary-soft text-primary" : "hover:bg-muted")} aria-pressed={follow}>
            <ArrowDownToLine className="size-3.5" /> Follow
          </button>
        </div>
      </div>
      <div ref={viewport} className="h-[560px] overflow-y-auto p-2 font-[450]" role="log" aria-live="polite"
        onScroll={(e) => {
          const el = e.currentTarget;
          setScrollTop(el.scrollTop);
          const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
          if (!atBottom && follow) setFollow(false);
        }}>
        {filtered.length === 0 ? <div className="py-16 text-center text-xs text-muted-foreground">No events match.</div> : (
          <div style={{ height: filtered.length * ROW_HEIGHT, position: "relative" }}>
            <div style={{ transform: `translateY(${start * ROW_HEIGHT}px)` }}>
              {filtered.slice(start, end).map((e) => <div key={e.sequence} style={{ minHeight: ROW_HEIGHT }} className="truncate"><EventLine event={e} /></div>)}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
