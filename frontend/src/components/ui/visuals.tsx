// Visual building blocks from the design reference (frontend/design.png): ring charts, sparklines, stat tiles,
// status pills and project icons. Pure SVG/CSS — no runtime assets, so they work air-gapped.
import { ArrowDown, ArrowUp } from "lucide-react";
import type { ReactNode } from "react";
import { Card } from "@/components/ui/card";
import type { AgentStatus, ProjectStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export function Ring({ value, size = 120, stroke = 12, children, segments, className }: {
  value?: number; size?: number; stroke?: number; children?: ReactNode; className?: string;
  /** Multi-segment ring; values are relative weights. Overrides `value`. */
  segments?: { value: number; color: string }[];
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const parts = segments ?? [{ value: Math.max(0, Math.min(100, value ?? 0)), color: "hsl(var(--success))" }, { value: 100 - Math.max(0, Math.min(100, value ?? 0)), color: "transparent" }];
  const total = parts.reduce((s, p) => s + p.value, 0) || 1;
  let offset = 0;
  return (
    <div className={cn("relative shrink-0", className)} style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="hsl(var(--muted))" strokeWidth={stroke} />
        {parts.map((p, i) => {
          const len = (p.value / total) * c;
          const el = p.value > 0 && p.color !== "transparent" ? (
            <circle key={i} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={p.color} strokeWidth={stroke}
              strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-offset} strokeLinecap={segments ? "butt" : "round"} />
          ) : null;
          offset += len;
          return el;
        })}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">{children}</div>
    </div>
  );
}

export function Sparkline({ values, width = 200, height = 48, className }: { values: number[]; width?: number; height?: number; className?: string }) {
  if (values.length < 2) return null;
  const max = Math.max(...values, 1);
  const pad = 5; // keep end/peak markers inside the viewBox
  const step = (width - pad * 2) / (values.length - 1);
  const pts = values.map((v, i) => [pad + i * step, height - pad - (v / max) * (height - pad * 2)] as const);
  const path = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1]!;
  const peak = pts.reduce((a, b) => (b[1] < a[1] ? b : a));
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className={cn("w-full", className)} preserveAspectRatio="none" aria-hidden>
      <path d={path} fill="none" stroke="hsl(var(--primary))" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
      {[peak, last].map(([x, y], i) => <circle key={i} cx={x} cy={y} r="3.5" fill="hsl(var(--primary))" stroke="white" strokeWidth="1.5" />)}
    </svg>
  );
}

export function Trend({ value, inverse = false, suffix = "" }: { value: number | null | undefined; inverse?: boolean; suffix?: string }) {
  if (value == null) return <span className="text-xs text-muted-foreground">—</span>;
  const good = inverse ? value <= 0 : value >= 0;
  const Icon = value >= 0 ? ArrowUp : ArrowDown;
  return (
    <span className={cn("inline-flex items-center gap-0.5 text-xs font-medium", good ? "text-success" : "text-danger")}>
      <Icon className="size-3" />{Math.abs(value)}%{suffix}
    </span>
  );
}

export function StatTile({ icon, tint, value, label, trend, trendInverse, hint }: {
  icon: ReactNode; tint: string; value: ReactNode; label: string; trend?: number | null; trendInverse?: boolean; hint?: ReactNode;
}) {
  return (
    <Card className="flex items-start gap-4 p-5">
      <div className={cn("flex size-12 shrink-0 items-center justify-center rounded-full [&_svg]:size-[22px]", tint)}>{icon}</div>
      <div className="min-w-0">
        <div className="text-[26px] font-bold leading-8 tracking-tight">{value}</div>
        <div className="text-xs text-muted-foreground">{label}</div>
        {trend !== undefined && <div className="mt-2"><Trend value={trend} inverse={trendInverse} /></div>}
        {hint && <div className="mt-2 text-xs font-medium text-info">{hint}</div>}
      </div>
    </Card>
  );
}

export const PROJECT_STATUS: Record<ProjectStatus, { label: string; className: string }> = {
  active: { label: "Active", className: "bg-success-soft text-success" },
  needs_approval: { label: "Needs approval", className: "bg-warning-soft text-warning" },
  idle: { label: "Idle", className: "bg-primary-soft text-primary" },
  not_started: { label: "No tasks yet", className: "bg-muted text-muted-foreground" },
};

export const AGENT_STATUS: Record<AgentStatus, { label: string; dot: string; className: string; color: string }> = {
  healthy: { label: "Healthy", dot: "bg-success", className: "bg-success-soft text-success", color: "hsl(var(--success))" },
  busy: { label: "Busy", dot: "bg-info", className: "bg-info-soft text-info", color: "hsl(var(--info))" },
  offline: { label: "Offline", dot: "bg-slate-300", className: "bg-muted text-muted-foreground", color: "hsl(220 13% 80%)" },
};

export function Pill({ className, children }: { className?: string; children: ReactNode }) {
  return <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-semibold", className)}>{children}</span>;
}

const PROJECT_TINTS = [
  "bg-primary-soft text-primary", "bg-warning-soft text-warning", "bg-info-soft text-info",
  "bg-success-soft text-success", "bg-danger-soft text-danger",
];

export function ProjectIcon({ name, size = "md" }: { name: string; size?: "sm" | "md" | "lg" }) {
  const hash = [...name].reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) >>> 0, 7);
  const dims = { sm: "size-7 text-xs rounded-md", md: "size-9 text-sm rounded-lg", lg: "size-14 text-xl rounded-xl" }[size];
  return (
    <div className={cn("flex shrink-0 items-center justify-center font-bold", dims, PROJECT_TINTS[hash % PROJECT_TINTS.length])}>
      {name.trim()[0]?.toUpperCase() ?? "?"}
    </div>
  );
}

export function GitLabMark({ className }: { className?: string }) {
  // Simplified GitLab tanuki, used to mark GitLab-sourced repositories.
  return (
    <svg viewBox="0 0 32 32" className={cn("size-5 shrink-0", className)} aria-hidden>
      <path fill="#e24329" d="M16 29.5 21.6 12.3H10.4z" />
      <path fill="#fc6d26" d="M16 29.5 10.4 12.3H2.6z" />
      <path fill="#fca326" d="M2.6 12.3.9 17.4c-.2.5 0 1 .4 1.3L16 29.5z" />
      <path fill="#e24329" d="M2.6 12.3h7.8L7 2c-.2-.5-.9-.5-1.1 0z" />
      <path fill="#fc6d26" d="M16 29.5l5.6-17.2h7.8z" />
      <path fill="#fca326" d="m29.4 12.3 1.7 5.1c.2.5 0 1-.4 1.3L16 29.5z" />
      <path fill="#e24329" d="M29.4 12.3h-7.8L25 2c.2-.5.9-.5 1.1 0z" />
    </svg>
  );
}

export function ProgressLine({ value, className }: { value: number; className?: string }) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full rounded-full bg-success" style={{ width: `${v}%` }} />
      </div>
      <span className="w-9 text-right text-xs tabular-nums text-muted-foreground">{v}%</span>
    </div>
  );
}
