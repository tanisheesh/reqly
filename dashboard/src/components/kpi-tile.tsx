/** One headline number (requests/min, p95, error rate), or a dash without data. */
export function KpiTile({
  label,
  value,
  unit = "",
  color = "cyan",
}: {
  label: string;
  value: string | number | null;
  unit?: string;
  color?: "cyan" | "red" | "green" | "amber";
}) {
  const colorMap = {
    cyan: "text-cyan-400",
    red: "text-red-400",
    green: "text-emerald-400",
    amber: "text-amber-400",
  };
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900 px-4 py-3">
      <p className="mb-1 text-[11px] font-semibold uppercase tracking-widest text-slate-400">
        {label}
      </p>
      <p className={`font-mono text-2xl font-semibold tracking-tight ${colorMap[color]}`}>
        {value === null ? "—" : value}
        {value !== null && unit && (
          <span className="ml-1 text-sm font-normal text-slate-400">{unit}</span>
        )}
      </p>
    </div>
  );
}
