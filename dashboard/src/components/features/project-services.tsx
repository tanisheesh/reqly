import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Project, projectsApi } from "../../api/client";
import { useServices } from "../../hooks/use-metrics";
import { buttonCls, inputCls } from "../ui/form-styles";
import { ErrorLine } from "../ui/panel-states";

/** A project's services, and (for admins) moving another service into it. */
export function ServicesTab({ project, isAdmin }: { project: Project; isAdmin: boolean }) {
  const qc = useQueryClient();
  const { data: all } = useServices();
  const [service, setService] = useState("");
  const move = useMutation({
    mutationFn: () => projectsApi.moveService(project.id, service),
    onSuccess: () => {
      setService("");
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });
  const candidates = (all?.services ?? []).filter((s) => !project.services.includes(s));

  return (
    <div>
      {project.services.length === 0 ? (
        <p className="mb-3 text-xs text-slate-400">
          No services yet. A service joins this project when one of its ingest keys sends its first events.
        </p>
      ) : (
        <ul className="mb-3 flex flex-wrap gap-1.5">
          {project.services.map((s) => (
            <li key={s} className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-300">{s}</li>
          ))}
        </ul>
      )}
      {isAdmin && candidates.length > 0 && (
        <form onSubmit={(e) => { e.preventDefault(); move.mutate(); }} className="flex flex-wrap items-center gap-2">
          <select aria-label="Service to move here" value={service} onChange={(e) => setService(e.target.value)} className={inputCls}>
            <option value="">Move a service here…</option>
            {candidates.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <button type="submit" className={buttonCls} disabled={!service || move.isPending}>Move</button>
          <span className="text-[11px] text-slate-400">Its history moves with it; keys of its old project lose access.</span>
        </form>
      )}
      <ErrorLine error={move.error} />
    </div>
  );
}
