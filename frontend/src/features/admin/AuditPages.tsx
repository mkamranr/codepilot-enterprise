// Audit log viewer (filters, export) and security monitoring (failed sign-ins, denials, lockouts, sessions, keys).
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Ban, ChevronDown, ChevronRight, Download, FileKey2, Gauge, KeyRound, Lock, MonitorSmartphone, ScrollText, Search, ShieldAlert, ShieldX, Unlock, X } from "lucide-react";
import { Fragment, useState } from "react";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { StatTile } from "@/components/ui/visuals";
import { usePermissions } from "@/hooks/useAuth";
import { get, post } from "@/lib/api";
import type { Page as PageT } from "@/lib/types";
import { formatDateTime, timeAgo } from "@/lib/utils";
import type { AuditRow, SecurityOverview } from "./securityTypes";
import { useSave } from "./shared";

const PER_PAGE = 50;
const ACTION_GROUPS: [string, string][] = [
  ["auth.", "Sign-in & sessions"], ["security.", "Security events"], ["user.", "Users"], ["config.", "Configuration"],
  ["approval.", "Approvals"], ["task.", "Tasks"], ["gitlab.", "GitLab writes"], ["repository.", "Repository indexing"], ["audit.", "Audit exports"],
];

export const OUTCOME_TONE: Record<string, BadgeTone> = { success: "success", failure: "warning", denied: "danger" };

interface Filters { q: string; action: string; outcome: string; user: string; date_from: string; date_to: string }
const EMPTY: Filters = { q: "", action: "", outcome: "", user: "", date_from: "", date_to: "" };

function toQuery(f: Filters) {
  return {
    q: f.q, action: f.action, outcome: f.outcome, user: f.user,
    date_from: f.date_from ? new Date(`${f.date_from}T00:00:00`).toISOString() : undefined,
    date_to: f.date_to ? new Date(`${f.date_to}T23:59:59`).toISOString() : undefined,
  };
}

export function exportUrl(f: Filters, format: "csv" | "json") {
  const params = new URLSearchParams({ format });
  for (const [k, v] of Object.entries(toQuery(f))) if (v) params.set(k, String(v));
  return `/api/v1/admin/audit-logs/export?${params}`;
}

export function AuditTab() {
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const set = (k: keyof Filters, v: string) => { setFilters({ ...filters, [k]: v }); setPage(1); };
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin", "audit", filters, page],
    queryFn: () => get<PageT<AuditRow>>("/admin/audit-logs", { ...toQuery(filters), page, per_page: PER_PAGE }),
    placeholderData: keepPreviousData,
  });
  const active = Object.values(filters).some(Boolean);
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <div className="relative w-64"><Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" /><Input className="pl-8" aria-label="Search audit log" placeholder="Search action, resource, user…" value={filters.q} onChange={(e) => set("q", e.target.value)} /></div>
        <Select aria-label="Action" className="w-48" value={filters.action} onChange={(e) => set("action", e.target.value)}>
          <option value="">All actions</option>
          {ACTION_GROUPS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
        </Select>
        <Select aria-label="Outcome" className="w-40" value={filters.outcome} onChange={(e) => set("outcome", e.target.value)}>
          <option value="">Any outcome</option><option value="success">Success</option><option value="failure">Failure</option><option value="denied">Denied</option>
        </Select>
        <Input aria-label="User" className="w-36" placeholder="User" value={filters.user} onChange={(e) => set("user", e.target.value)} />
        <Input aria-label="From date" type="date" className="w-40" value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} />
        <Input aria-label="To date" type="date" className="w-40" value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} />
        {active && <Button size="sm" variant="ghost" onClick={() => { setFilters(EMPTY); setPage(1); }}><X />Clear</Button>}
        <div className="ml-auto flex items-center gap-2">
          <span className="text-xs text-muted-foreground">{data?.total ?? 0} entries</span>
          <Button size="sm" asChild><a href={exportUrl(filters, "csv")} download><Download />CSV</a></Button>
          <Button size="sm" asChild><a href={exportUrl(filters, "json")} download><Download />JSON</a></Button>
        </div>
      </div>
      {error && <div className="p-4"><ErrorState error={error} /></div>}
      {isLoading ? <Skeleton className="m-4 h-60" /> : !data?.items.length ? <EmptyState icon={<ScrollText />} title="No audit entries" description={active ? "No entries match these filters." : undefined} /> : (
        <AuditTable rows={data.items} open={open} setOpen={setOpen} />
      )}
      {data && data.total != null && data.total > PER_PAGE && (
        <div className="flex items-center justify-end gap-2 border-t px-4 py-3 text-xs text-muted-foreground">
          Page {page} of {Math.ceil(data.total / PER_PAGE)}
          <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" disabled={!data.next_page} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
      <p className="border-t px-4 py-2.5 text-xs text-muted-foreground">Exports include every entry matching the filters (up to 50,000) and are themselves recorded in the audit log.</p>
    </Card>
  );
}

