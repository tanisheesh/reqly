import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Project, projectsApi } from "../../api/client";
import { buttonCls, inputCls, quietButtonCls } from "../ui/form-styles";
import { ErrorLine, PanelSkeleton } from "../ui/panel-states";

/** A project's members: who can read its services. */
export function MembersTab({ project }: { project: Project }) {
  const qc = useQueryClient();
  const queryKey = ["project-members", project.id];
  const { data, error, isLoading, refetch } = useQuery({ queryKey, queryFn: () => projectsApi.members(project.id), retry: false });
  const [username, setUsername] = useState("");
  const add = useMutation({
    mutationFn: () => projectsApi.addMember(project.id, username.trim()),
    onSuccess: () => {
      setUsername("");
      qc.invalidateQueries({ queryKey });
    },
  });
  const remove = useMutation({
    mutationFn: (userId: number) => projectsApi.removeMember(project.id, userId),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  });

  return (
    <div>
      <p className="mb-3 text-xs text-slate-400">
        Members can read this project's services. Admins can read every project without being added.
      </p>
      <form onSubmit={(e) => { e.preventDefault(); add.mutate(); }} className="mb-3 flex flex-wrap gap-2">
        <input aria-label="Username" placeholder="username" value={username} onChange={(e) => setUsername(e.target.value)}
          className={`${inputCls} min-w-[180px]`} />
        <button type="submit" className={buttonCls} disabled={add.isPending || !username.trim()}>Add member</button>
      </form>
      <ErrorLine error={add.error} />
      <ErrorLine error={error} onRetry={() => void refetch()} />
      {isLoading && <PanelSkeleton className="h-10" />}
      {data && data.members.length === 0 && (
        <p className="text-xs text-slate-400">No members yet. Add a user by their username above.</p>
      )}
      <ul className="divide-y divide-slate-800/60">
        {data?.members.map((m) => (
          <li key={m.user_id} className="flex items-center gap-3 py-2 text-xs">
            <span className="font-mono text-slate-200">{m.username}</span>
            {m.is_admin && <span className="text-[10px] text-slate-400">admin</span>}
            <span className="flex-1" />
            <button className={quietButtonCls} disabled={remove.isPending} onClick={() => remove.mutate(m.user_id)}>
              Remove
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
