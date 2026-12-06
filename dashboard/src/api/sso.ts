// The SSO callback lands on the dashboard with "#reqly_sso=<one-time code>"
// or "#reqly_sso_error=<reason>" (in the fragment, so it never reaches a
// server or a Referer). Read it once and take it out of the address bar.

export type SsoReturn = { code: string } | { error: string } | null;

export function takeSsoReturn(): SsoReturn {
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash) return null;
  const params = new URLSearchParams(hash);
  const code = params.get("reqly_sso");
  const error = params.get("reqly_sso_error");
  if (code === null && error === null) return null;
  const { pathname, search } = window.location;
  window.history.replaceState(window.history.state, "", pathname + search);
  return code !== null ? { code } : { error: error || "Sign-in failed." };
}

/** This page's address without the fragment: where SSO comes back to. */
export function ssoReturnAddress(): string {
  return window.location.href.split("#")[0];
}
