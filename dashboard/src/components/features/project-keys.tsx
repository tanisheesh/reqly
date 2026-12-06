import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiKey, HttpError, KeyScope, Project, projectsApi } from "../../api/client";
import { buttonCls, formatWhen, inputCls, quietButtonCls } from "../ui/form-styles";
import { ErrorLine, PanelSkeleton } from "../ui/panel-states";

const SCOPES: { scope: KeyScope; hint: string }[] = [
  { scope: "ingest", hint: "send events (SDKs, OTLP)" },
  { scope: "read", hint: "read this project's data" },
  { scope: "admin", hint: "SLOs, specs, this project's keys" },
];

function NewKey({ secret, onDone }: { secret: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
      <p className="mb-2 text-xs text-amber-200">Copy this key now — it is shown only once and can't be recovered.</p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 flex-1 break-all rounded bg-slate-950 px-2 py-1 font-mono text-xs text-slate-100">{secret}</code>
        <button
          className={buttonCls}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(secret);
              setCopied(true);
            } catch {
              setCopied(false);
            }
          }}
        >
          {copied ? "Copied" : "Copy"}
        </button>
        <button className={quietButtonCls} onClick={onDone}>Done</button>
      </div>
    </div>
  );
}

function KeyRow({ apiKey, onRevoked }: { apiKey: ApiKey; onRevoked: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const revoke = useMutation({ mutationFn: () => projectsApi.revokeKey(apiKey.id), onSuccess: onRevoked });
  const revoked = apiKey.revoked_at !== null;
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-xs ${revoked ? "opacity-50" : ""}`}>
      <span className="font-medium text-slate-200">{apiKey.name}</span>
      <code className="font-mono text-slate-400">{apiKey.prefix}…</code>
      <span className="flex gap-1">
        {apiKey.scopes.map((s) => (
          <span key={s} className="rounded bg-slate-800 px-1.5 py-px text-[10px] font-semibold text-slate-300">{s}</span>
        ))}
      </span>
      <span className="text-slate-400">used {formatWhen(apiKey.last_used_at)}</span>
      <span className="flex-1" />
      {revoked ? (
        <span className="text-[11px] text-slate-400">revoked {formatWhen(apiKey.revoked_at)}</span>
      ) : confirming ? (
        <span className="flex items-center gap-2">
          <button className="rounded-md bg-red-500/15 px-2 py-1 text-xs font-semibold text-red-300 ring-1 ring-red-500/30"
            disabled={revoke.isPending} onClick={() => revoke.mutate()}>
            Confirm revoke
          </button>
          <button className={quietButtonCls} onClick={() => setConfirming(false)}>Cancel</button>
        </span>
      ) : (
        <button className={quietButtonCls} onClick={() => setConfirming(true)}>Revoke</button>
      )}
      <ErrorLine error={revoke.error} />
    </li>
  );
}

export function KeysTab({ project }: { project: Project }) {
  const qc = useQueryClient();
  const queryKey = ["project-keys", project.id];
  const { data, error, isLoading, refetch } = useQuery({ queryKey, queryFn: () => projectsApi.keys(project.id), retry: false });
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<KeyScope[]>(["ingest"]);
  const [secret, setSecret] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => projectsApi.createKey(project.id, name.trim(), scopes),
    onSuccess: (key) => {
      setSecret(key.key);
      setName("");
      qc.invalidateQueries({ queryKey });
    },
  });

  if (error instanceof HttpError && error.status === 403) {
    return <p className="text-xs text-slate-400">Only this project's admins can see its keys.</p>;
  }

  return (
    <div>
      {secret && <NewKey secret={secret} onDone={() => setSecret(null)} />}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
        className="mb-3 flex flex-wrap items-center gap-3"
      >
        <input aria-label="Key name" placeholder="Key name, e.g. checkout-api prod" value={name} maxLength={128}
          onChange={(e) => setName(e.target.value)} className={`${inputCls} min-w-[220px] flex-1`} />
        {SCOPES.map(({ scope, hint }) => (
          <label key={scope} className="flex items-center gap-1.5 text-xs text-slate-400" title={hint}>
            <input type="checkbox" checked={scopes.includes(scope)}
              onChange={(e) => setScopes((cur) => (e.target.checked ? [...cur, scope] : cur.filter((s) => s !== scope)))} />
            {scope}
          </label>
        ))}
        <button type="submit" className={buttonCls} disabled={create.isPending || !name.trim() || scopes.length === 0}>
          Create key
        </button>
      </form>
      <ErrorLine error={create.error} />
      <ErrorLine error={error} onRetry={() => void refetch()} />
      {isLoading && <PanelSkeleton className="h-10" />}
      {data && data.keys.length === 0 && (
        <p className="text-xs text-slate-400">No keys yet. Create one above for each app or environment that sends events.</p>
      )}
      <ul className="divide-y divide-slate-800/60">
        {data?.keys.map((k) => (
          <KeyRow key={k.id} apiKey={k} onRevoked={() => qc.invalidateQueries({ queryKey })} />
        ))}
      </ul>
    </div>
  );
}
