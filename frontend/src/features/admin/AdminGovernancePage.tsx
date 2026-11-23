import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, ScrollText, Search, Users } from "lucide-react";
import { Fragment, useState } from "react";
import { Avatar, Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/hooks/useAuth";
import { get, put } from "@/lib/api";
import type { Page as PageT } from "@/lib/types";
import { formatDateTime, timeAgo } from "@/lib/utils";
import { useSave } from "./shared";

interface UserRow { id: string; username: string; full_name: string | null; email: string | null; avatar_url: string | null; role: string; role_display_name: string; is_active: boolean; last_login_at: string | null }
interface RoleRow { id: string; name: string; display_name: string; permissions: string[]; editable: boolean }
interface AuditRow { id: string; action: string; user: string | null; resource_type: string | null; resource_id: string | null; outcome: string; metadata: Record<string, unknown>; ip_address: string | null; created_at: string }

function UsersTab() {
  const { has, me } = usePermissions();
  const canManage = has("users.manage");
  const [search, setSearch] = useState("");
  const users = useQuery({ queryKey: ["admin", "users", search], queryFn: () => get<PageT<UserRow>>("/admin/users", { search }), placeholderData: keepPreviousData });
  const roles = useQuery({ queryKey: ["admin", "roles"], queryFn: () => get<{ permissions: string[]; roles: RoleRow[] }>("/admin/roles") });
  const update = useSave((v: { id: string; role?: string; is_active?: boolean }) => put(`/admin/users/${v.id}`, { role: v.role, is_active: v.is_active }), [["admin", "users"]]);
  return (
    <div className="space-y-5">
      {update.error && <ErrorState error={update.error} />}
      <Card>
        <div className="border-b px-4 py-3"><div className="relative w-72"><Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" /><Input className="pl-8" placeholder="Search users…" value={search} onChange={(e) => setSearch(e.target.value)} /></div></div>
        {users.isLoading ? <Skeleton className="m-4 h-40" /> : !users.data?.items.length ? <EmptyState icon={<Users />} title="No users" /> : (
          <table className="w-full text-sm">
            <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["User", "Role", "Status", "Last login"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y">{users.data.items.map((u) => (
              <tr key={u.id}>
                <td className="px-4 py-2.5"><div className="flex items-center gap-3"><Avatar name={u.full_name ?? u.username} url={u.avatar_url} /><div><div className="font-medium">{u.full_name ?? u.username}</div><div className="text-xs text-muted-foreground">@{u.username}{u.email ? ` · ${u.email}` : ""}</div></div></div></td>
                <td className="px-4 py-2.5">
                  {canManage && u.id !== me?.id ? (
                    <Select value={u.role} onChange={(e) => update.mutate({ id: u.id, role: e.target.value })} className="h-8 w-40 text-xs">
                      {roles.data?.roles.map((r) => <option key={r.name} value={r.name}>{r.display_name}</option>)}
                    </Select>
                  ) : <Badge tone="primary">{u.role_display_name}</Badge>}
                </td>
                <td className="px-4 py-2.5">
                  {canManage && u.id !== me?.id ? <Button size="sm" variant={u.is_active ? "secondary" : "success"} onClick={() => update.mutate({ id: u.id, is_active: !u.is_active })}>{u.is_active ? "Disable" : "Enable"}</Button>
                    : <Badge tone={u.is_active ? "success" : "neutral"}>{u.is_active ? "Active" : "Disabled"}</Badge>}
                </td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{timeAgo(u.last_login_at)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {roles.data && (
        <Card className="overflow-x-auto">
          <div className="border-b px-4 py-3 text-sm font-semibold">Role permissions</div>
          <table className="w-full text-xs">
            <thead className="border-b text-left text-muted-foreground"><tr><th className="px-4 py-2 font-medium">Permission</th>{roles.data.roles.map((r) => <th key={r.id} className="px-3 py-2 text-center font-medium">{r.display_name}</th>)}</tr></thead>
            <tbody className="divide-y">{roles.data.permissions.map((p) => (
              <tr key={p}><td className="px-4 py-1.5 font-mono">{p}</td>{roles.data.roles.map((r) => <td key={r.id} className="px-3 py-1.5 text-center">{r.permissions.includes(p) ? <span className="text-success">●</span> : <span className="text-slate-300">○</span>}</td>)}</tr>
            ))}</tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

function AuditTab() {
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "audit", action, page], queryFn: () => get<PageT<AuditRow>>("/admin/audit-logs", { action, page, per_page: 50 }), placeholderData: keepPreviousData });
  return (
    <Card>
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <Select value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} className="w-56" aria-label="Action">
          <option value="">All actions</option>
          {["auth.", "task.", "approval.", "gitlab.", "config.", "user."].map((a) => <option key={a} value={a}>{a}*</option>)}
        </Select>
        <span className="ml-auto text-xs text-muted-foreground">{data?.total ?? 0} entries</span>
      </div>
      {error && <div className="p-4"><ErrorState error={error} /></div>}
      {isLoading ? <Skeleton className="m-4 h-60" /> : !data?.items.length ? <EmptyState icon={<ScrollText />} title="No audit entries" /> : (
        <table className="w-full text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["", "Time", "Action", "User", "Resource", "Outcome", "IP"].map((h, i) => <th key={i} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y">{data.items.map((a) => (
            <Fragment key={a.id}>
              <tr className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(open === a.id ? null : a.id)}>
                <td className="w-8 px-4">{open === a.id ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}</td>
                <td className="px-4 py-2 text-xs text-muted-foreground">{formatDateTime(a.created_at)}</td>
                <td className="px-4 py-2 font-mono text-xs">{a.action}</td>
                <td className="px-4 py-2 text-xs">{a.user ?? "system"}</td>
                <td className="px-4 py-2 text-xs text-muted-foreground">{a.resource_type}{a.resource_id ? ` · ${a.resource_id.slice(0, 8)}` : ""}</td>
                <td className="px-4 py-2"><Badge tone={a.outcome === "success" ? "success" : "danger"}>{a.outcome}</Badge></td>
                <td className="px-4 py-2 font-mono text-xs text-muted-foreground">{a.ip_address ?? "—"}</td>
              </tr>
              {open === a.id && <tr><td colSpan={7} className="bg-muted/40 px-12 py-3"><pre className="whitespace-pre-wrap font-mono text-xs">{JSON.stringify(a.metadata, null, 2)}</pre></td></tr>}
            </Fragment>
          ))}</tbody>
        </table>
      )}
      {data && data.total != null && data.total > page * 50 && (
        <div className="flex justify-end gap-2 border-t px-4 py-3">
          <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
    </Card>
  );
}

export default function AdminGovernancePage() {
  const { has } = usePermissions();
  const first = has("users.view") ? "users" : "audit";
  return (
    <Page>
      <PageHeader title="Users & audit" description="Roles control what users may do in CodePilot; GitLab permissions still apply to every repository action." />
      <Tabs defaultValue={first}>
        <TabsList>
          {has("users.view") && <TabsTrigger value="users"><Users />Users & roles</TabsTrigger>}
          {has("audit.view") && <TabsTrigger value="audit"><ScrollText />Audit log</TabsTrigger>}
        </TabsList>
        {has("users.view") && <TabsContent value="users"><UsersTab /></TabsContent>}
        {has("audit.view") && <TabsContent value="audit"><AuditTab /></TabsContent>}
      </Tabs>
    </Page>
  );
}
