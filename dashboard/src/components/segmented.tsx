const focusCls = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

const SIZES = {
  md: { group: "h-8 rounded-md border border-slate-700 bg-slate-800 gap-px", item: "px-3 text-xs font-medium" },
  sm: { group: "rounded-md ring-1 ring-slate-700", item: "px-2 py-0.5 text-[11px] font-semibold" },
} as const;

/** A row of toggle buttons for one choice (a time window, a usage window). */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  size = "md",
}: {
  label: string;
  options: readonly T[];
  value: T;
  onChange: (value: T) => void;
  size?: keyof typeof SIZES;
}) {
  const style = SIZES[size];
  return (
    <div role="group" aria-label={label} className={`flex overflow-hidden ${style.group}`}>
      {options.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={value === option}
          onClick={() => onChange(option)}
          className={`${style.item} transition-colors ${focusCls} ${
            value === option ? "bg-cyan-950 text-cyan-200" : "text-slate-400 hover:bg-slate-700/60 hover:text-slate-100"
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  );
}
