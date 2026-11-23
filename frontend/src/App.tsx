import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { Spinner } from "@/components/ui/feedback";
import { useMe, usePermissions } from "@/hooks/useAuth";
import { ActivityPage } from "@/features/activity/ActivityPage";
import { ApprovalCenterPage } from "@/features/approvals/ApprovalCenterPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { NotAvailablePage } from "@/features/misc/NotAvailablePage";
import { ProjectsPage } from "@/features/projects/ProjectsPage";
import { ProjectWorkspacePage } from "@/features/projects/ProjectWorkspacePage";
import { TasksPage } from "@/features/tasks/TasksPage";
import { AgentDetailPage, AgentsPage } from "@/features/agents/AgentsPages";
import { ReportsPage } from "@/features/reports/ReportsPage";

const TaskDetailsPage = lazy(() => import("@/features/tasks/details/TaskDetailsPage"));
const AdminConfigurationPage = lazy(() => import("@/features/admin/AdminPages").then((m) => ({ default: m.AdminConfigurationPage })));
const AdminIntegrationsPage = lazy(() => import("@/features/admin/AdminPages").then((m) => ({ default: m.AdminIntegrationsPage })));
const AdminUsersPage = lazy(() => import("@/features/admin/AdminPages").then((m) => ({ default: m.AdminUsersPage })));
const AdminAuditPage = lazy(() => import("@/features/admin/AdminPages").then((m) => ({ default: m.AdminAuditPage })));

function FullPageSpinner() {
  return <div className="flex h-full items-center justify-center"><Spinner className="size-6" /></div>;
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { data, isLoading } = useMe();
  const location = useLocation();
  if (isLoading) return <FullPageSpinner />;
  if (!data) return <Navigate to={`/login?redirect=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  return <>{children}</>;
}

function RequirePermission({ perm, children }: { perm: string[]; children: ReactNode }) {
  const { any } = usePermissions();
  if (!any(...perm)) return <NotAvailablePage title="Access denied" description="Your role does not grant access to this area." />;
  return <>{children}</>;
}

export function App() {
  return (
    <Suspense fallback={<FullPageSpinner />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth><AppShell /></RequireAuth>}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspacePage />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/tasks/:taskId" element={<TaskDetailsPage />} />
          <Route path="/approvals" element={<ApprovalCenterPage />} />
          <Route path="/activity" element={<ActivityPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/agents/:name" element={<AgentDetailPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/analytics" element={<Navigate to="/reports" replace />} />
          <Route path="/admin" element={<Navigate to="/admin/configuration" replace />} />
          <Route path="/admin/configuration" element={<RequirePermission perm={["settings.view"]}><AdminConfigurationPage /></RequirePermission>} />
          <Route path="/admin/integrations" element={<RequirePermission perm={["settings.view"]}><AdminIntegrationsPage /></RequirePermission>} />
          <Route path="/admin/users" element={<RequirePermission perm={["users.view"]}><AdminUsersPage /></RequirePermission>} />
          <Route path="/admin/audit" element={<RequirePermission perm={["audit.view"]}><AdminAuditPage /></RequirePermission>} />
          <Route path="/admin/ai" element={<Navigate to="/admin/integrations" replace />} />
          <Route path="/admin/platform" element={<Navigate to="/admin/configuration" replace />} />
          <Route path="/admin/governance" element={<Navigate to="/admin/users" replace />} />
          <Route path="*" element={<NotAvailablePage title="Page not found" description="The page you are looking for does not exist." />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
