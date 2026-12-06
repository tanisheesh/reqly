import {
  Area,
  CartesianGrid,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ErrorRatePoint, ReleaseMarker } from "../../api/client";
import { placeReleaseMarkers, RELEASE_MARKER_COLOR } from "../../release-markers";
import { Card } from "../ui/card";
import { ERROR_RATE_THRESHOLD, formatBucketLabel, formatPercent, isHighErrorRate, spansMultipleDays } from "../../format";
import { axisProps, CHART_MARGIN, GRID_STROKE, tooltipProps } from "../ui/chart-theme";

const THRESHOLD_PCT = ERROR_RATE_THRESHOLD * 100;

export function ErrorRateChart({
  data,
  releases = [],
}: {
  data: ErrorRatePoint[];
  releases?: ReleaseMarker[];
}) {
  const withDate = spansMultipleDays(data.map((d) => d.bucket));
  const chartData = data.map((d) => ({
    ...d,
    label: formatBucketLabel(d.bucket, withDate),
    error_rate_pct: d.error_rate * 100,
  }));
  const markers = placeReleaseMarkers(chartData, releases);

  const latest = chartData.at(-1)?.error_rate ?? null;

  return (
    <Card
      title="Error rate"
      action={
        latest !== null ? (
          <span
            className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${
              isHighErrorRate(latest)
                ? "bg-red-500/10 text-red-400 ring-1 ring-red-500/20"
                : "bg-emerald-500/10 text-emerald-400 ring-1 ring-emerald-500/20"
            }`}
          >
            {formatPercent(latest)} latest
          </span>
        ) : null
      }
    >
      <ResponsiveContainer width="100%" height={220}>
        <ComposedChart data={chartData} margin={CHART_MARGIN}>
          <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} vertical={false} />
          <XAxis
            dataKey="label"
            {...axisProps}
          />
          <YAxis
            {...axisProps}
            unit="%"
          />
          <Tooltip
            {...tooltipProps}
            formatter={(value) => [`${Number(value ?? 0).toFixed(2)}%`, "error rate"]}
          />
          <ReferenceLine
            y={THRESHOLD_PCT}
            stroke="#f87171"
            strokeDasharray="4 4"
            strokeOpacity={0.5}
            label={{ value: "5% threshold", fill: "#f87171", fontSize: 10, dx: -4 }}
          />
          {markers.map((m) => (
            <ReferenceLine
              key={m.release}
              x={m.x}
              stroke={RELEASE_MARKER_COLOR}
              strokeDasharray="2 3"
              label={{ value: m.release, position: "insideTopLeft", fill: RELEASE_MARKER_COLOR, fontSize: 10 }}
            />
          ))}
          <Area
            type="monotone"
            dataKey="error_rate_pct"
            stroke="#f87171"
            strokeWidth={1.5}
            fill="#f87171"
            fillOpacity={0.12}
            name="error rate"
          />
        </ComposedChart>
      </ResponsiveContainer>
    </Card>
  );
}
