import { FormEvent, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { accountApi } from "../../api/client";
import { clearSession, SessionUser } from "../../api/auth";
import { Card } from "../ui/card";
import { buttonCls, inputCls } from "../ui/form-styles";
import { ErrorLine } from "../ui/panel-states";

/** Who is signed in, and a password change (which signs every session out). */
export function AccountSection({ user }: { user: SessionUser }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const change = useMutation({
    mutationFn: () => accountApi.changePassword(current, next),
    // The collector ends every session of this user: sign in again.
    onSuccess: () => setTimeout(clearSession, 1500),
  });
  const mismatch = repeat.length > 0 && next !== repeat;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!mismatch) change.mutate();
  }

  return (
    <Card title="Account">
      <p className="mb-4 text-xs text-slate-400">
        Signed in as <span className="font-mono text-slate-300">{user.username}</span>
        {user.is_admin ? " (admin of every project)" : ""}.
      </p>
      <form onSubmit={submit} className="grid max-w-md gap-2">
        <input type="password" aria-label="Current password" autoComplete="current-password" placeholder="Current password" value={current}
          onChange={(e) => setCurrent(e.target.value)} className={inputCls} />
        <input type="password" aria-label="New password" autoComplete="new-password" placeholder="New password (12+ characters)" value={next}
          onChange={(e) => setNext(e.target.value)} className={inputCls} />
        <input type="password" aria-label="Repeat the new password" autoComplete="new-password" placeholder="Repeat the new password" value={repeat}
          onChange={(e) => setRepeat(e.target.value)} className={inputCls} />
        {mismatch && <p className="text-xs text-amber-300">The new passwords don't match.</p>}
        <div>
          <button type="submit" className={buttonCls}
            disabled={change.isPending || change.isSuccess || !current || next.length < 12 || next !== repeat}>
            {change.isPending ? "Changing…" : "Change password"}
          </button>
        </div>
        {change.isSuccess && (
          <p className="text-xs text-emerald-400">Password changed. Every session was signed out — sign in again.</p>
        )}
        <ErrorLine error={change.error} />
      </form>
    </Card>
  );
}
