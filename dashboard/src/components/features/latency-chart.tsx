import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { LatencyPoint, ReleaseMarker } from "../../api/client";
import { placeReleaseMarkers, RELEASE_MARKER_COLOR } from "../../release-markers";
import { Card } from "../ui/card";
import { formatBucketLabel, spansMultipleDays } from "../../format";
import { axisProps, CHART_MARGIN, GRID_STROKE, tooltipProps } from "../ui/chart-theme";

export function LatencyChart({
  data,
  releases = [],
}: {
  data: LatencyPoint[];
  releases?: ReleaseMarker[];
}) {
  const withDate = spansMultipleDays(data.map((d) => d.bucket));
  const chartData = data.map((d) => ({
    ...d,
    label: formatBucketLabel(d.bucket, withDate),
  }));
  const markers = placeReleaseMarkers(chartData, releases);

  return (
    <Card title="Latency — p50 / p95 / p99">
      <ResponsiveContainer width="100%" height={240}>
        <LineChart data={chartData} margin={CHART_MARGIN}>
          <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} vertical={false} />
          <XAxis
            dataKey="label"
            {...axisProps}
          />
          <YAxis
            {...axisProps}
            unit="ms"
          />
          <Tooltip
            {...tooltipProps}
            itemStyle={{ color: "#cbd5e1" }}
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
          <Legend
            wrapperStyle={{ fontSize: 11, paddingTop: 12, color: "#94a3b8" }}
          />
          <Line
            type="monotone"
            dataKey="p50_ms"
            stroke="#06b6d4"
            strokeWidth={1.5}
            dot={false}
            name="p50"
            activeDot={{ r: 3 }}
          />
          <Line
            type="monotone"
            dataKey="p95_ms"
            stroke="#fbbf24"
            strokeWidth={1.5}
            dot={false}
            name="p95"
            activeDot={{ r: 3 }}
          />
          <Line
            type="monotone"
            dataKey="p99_ms"
            stroke="#f87171"
            strokeWidth={1.5}
            dot={false}
            name="p99"
            activeDot={{ r: 3 }}
          />
        </LineChart>
      </ResponsiveContainer>
    </Card>
  );
}
