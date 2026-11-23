import { Badge } from "@/components/ui/badge";
import { TASK_STATUS } from "@/lib/status";
import type { TaskStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export function StatusBadge({ status, className }: { status: TaskStatus; className?: string }) {
  const meta = TASK_STATUS[status] ?? { label: status, tone: "neutral" as const };
  return (
    <Badge tone={meta.tone} className={className}>
      {meta.live ? <span className="size-1.5 animate-pulse-dot rounded-full bg-current" /> : <span className="size-1.5 rounded-full bg-current opacity-70" />}
      {meta.label}
    </Badge>
  );
}

export function ModeBadge({ mode }: { mode: string }) {
  const tone = mode === "autonomous" ? "danger" : mode === "assisted" ? "info" : "primary";
  return <Badge tone={tone} className="capitalize">{mode}</Badge>;
}

export function LiveDot({ className }: { className?: string }) {
  return (
    <span className={cn("relative flex size-2", className)}>
      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary opacity-60" />
      <span className="relative inline-flex size-2 rounded-full bg-primary" />
    </span>
  );
}
