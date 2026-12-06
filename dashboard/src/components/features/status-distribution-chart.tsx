import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { StatusDistributionPoint } from "../../api/client";
import { Card } from "../ui/card";
import { axisProps, CHART_MARGIN, GRID_STROKE, tooltipProps } from "../ui/chart-theme";

function colorForStatus(status: number): string {
  if (status < 300) return "#34d399";
  if (status < 400) return "#38bdf8";
  if (status < 500) return "#fbbf24";
  return "#f87171";
}

export function StatusDistributionChart({ data }: { data: StatusDistributionPoint[] }) {
  const chartData = data.map((d) => ({ ...d, status: String(d.status_code) }));

  return (
    <Card title="Status codes">
      <ResponsiveContainer width="100%" height={220}>
        <BarChart
          data={chartData}
          margin={CHART_MARGIN}
          barCategoryGap="35%"
        >
          <CartesianGrid strokeDasharray="3 3" stroke={GRID_STROKE} vertical={false} />
          <XAxis
            dataKey="status"
            {...axisProps}
          />
          <YAxis
            {...axisProps}
          />
          <Tooltip
            {...tooltipProps}
            cursor={{ fill: "rgba(255,255,255,0.03)" }}
          />
          <Bar dataKey="count" radius={[3, 3, 0, 0]}>
            {chartData.map((d) => (
              <Cell key={d.status} fill={colorForStatus(d.status_code)} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Card>
  );
}
