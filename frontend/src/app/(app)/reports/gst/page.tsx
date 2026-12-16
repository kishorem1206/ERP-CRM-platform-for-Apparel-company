"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  Legend, ResponsiveContainer,
} from "recharts";
import api from "@/lib/api";
import { DataTable, Column } from "@/components/shared/data-table";
import { DateRangeFilter, RangePreset, todayString } from "@/components/shared/date-picker";
import { exportRowsToCsv, CsvColumn } from "@/lib/csv-export";
import { parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatDate } from "@/lib/format";

const INDIGO   = "#0049A7";
const LAVENDER = "#0F78FF";
const TEAL     = "#8174F5";

const PRESETS: RangePreset[] = [
  { label: "30D", value: 30 },
  { label: "90D", value: 90 },
  { label: "YTD", value: "ytd" },
];

type TaxRow = Record<string, unknown> & {
  month: string; taxable_amount: string; cgst_amount: string;
  sgst_amount: string; igst_amount: string; total_amount: string;
  invoice_count?: number; entry_count?: number; note_count?: number;
};
type SummaryRow = Record<string, unknown> & {
  month: string; output_tax: string; credit_note_tax: string;
  net_output_tax: string; input_tax: string; net_payable: string;
};
type GstData = { summary: SummaryRow[]; output: TaxRow[]; credit_notes: TaxRow[]; input: TaxRow[] };

