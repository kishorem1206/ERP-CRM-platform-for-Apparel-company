"use client";

import Link from "next/link";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  Legend, ResponsiveContainer, RadialBarChart, RadialBar, PolarAngleAxis,
} from "recharts";
import { Column } from "@/components/shared/data-table";
import { ReportPage } from "@/components/reports/report-page";
import { formatDate } from "@/lib/format";
import { styleLabel } from "@/lib/style-label";

const INDIGO = "#0049A7";
const TEAL   = "#8174F5";
const GREEN  = "#0F78FF";
const AMBER  = "#A096F7";
const RED    = "#1D0DB0";

const STATUS_HEX: Record<string, string> = {
  cutting:   TEAL,
  checking:  AMBER,
  packing:   "#A096F7",
  completed: GREEN,
  cancelled: RED,
};

function StatusDot({ status }: { status: string }) {
  const color = STATUS_HEX[status?.toLowerCase()] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

type EffRow = Record<string, unknown> & {
  id: string; lot_number: string; style_name: string; style_code?: string | null; planned_qty: number;
  actual_qty: number; status: string; delivery_date: string | null;
  lot_date: string; efficiency_pct: string; variance: number;
};

const columns: Column<EffRow>[] = [
  { key: "lot_date",    header: "Date", sortable: true },
  {
    key: "lot_number", header: "Lot No.", sortable: true,
    render: (r) => <Link href={`/production/lots/${r.id}`} className="font-medium text-primary hover:underline">{r.lot_number}</Link>,
  },
  { key: "style_name",  header: "Style", render: (r) => styleLabel(r.style_name, r.style_code) },
  {
    key: "status", header: "Status",
    render: (r) => <StatusDot status={r.status} />,
  },
  { key: "planned_qty", header: "Planned",  sortable: true },
  { key: "actual_qty",  header: "Actual",   sortable: true },
  {
    key: "variance", header: "Variance",
    render: (r) => (
      <span className="tabular-nums font-medium" style={{ color: r.variance >= 0 ? "#0049A7" : "#1D0DB0" }}>
        {r.variance >= 0 ? "+" : ""}{r.variance}
      </span>
    ),
  },
  {
    key: "efficiency_pct", header: "Efficiency",
    render: (r) => {
      const pct = Number(r.efficiency_pct);
      return (
        <div className="flex items-center gap-2">
          <div className="w-16 h-1.5 rounded-full bg-muted overflow-hidden">
            <div
              className="h-full rounded-full transition-all"
              style={{
                width: `${Math.min(pct, 100)}%`,
                background: pct >= 90 ? GREEN : pct >= 70 ? AMBER : RED,
              }}
            />
          </div>
          <span className="text-sm font-semibold tabular-nums">{pct}%</span>
        </div>
      );
    },
  },
  { key: "delivery_date", header: "Delivery", render: (r) => (r.delivery_date ? formatDate(r.delivery_date) : "—") },
];

const STATUS_OPTIONS = [
  { value: "cutting", label: "Cutting" }, { value: "checking", label: "Checking" },
  { value: "packing", label: "Packing" }, { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
];

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border border-border rounded-xl shadow-lg px-3 py-2 text-xs">
      <p className="font-semibold mb-1 text-foreground truncate max-w-[160px]">{label}</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.color }}>{p.name}: {Number(p.value).toLocaleString("en-IN")}</p>
      ))}
    </div>
  );
}

