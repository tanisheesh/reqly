import { describeError } from "../../error-text";
import { Card } from "./card";

const retryCls =
  "rounded-md px-2.5 py-1 text-xs font-semibold text-cyan-300 ring-1 ring-cyan-600/40 hover:bg-cyan-600/15 " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

/** A placeholder block while a panel's data loads. */
export function PanelSkeleton({ className = "h-16" }: { className?: string }) {
  return <div aria-hidden="true" className={`animate-pulse rounded-lg bg-slate-800/60 ${className}`} />;
}

/** One line saying what failed, with a retry when there is something to retry. */
export function ErrorLine({
  error,
  onRetry,
  hints,
}: {
  error: unknown;
  onRetry?: () => void;
  hints?: Partial<Record<number, string>>;
}) {
  if (!error) return null;
  return (
    <div role="alert" className="mt-2 flex flex-wrap items-center gap-3 text-xs text-red-300">
      <span>{describeError(error, hints)}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className={retryCls}>
          Retry
        </button>
      )}
    </div>
  );
}

/** A panel whose data couldn't be loaded: its title, why, and a retry. */
export function PanelError({ title, error, onRetry }: { title: string; error: unknown; onRetry: () => void }) {
  return (
    <Card title={title}>
      <ErrorLine error={error} onRetry={onRetry} />
    </Card>
  );
}