const fmt = (v: unknown) => `₹${Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** "2026-12" → "Dec 2026". */
function monthLabel(m: string): string {
  const [y, mo] = m.split("-").map(Number);
  if (!y || !mo) return m;
  return new Date(y, mo - 1, 1).toLocaleDateString("en-IN", { month: "short", year: "numeric" });
}

const monthCol = { key: "month", header: "Month", render: (r: { month: string }) => monthLabel(r.month) };

function taxCols(countKey: string, countHeader: string, suffix: string, totalHeader: string): Column<TaxRow>[] {
  return [
    monthCol,
    { key: countKey, header: countHeader },
    { key: "taxable_amount", header: "Taxable", render: (r) => fmt(r.taxable_amount) },
    { key: "cgst_amount", header: `CGST${suffix}`, render: (r) => fmt(r.cgst_amount) },
    { key: "sgst_amount", header: `SGST${suffix}`, render: (r) => fmt(r.sgst_amount) },
    { key: "igst_amount", header: `IGST${suffix}`, render: (r) => fmt(r.igst_amount) },
    { key: "total_amount", header: totalHeader, render: (r) => fmt(r.total_amount) },
  ];
}

const summaryCols: Column<SummaryRow>[] = [
  monthCol,
  { key: "output_tax", header: "Output GST (sales)", render: (r) => fmt(r.output_tax) },
  { key: "credit_note_tax", header: "Less credit notes", render: (r) => fmt(r.credit_note_tax) },
  { key: "net_output_tax", header: "Net output GST", render: (r) => fmt(r.net_output_tax) },
  { key: "input_tax", header: "Input GST (ITC)", render: (r) => fmt(r.input_tax) },
  {
    key: "net_payable", header: "Net GST payable",
    render: (r) => (
      <span className={`font-semibold ${Number(r.net_payable) < 0 ? "text-emerald-600" : ""}`}>
        {Number(r.net_payable) < 0 ? `${fmt(-Number(r.net_payable))} credit` : fmt(r.net_payable)}
      </span>
    ),
  },
];

const TABS = {
  summary: {
    label: "Summary", columns: summaryCols as unknown as Column<TaxRow>[],
    csv: [
      { key: "month_label", header: "Month" }, { key: "output_tax", header: "Output GST" },
      { key: "credit_note_tax", header: "Credit note GST" }, { key: "net_output_tax", header: "Net output GST" },
      { key: "input_tax", header: "Input GST (ITC)" }, { key: "net_payable", header: "Net GST payable" },
    ],
  },
  output: {
    label: "Sales (GSTR-1)", columns: taxCols("invoice_count", "Invoices", "", "Invoice total"),
    csv: [{ key: "month_label", header: "Month" }, { key: "invoice_count", header: "Invoices" }],
  },
  credit_notes: {
    label: "Credit notes", columns: taxCols("note_count", "Notes", "", "Credit note total"),
    csv: [{ key: "month_label", header: "Month" }, { key: "note_count", header: "Notes" }],
  },
  input: {
    label: "Purchases (ITC)", columns: taxCols("entry_count", "GRNs", " (ITC)", "Purchase total"),
    csv: [{ key: "month_label", header: "Month" }, { key: "entry_count", header: "GRNs" }],
  },
} as const;
type TabKey = keyof typeof TABS;

const TAX_CSV: CsvColumn[] = [
  { key: "taxable_amount", header: "Taxable" }, { key: "cgst_amount", header: "CGST" },
  { key: "sgst_amount", header: "SGST" }, { key: "igst_amount", header: "IGST" },
  { key: "total_amount", header: "Total" },
];

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border border-border rounded-xl shadow-lg px-3 py-2 text-xs">
      <p className="font-semibold mb-1 text-foreground">{label}</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.color }}>
          {p.name}: {fmt(p.value)}
        </p>
      ))}
    </div>
  );
}

const sum = (rows: Record<string, unknown>[], key: string) => rows.reduce((a, r) => a + Number(r[key] ?? 0), 0);

export default function GSTSummaryPage() {
  const [from, setFrom] = useState(`${new Date().getFullYear()}-01-01`);
  const [to, setTo]     = useState(todayString());
  const [tab, setTab]   = useState<TabKey>("summary");

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["report-gst", from, to],
    queryFn: async () => {
      const res = await api.get("/reports/gst-summary", { params: { from_date: from, to_date: to } });
      return res.data.data as GstData;
    },
    retry: retryUnlessClientError,
  });

  const rows = (data?.[tab] ?? []) as TaxRow[];
  const summary = data?.summary ?? [];
  const outTax = sum(summary, "output_tax");
  const cnTax = sum(summary, "credit_note_tax");
  const inTax = sum(summary, "input_tax");
  const net = sum(summary, "net_payable");
  const errorText = isError ? parseApiError(error, "The GST report could not be loaded.") : null;

  const chartData = [...summary].reverse().map((r) => ({
    month: monthLabel(r.month),
    "Net output GST": Number(r.net_output_tax),
    "Input GST (ITC)": Number(r.input_tax),
  }));

  function exportCsv() {
    const cfg = TABS[tab];
    const cols: CsvColumn[] = tab === "summary" ? [...cfg.csv] : [...cfg.csv, ...TAX_CSV];
    exportRowsToCsv(
      `GST_${cfg.label.replace(/[^A-Za-z0-9]+/g, "_")}_${from}_to_${to}`,
      cols,
      rows.map((r) => ({ ...r, month_label: monthLabel(r.month) })),
    );
  }

  return (
    <div className="p-8 space-y-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            REPORTS / GST
          </p>
          <h1 className="text-2xl font-bold tracking-tight">GST Report</h1>
          <p className="text-sm text-muted-foreground mt-1">
            GST on sales less credit notes, against GST paid on purchases, by month. Cancelled invoices,
            cancelled credit notes and draft or cancelled GRNs are left out.
          </p>
        </div>

        <div className="flex items-end gap-2 flex-wrap">
          <DateRangeFilter from={from} to={to} accent={LAVENDER} presets={PRESETS}
            onChange={(f, t) => { setFrom(f); setTo(t); }} />
          <button
            onClick={exportCsv}
            disabled={rows.length === 0}
            className="flex items-center gap-1.5 px-3 py-2.5 rounded-xl text-xs font-semibold border border-border transition-all hover:bg-muted/50 disabled:opacity-40 flex-shrink-0"
          >
            <Download className="h-3.5 w-3.5" /> CSV
          </button>
        </div>
      </div>

      {errorText && (
        <div className="flex items-center gap-3 text-sm text-red-600" role="alert">
          {errorText}
          <button onClick={() => refetch()} className="px-3 py-1 rounded-lg border border-red-300 text-xs font-semibold hover:bg-red-50">
            Try again
          </button>
        </div>
      )}

      {data && (
        <div data-testid="gst-cards" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            { label: "OUTPUT GST (SALES)", value: fmt(outTax), color: INDIGO },
            { label: "LESS CREDIT NOTES", value: fmt(cnTax), color: TEAL },
            { label: "INPUT GST (ITC)", value: fmt(inTax), color: LAVENDER },
            {
              label: net < 0 ? "NET GST CREDIT" : "NET GST PAYABLE",
              value: fmt(Math.abs(net)), color: net < 0 ? "#059669" : "#DC2626",
            },
          ].map((kpi) => (
            <div key={kpi.label} className="bg-card border border-border rounded-2xl p-6">
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{kpi.label}</p>
              <p className="text-2xl font-bold tracking-tight tabular-nums mt-1" style={{ color: kpi.color }}>{kpi.value}</p>
            </div>
          ))}
        </div>
      )}
      {data && (
        <p className="text-xs text-muted-foreground -mt-4">
          {formatDate(from)} to {formatDate(to)} · Net = output GST − credit notes − input GST.
        </p>
      )}

      {chartData.length > 0 && (
        <div className="bg-card border border-border rounded-2xl p-6">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">BY MONTH</p>
          <p className="text-sm font-medium mt-0.5 mb-4">Net output GST against input GST</p>
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={chartData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.6)" vertical={false} />
              <XAxis dataKey="month" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false}
                tickFormatter={(v) => `₹${v >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`} />
              <Tooltip content={<ChartTooltip />} />
              <Legend iconType="circle" iconSize={7}
                formatter={(v) => <span style={{ fontSize: 11, color: "#64748B" }}>{v}</span>} />
              <Bar dataKey="Net output GST" fill={INDIGO} radius={[4, 4, 0, 0]} maxBarSize={32} />
              <Bar dataKey="Input GST (ITC)" fill={LAVENDER} radius={[4, 4, 0, 0]} maxBarSize={32} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap" role="tablist">
        {(Object.keys(TABS) as TabKey[]).map((k) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              tab === k ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {TABS[k].label}
          </button>
        ))}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="px-6 py-4 border-b border-border">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{TABS[tab].label.toUpperCase()}</p>
          <p className="text-sm font-medium mt-0.5">
            {data ? `${rows.length} month${rows.length !== 1 ? "s" : ""}` : isError ? "—" : "Loading…"}
          </p>
        </div>
        <DataTable
          columns={TABS[tab].columns}
          data={rows}
          loading={isLoading}
          emptyMessage="Nothing in this period."
          error={errorText}
          onRetry={() => refetch()}
        />
      </div>
    </div>
  );
}
