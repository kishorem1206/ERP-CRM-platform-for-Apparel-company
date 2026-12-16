"use client";

import Link from "next/link";
import {
  BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from "recharts";
import { Column } from "@/components/shared/data-table";
import { ReportPage } from "@/components/reports/report-page";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { usePermissions } from "@/lib/permissions";
import { KIND_LABELS, type ProductKind } from "@/lib/product-kinds";
import { formatDate } from "@/lib/format";

const AMBER = "#A096F7";

const BUCKET_ORDER = ["0-30 days", "31-60 days", "61-90 days", "90+ days"];

const BUCKET_HEX: Record<string, string> = {
  "0-30 days":  "#0F78FF",
  "31-60 days": AMBER,
  "61-90 days": "#A096F7",
  "90+ days":   "#1D0DB0",
};

const INR = (v: number) =>
  `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

function AgeBucket({ bucket }: { bucket: string }) {
  const color = BUCKET_HEX[bucket] ?? "#94A3B8";
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {bucket}
    </span>
  );
}

type AgingRow = Record<string, unknown> & {
  product_name: string;
  sku: string;
  product_type: string;
  warehouse_name: string;
  unit_symbol: string;
  lot_id: string | null;
  lot_number: string | null;
  balance: string;
  stock_value: string | null;
  oldest_receipt_date: string | null;
  age_days: number | null;
  age_bucket: string;
};

function ChartTooltip({
  active, payload, label,
}: {
  active?: boolean;
  payload?: { name: string; value: number; payload: { color?: string } }[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border border-border rounded-lg shadow-lg px-3 py-2 text-xs">
      {label && <p className="font-semibold mb-1 text-foreground">{label}</p>}
      {payload.map((p, i) => (
        <p key={i} style={{ color: p.payload?.color ?? "hsl(var(--foreground))" }}>
          {p.name}: {INR(p.value)}
        </p>
      ))}
    </div>
  );
}

const baseColumns: Column<AgingRow>[] = [
  { key: "warehouse_name", header: "Warehouse", sortable: true },
  { key: "product_name",   header: "Product", sortable: true },
  { key: "sku",            header: "SKU" },
  { key: "product_type",   header: "Type", render: (r) => KIND_LABELS[r.product_type as ProductKind] ?? r.product_type },
  {
    key: "lot_number", header: "Batch",
    render: (r) => (r.lot_id && r.lot_number
      ? <Link href={`/inventory/lots/${r.lot_id}`} className="font-medium text-primary hover:underline">{r.lot_number}</Link>
      : "—"),
  },
  {
    key: "balance", header: "On hand", sortable: true,
    render: (r) => `${Number(r.balance).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${r.unit_symbol}`,
  },
];
const valueColumn: Column<AgingRow> = {
  key: "stock_value", header: "Value", sortable: true,
  render: (r) => (r.stock_value != null ? INR(Number(r.stock_value)) : "—"),
};
const ageColumns: Column<AgingRow>[] = [
  { key: "oldest_receipt_date", header: "First received", render: (r) => (r.oldest_receipt_date ? formatDate(r.oldest_receipt_date) : "—") },
  { key: "age_days", header: "Age (days)", sortable: true, render: (r) => (r.age_days ?? "—") as string },
  { key: "age_bucket", header: "Age bucket", render: (r) => <AgeBucket bucket={r.age_bucket} /> },
];

function AgeingSummary({ rows, showValue }: { rows: AgingRow[]; showValue: boolean }) {
  const agg: Record<string, { count: number; value: number }> = {};
  for (const b of BUCKET_ORDER) agg[b] = { count: 0, value: 0 };
  for (const r of rows) {
    if (!agg[r.age_bucket]) agg[r.age_bucket] = { count: 0, value: 0 };
    agg[r.age_bucket].count += 1;
    agg[r.age_bucket].value += Number(r.stock_value ?? 0);
  }
  const barData = BUCKET_ORDER.map((b) => ({ bucket: b, value: agg[b].value, count: agg[b].count, color: BUCKET_HEX[b] }));
  const pieData = barData.filter((d) => d.value > 0);
  const totalValue = barData.reduce((sum, d) => sum + d.value, 0);

  return (
    <div className="space-y-6">
      <div data-testid="ageing-buckets" className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {BUCKET_ORDER.map((b) => (
          <div key={b} className="bg-card border border-border rounded-2xl p-6 text-center">
            <AgeBucket bucket={b} />
            <p className="text-2xl font-bold tabular-nums mt-3">{agg[b].count}</p>
            <p className="text-xs text-muted-foreground mt-0.5">batch{agg[b].count !== 1 ? "es" : ""}</p>
            {showValue && (
              <p className="text-sm font-semibold tabular-nums mt-2" style={{ color: BUCKET_HEX[b] }}>{INR(agg[b].value)}</p>
            )}
          </div>
        ))}
      </div>

      {showValue && totalValue > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
          <div className="lg:col-span-3 bg-card border border-border rounded-2xl p-6">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">VALUE BY AGE</p>
            <p className="text-sm font-medium mt-0.5 mb-4">Stock value at risk, by ageing bucket</p>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={barData} margin={{ left: 8, right: 8 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))" />
                <XAxis dataKey="bucket" tick={{ fontSize: 12 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => `₹${(v / 1000).toFixed(0)}k`} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "hsl(var(--muted))", opacity: 0.4 }} />
                <Bar dataKey="value" name="Stock Value" radius={[8, 8, 0, 0]}>
                  {barData.map((d) => <Cell key={d.bucket} fill={d.color} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="lg:col-span-2 bg-card border border-border rounded-2xl p-6">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">VALUE SHARE</p>
            <p className="text-sm font-medium mt-0.5 mb-4">% of the stock value shown</p>
            <ResponsiveContainer width="100%" height={200}>
              <PieChart>
                <Pie data={pieData} dataKey="value" nameKey="bucket" innerRadius={55} outerRadius={80} paddingAngle={pieData.length > 1 ? 3 : 0}>
                  {pieData.map((d) => <Cell key={d.bucket} fill={d.color} />)}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="mt-2 space-y-2">
              {barData.map((d) => (
                <div key={d.bucket} className="flex items-center gap-2 text-xs">
                  <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: d.color }} />
                  <span className="text-muted-foreground flex-1">{d.bucket}</span>
                  <span className="font-semibold tabular-nums">{Math.round((d.value / totalValue) * 100)}%</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function StockAgeingPage() {
  const warehouses = useWarehouseOptions();
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  return (
    <ReportPage<AgingRow>
      breadcrumb="REPORTS / INVENTORY"
      title="Stock Ageing"
      description="Stock on hand by SKU and batch, aged from the day each batch was first received. Find slow-moving and stale stock."
      queryKey="report-stock-ageing"
      endpoint="/reports/stock-ageing"
      dateRange={false}
      filters={[
        { key: "warehouse_id", label: "Warehouse", options: warehouses, width: "200px" },
        { key: "bucket", label: "Age", options: BUCKET_ORDER.map((b) => ({ value: b, label: b })) },
      ]}
      columns={showValue ? [...baseColumns, valueColumn, ...ageColumns] : [...baseColumns, ...ageColumns]}
      csvColumns={[
        { key: "warehouse_name", header: "Warehouse" }, { key: "product_name", header: "Product" },
        { key: "sku", header: "SKU" }, { key: "product_type", header: "Type" }, { key: "lot_number", header: "Batch" },
        { key: "balance", header: "On hand" }, { key: "unit_symbol", header: "Unit" },
        ...(showValue ? [{ key: "stock_value", header: "Value" }] : []),
        { key: "oldest_receipt_date", header: "First received" }, { key: "age_days", header: "Age (days)" },
        { key: "age_bucket", header: "Age bucket" },
      ]}
      totals={showValue ? [{ key: "stock_value", label: "STOCK VALUE", format: (v) => `₹${v.toLocaleString("en-IN", { minimumFractionDigits: 2 })}` }] : []}
      extra={(rows) => <AgeingSummary rows={rows} showValue={showValue} />}
    />
  );
}
