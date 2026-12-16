"use client";

import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  Legend, ResponsiveContainer,
} from "recharts";
import { Column } from "@/components/shared/data-table";
import { ReportPage } from "@/components/reports/report-page";
import { formatRupees } from "@/lib/format";

const LAVENDER = "#0F78FF";
const TEAL     = "#8174F5";
const BLUE     = "#0049A7";

type PurchaseRow = Record<string, unknown> & {
  vendor_name: string; vendor_type: string; entry_count: number;
  taxable_amount: string; cgst_amount: string; sgst_amount: string;
  igst_amount: string; total_amount: string; paid_amount: string;
  debited_amount: string; outstanding: string;
};

const fmt = (v: unknown) => formatRupees(Number(v ?? 0));
const typeLabel = (t: string) => {
  const s = (t ?? "").replace(/_/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : "—";
};

const columns: Column<PurchaseRow>[] = [
  { key: "vendor_name", header: "Vendor", sortable: true },
  {
    key: "vendor_type", header: "Type",
    render: (r) => (
      <span
        className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
        style={{ background: `${LAVENDER}18`, color: LAVENDER }}
      >
        {typeLabel(r.vendor_type)}
      </span>
    ),
  },
  { key: "entry_count",    header: "GRNs" },
  { key: "taxable_amount", header: "Taxable",     render: (r) => fmt(r.taxable_amount), sortable: true },
  { key: "cgst_amount",    header: "CGST",        render: (r) => fmt(r.cgst_amount) },
  { key: "sgst_amount",    header: "SGST",        render: (r) => fmt(r.sgst_amount) },
  { key: "igst_amount",    header: "IGST",        render: (r) => fmt(r.igst_amount) },
  { key: "total_amount",   header: "Total",       render: (r) => fmt(r.total_amount), sortable: true },
  { key: "paid_amount",    header: "Paid",        render: (r) => fmt(r.paid_amount) },
  { key: "debited_amount", header: "Debit notes", render: (r) => fmt(r.debited_amount) },
  {
    key: "outstanding", header: "Payable",
    render: (r) => (
      <span className="font-semibold tabular-nums" style={{ color: Number(r.outstanding) > 0 ? "#1D0DB0" : "#0049A7" }}>
        {fmt(r.outstanding)}
      </span>
    ),
  },
];

const csvColumns = [
  { key: "vendor_name", header: "Vendor" },
  { key: "vendor_type", header: "Type" },
  { key: "entry_count", header: "GRNs" },
  { key: "taxable_amount", header: "Taxable" },
  { key: "cgst_amount", header: "CGST" },
  { key: "sgst_amount", header: "SGST" },
  { key: "igst_amount", header: "IGST" },
  { key: "total_amount", header: "Total" },
  { key: "paid_amount", header: "Paid" },
  { key: "debited_amount", header: "Debit notes" },
  { key: "outstanding", header: "Payable" },
];

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border border-border rounded-xl shadow-lg px-3 py-2 text-xs">
      <p className="font-semibold mb-1 text-foreground truncate max-w-[180px]">{label}</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.color }}>
          {p.name}: ₹{Number(p.value).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
        </p>
      ))}
    </div>
  );
}

function SpendChart({ rows }: { rows: PurchaseRow[] }) {
  const top8 = [...rows]
    .sort((a, b) => Number(b.total_amount) - Number(a.total_amount))
    .slice(0, 8)
    .map((r) => ({
      name:    r.vendor_name.length > 16 ? r.vendor_name.slice(0, 15) + "…" : r.vendor_name,
      spend:   Number(r.total_amount),
      payable: Number(r.outstanding),
    }));
  return (
    <div className="bg-card border border-border rounded-2xl p-6">
      <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">SPEND BY VENDOR</p>
      <p className="text-sm font-medium mt-0.5 mb-4">Top {top8.length} vendor{top8.length !== 1 ? "s" : ""}: purchased vs payable</p>
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={top8} margin={{ top: 4, right: 8, left: 0, bottom: 0 }} barGap={4}>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.6)" vertical={false} />
          <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false}
            tickFormatter={(v) => `₹${v >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`} />
          <Tooltip content={<ChartTooltip />} />
          <Legend iconType="circle" iconSize={7}
            formatter={(v) => <span style={{ fontSize: 11, color: "#64748B" }}>{v}</span>} />
          <Bar dataKey="spend"   name="Spend"   fill={TEAL} radius={[4, 4, 0, 0]} maxBarSize={36} />
          <Bar dataKey="payable" name="Payable" fill={BLUE} radius={[4, 4, 0, 0]} maxBarSize={36} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function PurchaseSummaryPage() {
  return (
    <ReportPage<PurchaseRow>
      breadcrumb="REPORTS / PURCHASES"
      title="Purchase Report"
      description="Spend by vendor with GST, payments and debit notes. Draft and cancelled GRNs are left out."
      queryKey="report-purchases"
      endpoint="/reports/purchase-summary"
      accent={TEAL}
      columns={columns}
      csvColumns={csvColumns}
      totals={[
        { key: "total_amount", label: "Total purchased", format: fmt },
        { key: "paid_amount", label: "Paid", format: fmt },
        { key: "debited_amount", label: "Debit notes", format: fmt },
        { key: "outstanding", label: "Total payable", format: fmt },
      ]}
      extra={(rows) => <SpendChart rows={rows} />}
    />
  );
}
