import { useQuery } from "@tanstack/react-query";
import {
  Activity, BarChart3, Bell, Bot, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, FolderGit2, LayoutDashboard,
  ListChecks, LogOut, Search, Settings, ShieldCheck,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useLogout, usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import type { DashboardSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/lib/store";

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden>
        <path d="M7 7l18 18" stroke="#5b4fe9" strokeWidth="5" strokeLinecap="round" />
        <path d="M25 7L7 25" stroke="#e5484d" strokeWidth="5" strokeLinecap="round" />
      </svg>
      {!compact && (
        <div className="leading-tight">
          <div className="text-[15px] font-bold tracking-tight">CodePilot</div>
          <div className="text-xs font-medium text-muted-foreground">Enterprise</div>
        </div>
      )}
    </div>
  );
}

function NavItem({ to, icon, label, collapsed, badge }: { to: string; icon: ReactNode; label: string; collapsed: boolean; badge?: number }) {
  return (
    <NavLink
      to={to}
      title={collapsed ? label : undefined}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors [&_svg]:size-[18px]",
          isActive ? "bg-primary-soft text-primary" : "text-slate-600 hover:bg-muted hover:text-foreground",
          collapsed && "justify-center px-2",
        )
      }
    >
      {icon}
      {!collapsed && <span className="flex-1">{label}</span>}
      {!collapsed && badge ? <span className="rounded-full bg-warning px-1.5 text-[11px] font-semibold text-white">{badge}</span> : null}
    </NavLink>
  );
}

