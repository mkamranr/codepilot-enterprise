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

const TaskDetailsPage = lazy(() => import("@/features/tasks/details/TaskDetailsPage"));
const AdminAiPage = lazy(() => import("@/features/admin/AdminAiPage"));
const AdminPlatformPage = lazy(() => import("@/features/admin/AdminPlatformPage"));
const AdminGovernancePage = lazy(() => import("@/features/admin/AdminGovernancePage"));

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
          <Route path="/analytics" element={<NotAvailablePage title="Analytics" description="Engineering analytics (throughput, cycle time, model usage) are not yet available in this release." />} />
          <Route path="/admin/ai" element={<RequirePermission perm={["settings.view"]}><AdminAiPage /></RequirePermission>} />
          <Route path="/admin/platform" element={<RequirePermission perm={["settings.view"]}><AdminPlatformPage /></RequirePermission>} />
          <Route path="/admin/governance" element={<RequirePermission perm={["users.view", "audit.view"]}><AdminGovernancePage /></RequirePermission>} />
          <Route path="*" element={<NotAvailablePage title="Page not found" description="The page you are looking for does not exist." />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
