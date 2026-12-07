import { useEffect, useRef, useState } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { Dashboard } from "./pages/dashboard";
import { LoginPage } from "./pages/login-page";
import { authApi } from "./api/client";
import { clearSession, currentSession, saveSession, SessionUser, SIGNED_OUT_EVENT } from "./api/auth";
import { takeSsoReturn } from "./api/sso";
import { ErrorLine } from "./components/ui/panel-states";

const queryClient = new QueryClient();

function Gate() {
  const { data: config, isLoading, error, refetch } = useQuery({
    queryKey: ["auth-config"], queryFn: authApi.config, staleTime: Infinity,
  });
  const [user, setUser] = useState<SessionUser | null>(() => currentSession()?.user ?? null);
  const [signingIn, setSigningIn] = useState(false);
  const [ssoError, setSsoError] = useState<string | null>(null);
  const [ssoPending, setSsoPending] = useState(false);
  const ssoReturn = useRef(takeSsoReturn()); // once, before anything renders

  useEffect(() => {
    const back = ssoReturn.current;
    ssoReturn.current = null;
    if (!back) return;
    if ("error" in back) {
      setSsoError(back.error);
      setSigningIn(true);
      return;
    }
    setSsoPending(true);
    const exchange = async () => {
      try {
        const result = await authApi.ssoExchange(back.code);
        saveSession(result.token, result.expires_at, result.user);
        queryClient.clear();
        setUser(result.user);
      } catch (err: unknown) {
        setSsoError(err instanceof Error ? err.message : "Sign-in failed.");
        setSigningIn(true);
      } finally {
        setSsoPending(false);
      }
    };
    void exchange();
  }, []);

  useEffect(() => {
    const onSignedOut = () => {
      setUser(null);
      queryClient.clear(); // nothing read with the old session stays on screen
    };
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
  }, []);

  if (error && !config) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 p-6">
        <div className="max-w-md text-sm text-slate-300">
          <h1 className="text-base font-semibold text-slate-100">Reqly can't reach its collector</h1>
          <ErrorLine error={error} onRetry={() => void refetch()} />
        </div>
      </main>
    );
  }
  if (isLoading || !config || ssoPending) return <div className="min-h-screen bg-slate-950" />;

  const mustSignIn = !config.public_dashboard && user === null;
  if (mustSignIn || signingIn) {
    return (
      <LoginPage
        sso={config.sso ?? null}
        initialError={ssoError}
        onSignedIn={(u) => {
          queryClient.clear();
          setUser(u);
          setSigningIn(false);
          setSsoError(null);
        }}
        onCancel={mustSignIn ? undefined : () => { setSigningIn(false); setSsoError(null); }}
      />
    );
  }

  return (
    <Dashboard
      user={user}
      onSignIn={config.login ? () => setSigningIn(true) : undefined}
      onSignOut={() => {
        const token = currentSession()?.token;
        clearSession(); // at once: revoking it on the collector is best effort
        if (token) void authApi.logout(token);
      }}
    />
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Gate />
    </QueryClientProvider>
  );
}
