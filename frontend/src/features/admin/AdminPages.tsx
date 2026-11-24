// Administration screens, grouped as in the design reference: Configuration, Integrations, Users & Access, Audit Logs.
import { Activity, Bot, Boxes, Cpu, DatabaseZap, GitBranch, KeySquare, LayoutGrid, ScrollText, Server, Settings, Shield, ShieldCheck, Timer, Users } from "lucide-react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Page } from "@/components/layout/AppShell";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/hooks/useAuth";
import { AgentsTab, ModelsTab, ProvidersTab } from "./AdminAiPage";
import { AccessPolicyCard, RolesTab, UsersTab } from "./AccessPages";
import { AuditTab, SecurityMonitoringTab } from "./AuditPages";
import { GeneralSettingsCard } from "./GeneralSettingsCard";
import { ExecutionTab, GitLabTab, HealthTab, PoliciesTab } from "./AdminPlatformPage";
import { IndexingTab } from "./IndexingTab";

function AdminHeader({ icon, title, description }: { icon: ReactNode; title: string; description: string }) {
  return (
    <div className="mb-6 flex items-center gap-4">
      <div className="flex size-12 items-center justify-center rounded-xl border bg-card text-foreground shadow-card [&_svg]:size-6">{icon}</div>
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>
      </div>
    </div>
  );
}

/** Tabs whose active value is kept in ?tab= so deep links (e.g. from the sidebar) work. */
function UrlTabs({ initial, children }: { initial: string; children: ReactNode }) {
  const [params, setParams] = useSearchParams();
  return (
    <Tabs value={params.get("tab") ?? initial} onValueChange={(tab) => setParams({ tab }, { replace: true })}>
      {children}
    </Tabs>
  );
}

function Footnote() {
  return <p className="mt-8 flex items-center gap-1.5 text-xs text-muted-foreground"><Shield className="size-3.5" />Every configuration change is versioned and written to the audit log.</p>;
}

export function AdminConfigurationPage() {
  const { has } = usePermissions();
  const canManage = has("settings.manage");
  return (
    <Page>
      <AdminHeader icon={<Settings />} title="Admin Configuration" description="Configure your platform settings — changes apply at runtime, without rebuilding or restarting." />
      <UrlTabs initial="general">
        <TabsList>
          <TabsTrigger value="general"><LayoutGrid />General</TabsTrigger>
          <TabsTrigger value="agents"><Bot />Agent Settings</TabsTrigger>
          <TabsTrigger value="gitlab"><GitBranch />GitLab Integration</TabsTrigger>
          <TabsTrigger value="execution"><Boxes />Execution</TabsTrigger>
          <TabsTrigger value="indexing"><DatabaseZap />Repository Indexing</TabsTrigger>
          <TabsTrigger value="security"><ShieldCheck />Security & Policies</TabsTrigger>
        </TabsList>
        <TabsContent value="general" className="space-y-8">
          <GeneralSettingsCard canManage={canManage} />
          <GitLabTab canManage={canManage} compact />
          <HealthTab canManage={canManage} />
        </TabsContent>
        <TabsContent value="agents"><AgentsTab canManage={canManage} /></TabsContent>
        <TabsContent value="gitlab"><GitLabTab canManage={canManage} /></TabsContent>
        <TabsContent value="execution"><ExecutionTab canManage={canManage} /></TabsContent>
        <TabsContent value="indexing"><IndexingTab canManage={canManage} /></TabsContent>
        <TabsContent value="security" className="space-y-8">
          <AccessPolicyCard canManage={canManage} />
          <PoliciesTab canManage={canManage} />
        </TabsContent>
      </UrlTabs>
      <Footnote />
    </Page>
  );
}

export function AdminIntegrationsPage() {
  const { has } = usePermissions();
  const canManage = has("settings.manage");
  return (
    <Page>
      <AdminHeader icon={<Server />} title="Integrations" description="Connect your self-hosted inference endpoints (vLLM or any OpenAI-compatible API) and define model profiles." />
      <UrlTabs initial="providers">
        <TabsList>
          <TabsTrigger value="providers"><Server />AI Providers</TabsTrigger>
          <TabsTrigger value="models"><Cpu />Model Profiles</TabsTrigger>
          <TabsTrigger value="gitlab"><GitBranch />GitLab</TabsTrigger>
        </TabsList>
        <TabsContent value="providers"><ProvidersTab canManage={canManage} /></TabsContent>
        <TabsContent value="models"><ModelsTab canManage={canManage} /></TabsContent>
        <TabsContent value="gitlab"><GitLabTab canManage={canManage} /></TabsContent>
      </UrlTabs>
      <Footnote />
    </Page>
  );
}

export function AdminUsersPage() {
  const { has } = usePermissions();
  return (
    <Page>
      <AdminHeader icon={<Users />} title="Users & Access" description="Roles control what users may do in CodePilot; GitLab permissions still apply to every repository action." />
      <UrlTabs initial="users">
        <TabsList>
          <TabsTrigger value="users"><Users />Users</TabsTrigger>
          <TabsTrigger value="roles"><KeySquare />Roles & Permissions</TabsTrigger>
          {has("settings.view") && <TabsTrigger value="sessions"><Timer />Sign-in & Sessions</TabsTrigger>}
        </TabsList>
        <TabsContent value="users"><UsersTab /></TabsContent>
        <TabsContent value="roles"><RolesTab /></TabsContent>
        {has("settings.view") && <TabsContent value="sessions"><AccessPolicyCard canManage={has("settings.manage")} /></TabsContent>}
      </UrlTabs>
      <Footnote />
    </Page>
  );
}

export function AdminAuditPage() {
  return (
    <Page>
      <AdminHeader icon={<ScrollText />} title="Audit Logs" description="Every sign-in, approval, GitLab write and configuration change, with outcome and source address." />
      <UrlTabs initial="log">
        <TabsList>
          <TabsTrigger value="log"><ScrollText />Audit log</TabsTrigger>
          <TabsTrigger value="security"><Activity />Security monitoring</TabsTrigger>
        </TabsList>
        <TabsContent value="log"><AuditTab /></TabsContent>
        <TabsContent value="security"><SecurityMonitoringTab /></TabsContent>
      </UrlTabs>
    </Page>
  );
}
