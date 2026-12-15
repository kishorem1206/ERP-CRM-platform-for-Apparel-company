"use client";
import { RETAIL_ACCENT } from "@/lib/retail";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const daysAgo = (n: number) => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d); };

export const RANGE_PRESETS: { key: string; label: string; range: () => [string, string] }[] = [
  { key: "today", label: "Today", range: () => [daysAgo(0), daysAgo(0)] },
  { key: "yesterday", label: "Yesterday", range: () => [daysAgo(1), daysAgo(1)] },
  { key: "7d", label: "Last 7 days", range: () => [daysAgo(6), daysAgo(0)] },
  { key: "month", label: "This month", range: () => { const d = new Date(); return [iso(new Date(d.getFullYear(), d.getMonth(), 1)), iso(d)]; } },
  { key: "30d", label: "Last 30 days", range: () => [daysAgo(29), daysAgo(0)] },
  { key: "90d", label: "Last 90 days", range: () => [daysAgo(89), daysAgo(0)] },
];

/** Preset buttons plus custom from/to dates, in one row. */
export function DateRangeBar({ from, to, onChange }: { from: string; to: string; onChange: (from: string, to: string) => void }) {
  const active = RANGE_PRESETS.find((p) => { const [f, t] = p.range(); return f === from && t === to; })?.key;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex flex-wrap items-center gap-1 p-1 bg-muted/50 rounded-xl">
        {RANGE_PRESETS.map((p) => (
          <button key={p.key} onClick={() => onChange(...p.range())}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${active === p.key ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
            {p.label}
          </button>
        ))}
      </div>
      <input type="date" value={from} max={to < daysAgo(0) ? to : daysAgo(0)} onChange={(e) => e.target.value && onChange(e.target.value, to)}
        className="rounded-lg border border-input bg-background px-2 py-1.5 text-xs" style={{ accentColor: RETAIL_ACCENT }} />
      <span className="text-xs text-muted-foreground">to</span>
      <input type="date" value={to} min={from} max={daysAgo(0)} onChange={(e) => e.target.value && onChange(from, e.target.value)}
        className="rounded-lg border border-input bg-background px-2 py-1.5 text-xs" />
    </div>
  );
}

export const defaultRange = () => RANGE_PRESETS.find((p) => p.key === "30d")!.range();