function Sidebar() {
  const { has, any, me } = usePermissions();
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggle = useUiStore((s) => s.toggleSidebar);
  const logout = useLogout();
  const { data } = useQuery({ queryKey: ["dashboard"], queryFn: () => get<DashboardSummary>("/dashboard/summary"), refetchInterval: 30_000 });
  const pending = data?.metrics.awaiting_approval ?? 0;
  const isAdmin = any("settings.view", "users.view", "audit.view", "system.health_view");
  return (
    <aside className={cn("flex h-full shrink-0 flex-col border-r bg-card transition-[width]", collapsed ? "w-[68px]" : "w-60")}>
      <div className={cn("flex h-16 items-center px-5", collapsed && "justify-center px-0")}>
        <Link to="/dashboard" aria-label="CodePilot Enterprise home"><Logo compact={collapsed} /></Link>
      </div>
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-2" aria-label="Main">
        <NavItem to="/dashboard" icon={<LayoutDashboard />} label="Dashboard" collapsed={collapsed} />
        <NavItem to="/projects" icon={<FolderGit2 />} label="Projects" collapsed={collapsed} />
        <NavItem to="/tasks" icon={<ListChecks />} label="Tasks" collapsed={collapsed} />
        <NavItem to="/approvals" icon={<CheckCircle2 />} label="Approvals" collapsed={collapsed} badge={pending} />
        <NavItem to="/activity" icon={<Activity />} label="Activity" collapsed={collapsed} />
        <NavItem to="/analytics" icon={<BarChart3 />} label="Analytics" collapsed={collapsed} />
        {isAdmin && (
          <>
            <div className={cn("px-3 pb-1 pt-5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground", collapsed && "sr-only")}>Administration</div>
            {has("settings.view") && <NavItem to="/admin/ai" icon={<Bot />} label="AI & Agents" collapsed={collapsed} />}
            {has("settings.view") && <NavItem to="/admin/platform" icon={<Settings />} label="Platform" collapsed={collapsed} />}
            {any("users.view", "audit.view") && <NavItem to="/admin/governance" icon={<ShieldCheck />} label="Users & Audit" collapsed={collapsed} />}
          </>
        )}
      </nav>
      <div className="border-t p-3">
        <DropdownMenu.Root>
          <DropdownMenu.Trigger className={cn("flex w-full items-center gap-3 rounded-md p-2 text-left hover:bg-muted", collapsed && "justify-center")}>
            <Avatar name={me?.full_name ?? me?.username ?? "?"} url={me?.avatar_url} />
            {!collapsed && (
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{me?.full_name ?? me?.username}</div>
                <div className="truncate text-xs text-muted-foreground">{me?.role_display_name}</div>
              </div>
            )}
            {!collapsed && <ChevronRight className="size-4 text-muted-foreground" />}
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content side="right" align="end" sideOffset={8} className="z-50 min-w-48 rounded-md border bg-card p-1 shadow-lg">
              <div className="px-2 py-1.5 text-xs text-muted-foreground">Signed in via GitLab as <b>@{me?.username}</b></div>
              <DropdownMenu.Item onSelect={logout} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted">
                <LogOut className="size-4" /> Sign out
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
        <button onClick={toggle} className="mt-1 flex w-full items-center justify-center rounded-md p-1.5 text-muted-foreground hover:bg-muted" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          {collapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
        </button>
      </div>
    </aside>
  );
}

export function Avatar({ name, url, size = 32 }: { name: string; url?: string | null; size?: number }) {
  const initials = name.split(/[\s._-]+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase();
  const [broken, setBroken] = useState(false);
  if (url && !broken) {
    return <img src={url} alt="" onError={() => setBroken(true)} className="shrink-0 rounded-full object-cover" style={{ width: size, height: size }} />;
  }
  return (
    <div className="flex shrink-0 items-center justify-center rounded-full bg-primary-soft text-xs font-semibold text-primary" style={{ width: size, height: size }}>
      {initials}
    </div>
  );
}

function Topbar() {
  const { me } = usePermissions();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const { data: notes } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => get<{ unread: number; items: { id: string; title: string; body: string | null; link: string | null; read: boolean; created_at: string }[] }>("/notifications"),
    refetchInterval: 30_000,
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <header className="flex h-16 shrink-0 items-center gap-4 border-b bg-card px-6">
      <div className="flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium">
        {me?.gitlab_accounts[0]?.instance_name ?? "GitLab"} <ChevronDown className="size-3.5 text-muted-foreground" />
      </div>
      <form
        className="mx-auto flex w-full max-w-md items-center gap-2 rounded-md border bg-background px-3 py-1.5"
        onSubmit={(e) => { e.preventDefault(); navigate(`/projects?search=${encodeURIComponent(q)}`); }}
        role="search"
      >
        <Search className="size-4 text-muted-foreground" />
        <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search projects…" className="w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground" aria-label="Search projects" />
        <kbd className="rounded border bg-card px-1.5 text-[10px] text-muted-foreground">Ctrl K</kbd>
      </form>
      <DropdownMenu.Root>
        <DropdownMenu.Trigger className="relative rounded-md p-2 text-muted-foreground hover:bg-muted" aria-label="Notifications">
          <Bell className="size-5" />
          {notes?.unread ? <span className="absolute right-1.5 top-1.5 size-2 rounded-full bg-danger" /> : null}
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align="end" sideOffset={8} className="z-50 w-80 rounded-md border bg-card p-1 shadow-lg">
            <div className="px-3 py-2 text-xs font-semibold">Notifications</div>
            {(notes?.items ?? []).slice(0, 8).map((n) => (
              <DropdownMenu.Item key={n.id} onSelect={() => n.link && navigate(n.link)} className={cn("cursor-pointer rounded px-3 py-2 text-sm outline-none hover:bg-muted", !n.read && "bg-primary-soft/50")}>
                <div className="font-medium">{n.title}</div>
                {n.body && <div className="line-clamp-2 text-xs text-muted-foreground">{n.body}</div>}
              </DropdownMenu.Item>
            ))}
            {!notes?.items.length && <div className="px-3 py-6 text-center text-xs text-muted-foreground">You're all caught up.</div>}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <Avatar name={me?.full_name ?? me?.username ?? "?"} url={me?.avatar_url} />
    </header>
  );
}

export function AppShell() {
  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export function PageHeader({ title, description, actions, breadcrumb }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; breadcrumb?: ReactNode }) {
  return (
    <div className="mb-6">
      {breadcrumb && <div className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground">{breadcrumb}</div>}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
          {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Page({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto max-w-[1440px] px-6 py-6 lg:px-8", className)}>{children}</div>;
}
