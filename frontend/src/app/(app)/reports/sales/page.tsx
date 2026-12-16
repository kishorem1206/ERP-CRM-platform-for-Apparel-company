"use client";

import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  Legend, ResponsiveContainer,
} from "recharts";
import { Column } from "@/components/shared/data-table";
import { ReportPage } from "@/components/reports/report-page";
import { formatRupees } from "@/lib/format";

const INDIGO   = "#0049A7";
const LAVENDER = "#8174F5";

type SalesRow = Record<string, unknown> & {
  customer_name: string; customer_type: string; invoice_count: number;
  taxable_amount: string; cgst_amount: string; sgst_amount: string;
  igst_amount: string; total_amount: string; paid_amount: string;
  credited_amount: string; outstanding: string;
};

const fmt = (v: unknown) => formatRupees(Number(v ?? 0));
const typeLabel = (t: string) => {
  const s = (t ?? "").replace(/_/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : "—";
};

const columns: Column<SalesRow>[] = [
  { key: "customer_name", header: "Customer", sortable: true },
  {
    key: "customer_type", header: "Type",
    render: (r) => (
      <span
        className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
        style={{ background: `${INDIGO}18`, color: INDIGO }}
      >
        {typeLabel(r.customer_type)}
      </span>
    ),
  },
  { key: "invoice_count",   header: "Invoices" },
  { key: "taxable_amount",  header: "Taxable",      render: (r) => fmt(r.taxable_amount), sortable: true },
  { key: "cgst_amount",     header: "CGST",         render: (r) => fmt(r.cgst_amount) },
  { key: "sgst_amount",     header: "SGST",         render: (r) => fmt(r.sgst_amount) },
  { key: "igst_amount",     header: "IGST",         render: (r) => fmt(r.igst_amount) },
  { key: "total_amount",    header: "Total",        render: (r) => fmt(r.total_amount), sortable: true },
  { key: "paid_amount",     header: "Paid",         render: (r) => fmt(r.paid_amount) },
  { key: "credited_amount", header: "Credit notes", render: (r) => fmt(r.credited_amount) },
  {
    key: "outstanding", header: "Outstanding",
    render: (r) => (
      <span className="font-semibold tabular-nums" style={{ color: Number(r.outstanding) > 0 ? "#1D0DB0" : "#0049A7" }}>
        {fmt(r.outstanding)}
      </span>
    ),
  },
];

const csvColumns = [
  { key: "customer_name", header: "Customer" }, { key: "customer_type", header: "Type" },
  { key: "invoice_count", header: "Invoices" }, { key: "taxable_amount", header: "Taxable" },
  { key: "cgst_amount", header: "CGST" }, { key: "sgst_amount", header: "SGST" }, { key: "igst_amount", header: "IGST" },
  { key: "total_amount", header: "Total" }, { key: "paid_amount", header: "Paid" },
  { key: "credited_amount", header: "Credit notes" }, { key: "outstanding", header: "Outstanding" },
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

function RevenueChart({ rows }: { rows: SalesRow[] }) {
  const top8 = [...rows]
    .sort((a, b) => Number(b.total_amount) - Number(a.total_amount))
    .slice(0, 8)
    .map((r) => ({
      name:        r.customer_name.length > 16 ? r.customer_name.slice(0, 15) + "…" : r.customer_name,
      revenue:     Number(r.total_amount),
      outstanding: Number(r.outstanding),
    }));
  return (
    <div className="bg-card border border-border rounded-2xl p-6">
      <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">REVENUE BY CUSTOMER</p>
      <p className="text-sm font-medium mt-0.5 mb-4">Top {top8.length} customer{top8.length !== 1 ? "s" : ""}: invoiced vs outstanding</p>
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={top8} margin={{ top: 4, right: 8, left: 0, bottom: 0 }} barGap={4}>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.6)" vertical={false} />
          <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false}
            tickFormatter={(v) => `₹${v >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`} />
          <Tooltip content={<ChartTooltip />} />
          <Legend iconType="circle" iconSize={7}
            formatter={(v) => <span style={{ fontSize: 11, color: "#64748B" }}>{v}</span>} />
          <Bar dataKey="revenue"     name="Revenue"     fill={INDIGO}   radius={[4, 4, 0, 0]} maxBarSize={36} />
          <Bar dataKey="outstanding" name="Outstanding" fill={LAVENDER} radius={[4, 4, 0, 0]} maxBarSize={36} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function SalesSummaryPage() {
  return (
    <ReportPage<SalesRow>
      breadcrumb="REPORTS / SALES"
      title="Sales Report"
      description="Invoiced value by customer with GST, payments and credit notes. Cancelled invoices are left out."
      queryKey="report-sales"
      endpoint="/reports/sales-summary"
      accent={INDIGO}
      columns={columns}
      csvColumns={csvColumns}
      totals={[
        { key: "total_amount", label: "Total invoiced", format: fmt },
        { key: "paid_amount", label: "Received", format: fmt },
        { key: "credited_amount", label: "Credit notes", format: fmt },
        { key: "outstanding", label: "Outstanding", format: fmt },
      ]}
      extra={(rows) => <RevenueChart rows={rows} />}
    />
  );
}
