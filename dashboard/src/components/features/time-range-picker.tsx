import { TimeWindow } from "../../api/client";
import { Segmented } from "../ui/segmented";

const WINDOWS: readonly TimeWindow[] = ["1h", "6h", "24h", "7d"];

export function TimeRangePicker({ value, onChange }: { value: TimeWindow; onChange: (window: TimeWindow) => void }) {
  return <Segmented label="Time window" options={WINDOWS} value={value} onChange={onChange} />;
}
