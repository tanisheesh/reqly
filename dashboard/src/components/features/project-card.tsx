import { ReactNode, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Project, projectsApi } from "../../api/client";
import { Card } from "../ui/card";
import { buttonCls, inputCls } from "../ui/form-styles";
import { ErrorLine } from "../ui/panel-states";
import { KeysTab } from "./project-keys";
import { MembersTab } from "./project-members";
import { ServicesTab } from "./project-services";

type Tab = "services" | "keys" | "members";

export function ProjectCard({ project, isAdmin }: { project: Project; isAdmin: boolean }) {
  const [tab, setTab] = useState<Tab>("services");
  const tabs: { id: Tab; label: string }[] = [
    { id: "services", label: `Services (${project.services.length})` },
    ...(isAdmin ? [{ id: "keys" as Tab, label: "API keys" }, { id: "members" as Tab, label: "Members" }] : []),
  ];
  const content: Record<Tab, ReactNode> = {
    services: <ServicesTab project={project} isAdmin={isAdmin} />,
    keys: <KeysTab project={project} />,
    members: <MembersTab project={project} />,
  };
  return (
    <Card title={`${project.name} · ${project.slug}`}>
      <div className="mb-3 flex flex-wrap gap-1.5">
        {tabs.map((t) => (
          <button key={t.id} type="button" aria-pressed={tab === t.id} onClick={() => setTab(t.id)}
            className={`rounded-md px-2.5 py-1 text-[11px] font-semibold ring-1 transition-colors ${
              tab === t.id ? "bg-cyan-600/15 text-cyan-300 ring-cyan-600/30" : "text-slate-400 ring-slate-700 hover:text-slate-200"
            }`}>
            {t.label}
          </button>
        ))}
      </div>
      {content[tab]}
    </Card>
  );
}

export function CreateProject() {
  const qc = useQueryClient();
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => projectsApi.create(slug.trim().toLowerCase(), name.trim() || slug.trim()),
    onSuccess: () => {
      setSlug("");
      setName("");
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });
  return (
    <Card title="New project">
      <form onSubmit={(e) => { e.preventDefault(); create.mutate(); }} className="flex flex-wrap gap-2">
        <input aria-label="Project slug" placeholder="slug, e.g. payments" value={slug} onChange={(e) => setSlug(e.target.value)}
          className={`${inputCls} w-48 font-mono`} maxLength={63} />
        <input aria-label="Project name" placeholder="Name (optional)" value={name} onChange={(e) => setName(e.target.value)}
          className={`${inputCls} w-56`} maxLength={128} />
        <button type="submit" className={buttonCls} disabled={!slug.trim() || create.isPending}>Create project</button>
      </form>
      <ErrorLine error={create.error} />
    </Card>
  );
}
