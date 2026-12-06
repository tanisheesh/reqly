/** Shared Recharts styling: axis ticks at AA contrast on the dark cards, one tooltip look. */

export const CHART_MARGIN = { top: 4, right: 4, left: -16, bottom: 0 };
export const GRID_STROKE = "#1e293b";

export const axisProps = {
  stroke: "#334155",
  tick: { fill: "#94a3b8", fontSize: 11 },
  tickLine: false,
  axisLine: false,
} as const;

export const tooltipProps = {
  contentStyle: { background: "#0f172a", border: "1px solid #1e293b", borderRadius: 8, fontSize: 12 },
  labelStyle: { color: "#94a3b8", marginBottom: 4 },
} as const;