function AuditTable({ rows, open, setOpen, compact }: { rows: AuditRow[]; open: string | null; setOpen: (id: string | null) => void; compact?: boolean }) {
  return (
    <table className="w-full text-sm">
      <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["", "Time", "Action", "User", "Resource", "Outcome", "IP"].filter((_, i) => !compact || i !== 4).map((h, i) => <th key={i} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
      <tbody className="divide-y">{rows.map((a) => (
        <Fragment key={a.id}>
          <tr className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(open === a.id ? null : a.id)}>
            <td className="w-8 px-4">{open === a.id ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}</td>
            <td className="whitespace-nowrap px-4 py-2 text-xs text-muted-foreground" title={formatDateTime(a.created_at)}>{compact ? timeAgo(a.created_at) : formatDateTime(a.created_at)}</td>
            <td className="px-4 py-2 font-mono text-xs">{a.action}</td>
            <td className="px-4 py-2 text-xs">{a.user ?? (typeof a.metadata?.username === "string" ? <span className="text-muted-foreground">{a.metadata.username as string}?</span> : "system")}</td>
            {!compact && <td className="max-w-[260px] truncate px-4 py-2 text-xs text-muted-foreground" title={a.resource_id ?? ""}>{a.resource_type}{a.resource_id ? ` · ${a.resource_id.length > 36 ? a.resource_id.slice(0, 8) : a.resource_id}` : ""}</td>}
            <td className="px-4 py-2"><Badge tone={OUTCOME_TONE[a.outcome] ?? "neutral"}>{a.outcome}</Badge></td>
            <td className="px-4 py-2 font-mono text-xs text-muted-foreground">{a.ip_address ?? "—"}</td>
          </tr>
          {open === a.id && <tr><td colSpan={7} className="bg-muted/40 px-12 py-3"><pre className="whitespace-pre-wrap font-mono text-xs">{JSON.stringify({ resource: a.resource_id, ...a.metadata }, null, 2)}</pre></td></tr>}
        </Fragment>
      ))}</tbody>
    </table>
  );
}

