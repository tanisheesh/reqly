import { SessionUser } from "../../api/auth";

const buttonCls =
  "rounded-md px-2 py-1 text-slate-400 ring-1 ring-slate-700 hover:text-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

/** Who is signed in, with Settings and Sign out; or a Sign in button when the dashboard is public. */
export function AccountMenu({
  user,
  onSignIn,
  onSignOut,
  onSettings,
}: {
  user: SessionUser | null;
  onSignIn?: () => void;
  onSignOut: () => void;
  onSettings: () => void;
}) {
  if (user) {
    return (
      <div className="flex items-center gap-2 text-xs">
        <span className="hidden text-slate-400 sm:inline" title={user.is_admin ? "admin" : undefined}>
          {user.username}
        </span>
        <button type="button" onClick={onSettings} className={buttonCls}>
          Settings
        </button>
        <button type="button" onClick={onSignOut} className={buttonCls}>
          Sign out
        </button>
      </div>
    );
  }
  if (!onSignIn) return null;
  return (
    <button type="button" onClick={onSignIn} className={`text-xs ${buttonCls}`}>
      Sign in
    </button>
  );
}
