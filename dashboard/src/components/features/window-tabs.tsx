import { UsageWindow } from "../../api/client";
import { Segmented } from "../ui/segmented";

const WINDOWS: readonly UsageWindow[] = ["24h", "7d", "30d"];

export function WindowTabs({ value, onChange }: { value: UsageWindow; onChange: (w: UsageWindow) => void }) {
  return <Segmented label="Usage window" options={WINDOWS} value={value} onChange={onChange} size="sm" />;
}