export function SecurityMonitoringTab() {
  const { has } = usePermissions();
  const [hours, setHours] = useState(24);
  const [open, setOpen] = useState<string | null>(null);
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "security", hours], queryFn: () => get<SecurityOverview>("/admin/security/overview", { hours }), refetchInterval: 30_000 });
  const unlock = useSave((id: string) => post(`/admin/users/${id}/unlock`), [["admin", "security"], ["admin", "users"]]);
  if (isLoading) return <Skeleton className="h-96" />;
  if (error || !data) return <ErrorState error={error} />;
  const c = data.counts;
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">Signals from the audit trail, refreshed every 30 seconds. Also exported to Prometheus as <code className="font-mono text-xs">codepilot_security_events_total</code>.</p>
        <Select aria-label="Time window" className="w-40" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
          <option value={1}>Last hour</option><option value={24}>Last 24 hours</option><option value={168}>Last 7 days</option><option value={720}>Last 30 days</option>
        </Select>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <StatTile icon={<KeyRound />} tint="bg-warning-soft text-warning" value={c.failed_logins} label="Failed sign-ins" />
        <StatTile icon={<Lock />} tint="bg-danger-soft text-danger" value={c.account_lockouts} label="Account lockouts" />
        <StatTile icon={<ShieldX />} tint="bg-danger-soft text-danger" value={c.permission_denied} label="Permission denials" />
        <StatTile icon={<ShieldAlert />} tint="bg-warning-soft text-warning" value={c.csrf_failures} label="CSRF rejections" />
        <StatTile icon={<Gauge />} tint="bg-info-soft text-info" value={c.rate_limited} label="Rate-limited requests" />
        <StatTile icon={<FileKey2 />} tint="bg-primary-soft text-primary" value={c.secrets_blocked} label="Commits blocked by secret scanning" />
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Recent security events" description="Failed sign-ins, denials, lockouts, rate limits and blocked secrets." />
          {data.recent_events.length ? <AuditTable rows={data.recent_events} open={open} setOpen={setOpen} compact /> : <EmptyState icon={<ShieldAlert />} title="No security events in this window" />}
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Locked accounts" />
            {unlock.error && <div className="px-4 pb-2"><ErrorState error={unlock.error} /></div>}
            {data.locked_users.length ? <ul className="divide-y">{data.locked_users.map((u) => (
              <li key={u.id} className="flex items-center gap-2 px-5 py-2.5 text-sm">
                <Lock className="size-4 text-danger" /><span className="flex-1 font-medium">@{u.username}</span>
                <span className="text-xs text-muted-foreground">until {formatDateTime(u.locked_until)}</span>
                {has("users.manage") && <Button size="sm" onClick={() => unlock.mutate(u.id)}><Unlock />Unlock</Button>}
              </li>))}</ul> : <p className="px-5 pb-4 text-sm text-muted-foreground">None.</p>}
          </Card>
          <Card>
            <CardHeader title="Sessions & sources" />
            <div className="space-y-2 px-5 pb-4 text-sm">
              <div className="flex items-center gap-2"><MonitorSmartphone className="size-4 text-muted-foreground" /><span className="flex-1">Active sessions</span><b>{data.active_sessions}</b></div>
              {data.top_source_ips.map((i) => <div key={i.ip_address} className="flex items-center gap-2 text-xs"><Ban className="size-3.5 text-muted-foreground" /><span className="flex-1 font-mono">{i.ip_address}</span><span>{i.events} event{i.events === 1 ? "" : "s"}</span></div>)}
            </div>
          </Card>
          <Card>
            <CardHeader title="Encryption keys" />
            <div className="space-y-1 px-5 pb-4 text-sm">
              <div>Primary key id <code className="font-mono text-xs">{data.encryption.primary_key_id}</code></div>
              {data.encryption.secrets_on_retired_keys > 0
                ? <div className="flex items-start gap-2 text-xs text-warning"><AlertTriangle className="mt-0.5 size-3.5" />{data.encryption.secrets_on_retired_keys} stored secret(s) still use a retired key. Run <code className="font-mono">python -m app.manage rotate-secrets</code>.</div>
                : <div className="text-xs text-success">All stored secrets use the primary key.</div>}
            </div>
          </Card>
        </div>
      </div>
      <Card>
        <CardHeader title="Privileged accounts" description="Active users whose role can manage users or settings. Review regularly." />
        <table className="w-full text-sm">
          <thead className="border-y text-left text-xs text-muted-foreground"><tr>{["User", "Role", "Sign-in", "Last sign-in"].map((h) => <th key={h} className="px-5 py-2 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y">{data.privileged_users.map((u) => (
            <tr key={u.id}><td className="px-5 py-2 font-medium">@{u.username}</td><td className="px-5 py-2"><Badge tone="primary">{u.role}</Badge></td>
              <td className="px-5 py-2 text-xs text-muted-foreground">{u.is_local ? "Local password" : "GitLab"}</td><td className="px-5 py-2 text-xs text-muted-foreground">{timeAgo(u.last_login_at)}</td></tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}
