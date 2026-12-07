import { ReactNode } from "react";

interface ScrollXProps {
  /** Names the region for screen readers, e.g. "Top routes table". */
  label: string;
  children: ReactNode;
  className?: string;
}

/** A table too wide for a phone scrolls sideways inside this, never the page.
 * Focusable, so the scroll works from the keyboard too (WCAG 2.1.1). */
export function ScrollX({ label, children, className = "" }: ScrollXProps) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className={`overflow-x-auto rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400 ${className}`}
    >
      {children}
    </div>
  );
}