function ProductionSummary({ rows }: { rows: EffRow[] }) {
  const completed = rows.filter((r) => r.status === "completed");
  const inProd    = rows.filter((r) => ["cutting", "checking", "packing"].includes(r.status));
  const avgEff    = completed.length
    ? Math.round(completed.reduce((s, r) => s + Number(r.efficiency_pct), 0) / completed.length)
    : 0;
  const chartData = [...rows]
    .sort((a, b) => b.lot_date.localeCompare(a.lot_date))
    .slice(0, 10)
    .reverse()
    .map((r) => ({
      name:    r.lot_number.length > 10 ? r.lot_number.slice(-8) : r.lot_number,
      planned: r.planned_qty,
      actual:  r.actual_qty,
    }));
  const gaugeData = [{ name: "Efficiency", value: avgEff, fill: avgEff >= 90 ? GREEN : avgEff >= 70 ? AMBER : RED }];

  return (
    <div className="space-y-6">
      <div data-testid="production-cards" className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {[
          { label: "LOTS",            value: rows.length,       color: undefined },
          { label: "IN PRODUCTION",   value: inProd.length,     color: "#0049A7" },
          { label: "COMPLETED",       value: completed.length,  color: "#0049A7" },
          { label: "AVG EFFICIENCY",  value: avgEff ? `${avgEff}%` : "—",
            color: avgEff >= 90 ? "#0049A7" : "#1D0DB0" },
        ].map((kpi) => (
          <div key={kpi.label} className="bg-card border border-border rounded-2xl p-6">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{kpi.label}</p>
            <p className="text-2xl font-bold tracking-tight tabular-nums mt-1" style={kpi.color ? { color: kpi.color } : undefined}>{kpi.value}</p>
          </div>
        ))}
      </div>

      {/* Charts row */}
      {(
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
          {/* Planned vs Actual bar chart */}
          <div className="xl:col-span-2 bg-card border border-border rounded-2xl p-6">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">PLANNED VS ACTUAL OUTPUT</p>
            <p className="text-sm font-medium mt-0.5 mb-4">Most recent {chartData.length} lots</p>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={chartData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }} barGap={4}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.6)" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip />} />
                <Legend iconType="circle" iconSize={7}
                  formatter={(v) => <span style={{ fontSize: 11, color: "#64748B" }}>{v}</span>} />
                <Bar dataKey="planned" name="Planned" fill={INDIGO} radius={[4, 4, 0, 0]} maxBarSize={32} />
                <Bar dataKey="actual"  name="Actual"  fill={TEAL}   radius={[4, 4, 0, 0]} maxBarSize={32} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          {/* Efficiency gauge */}
          <div className="bg-card border border-border rounded-2xl p-6 flex flex-col items-center justify-center">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground self-start">AVG EFFICIENCY</p>
            <p className="text-xs text-muted-foreground mb-2 self-start mt-0.5">Completed lots only</p>
            {avgEff > 0 ? (
              <>
                <ResponsiveContainer width="100%" height={160}>
                  <RadialBarChart cx="50%" cy="70%" innerRadius="60%" outerRadius="100%"
                    startAngle={180} endAngle={0} data={gaugeData}>
                    <PolarAngleAxis type="number" domain={[0, 100]} angleAxisId={0} tick={false} />
                    <RadialBar background dataKey="value" cornerRadius={8} angleAxisId={0} />
                  </RadialBarChart>
                </ResponsiveContainer>
                <p className="text-4xl font-bold -mt-10" style={{ color: gaugeData[0].fill }}>
                  {avgEff}%
                </p>
                <p className="text-xs text-muted-foreground mt-1">
                  {avgEff >= 90 ? "Excellent" : avgEff >= 70 ? "Good" : "Needs attention"}
                </p>
              </>
            ) : (
              <p className="text-sm text-muted-foreground mt-8">No completed lots yet</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default function ProductionEfficiencyPage() {
  return (
    <ReportPage<EffRow>
      breadcrumb="REPORTS / PRODUCTION"
      title="Production Report"
      description="Planned vs actual output for the lots made in the period. Cancelled lots show only when you pick Cancelled."
      queryKey="report-production-efficiency"
      endpoint="/reports/production-efficiency"
      filters={[{ key: "status", label: "Status", options: STATUS_OPTIONS }]}
      columns={columns}
      csvColumns={[
        { key: "lot_date", header: "Date" }, { key: "lot_number", header: "Lot No." },
        { key: "style_name", header: "Style" }, { key: "status", header: "Status" },
        { key: "planned_qty", header: "Planned" }, { key: "actual_qty", header: "Actual" },
        { key: "variance", header: "Variance" }, { key: "efficiency_pct", header: "Efficiency %" },
        { key: "delivery_date", header: "Delivery" },
      ]}
      totals={[
        { key: "planned_qty", label: "PLANNED PIECES" },
        { key: "actual_qty", label: "ACTUAL PIECES" },
      ]}
      extra={(rows) => <ProductionSummary rows={rows} />}
    />
  );
}
