import { SessionUser } from "../api/auth";
import { AccountSection } from "../components/features/account-section";
import { quietButtonCls } from "../components/ui/form-styles";
import { ErrorLine, PanelSkeleton } from "../components/ui/panel-states";
import { CreateProject, ProjectCard } from "../components/features/project-card";
import { useProjects } from "../hooks/use-metrics";

export function SettingsPage({ user, onBack }: { user: SessionUser; onBack: () => void }) {
  const { data, error, isLoading, refetch } = useProjects();
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button type="button" onClick={onBack} className={quietButtonCls}>← Dashboard</button>
        <h2 className="text-sm font-semibold text-slate-200">Settings</h2>
      </div>
      <AccountSection user={user} />
      {user.is_admin && <CreateProject />}
      {isLoading && <PanelSkeleton className="h-24" />}
      <ErrorLine error={error} onRetry={() => void refetch()} />
      {data?.projects.map((p) => <ProjectCard key={p.id} project={p} isAdmin={user.is_admin} />)}
      {data && data.projects.length === 0 && (
        <p className="text-xs text-slate-400">You aren't a member of any project yet; ask an admin to add you.</p>
      )}
    </div>
  );
}
