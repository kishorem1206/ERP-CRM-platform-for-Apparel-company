"use client";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatIndianFull } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { styleLabel } from "@/lib/style-label";

const INDIGO = "#0049A7";

interface DashboardRow {
  lot_id: string;
  lot_number: string;
  style_name: string | null;
  style_code?: string | null;
  customer_name: string | null;
  status: string;
  planned_qty: number;
  produced_qty: number;
  pending_qty: number;
  rejected_qty: number;
  rework_qty: number;
  yield_pct: string | null;
  material_shortage_lines: number;
  cost_planned: string;
  cost_actual: string;
  cost_variance_amount: string | null;
  dispatched_qty: string;
  returned_qty: string;
  undispatched_qty: string;
}
interface DashboardTotals {
  lots: number;
  planned_qty: number;
  produced_qty: number;
  pending_qty: number;
  rejected_qty: number;
  rework_qty: number;
  material_shortage_lines: number;
  cost_planned: string;
  cost_actual: string;
  cost_variance_amount: string;
  dispatched_qty: string;
  returned_qty: string;
}
interface DashboardData {
  rows: DashboardRow[];
  totals: DashboardTotals;
  lots_by_status: Record<string, number>;
}

function StatCard({ label, value, accent }: { label: string; value: string | number; accent?: string }) {
  return (
    <div className="rounded-xl border border-border px-4 py-3">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-lg font-semibold tabular-nums mt-0.5" style={accent ? { color: accent } : undefined}>{value}</p>
    </div>
  );
}

const STATUS_LABEL: Record<string, string> = {
  cutting: "Cutting", checking: "Checking", packing: "Packing", completed: "Completed", cancelled: "Cancelled",
};

const num = (v: unknown) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 });

const columns: Column<Record<string, unknown>>[] = [
  { key: "lot_number", header: "Lot #", sortable: true },
  { key: "style_name", header: "Style", sortable: true, render: (r) => styleLabel(r.style_name as string | null, r.style_code as string | null) },
  { key: "customer_name", header: "Customer", sortable: true, render: (r) => (r.customer_name as string) || "—" },
  { key: "status", header: "Status", sortable: true, render: (r) => STATUS_LABEL[r.status as string] ?? (r.status as string) },
  { key: "planned_qty", header: "Planned", sortable: true, className: "text-right", render: (r) => num(r.planned_qty) },
  { key: "produced_qty", header: "Produced", sortable: true, className: "text-right", render: (r) => num(r.produced_qty) },
  { key: "pending_qty", header: "Pending", sortable: true, className: "text-right", render: (r) => num(r.pending_qty) },
  {
    key: "rejected_qty", header: "Rejected", sortable: true, className: "text-right",
    render: (r) => <span style={Number(r.rejected_qty) > 0 ? { color: "#1D0DB0", fontWeight: 600 } : undefined}>{num(r.rejected_qty)}</span>,
  },
  { key: "rework_qty", header: "Rework", sortable: true, className: "text-right", render: (r) => num(r.rework_qty) },
  {
    key: "material_shortage_lines", header: "Shortages", sortable: true, className: "text-right",
    render: (r) => (Number(r.material_shortage_lines) > 0
      ? <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#1D0DB018", color: "#1D0DB0" }}>{String(r.material_shortage_lines)}</span>
      : "—"),
  },
  {
    key: "cost_variance_amount", header: "Cost Variance", sortable: true, className: "text-right",
    render: (r) => {
      if (r.cost_variance_amount == null) return <span className="text-muted-foreground" title="No actual cost recorded yet">—</span>;
      const v = Number(r.cost_variance_amount);
      return <span style={{ color: v < 0 ? "#1D0DB0" : "#0F78FF" }} title={v < 0 ? "Over plan" : "Under plan"}>{v < 0 ? "−" : ""}{formatIndianFull(Math.abs(v))}</span>;
    },
  },
  { key: "dispatched_qty", header: "Dispatched", sortable: true, className: "text-right", render: (r) => num(r.dispatched_qty) },
  { key: "returned_qty", header: "Returned", sortable: true, className: "text-right", render: (r) => num(r.returned_qty) },
];

export default function ProductionDashboardPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["production-dashboard"],
    queryFn: async () => (await api.get("/production/dashboard")).data.data as DashboardData,
  });

  const totals = data?.totals;
  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    const all = data?.rows ?? [];
    if (!q) return all;
    return all.filter((r) => [r.lot_number, r.style_name, r.style_code, r.customer_name, STATUS_LABEL[r.status] ?? r.status]
      .some((v) => (v ?? "").toString().toLowerCase().includes(q)));
  }, [data, search]);
  const money = (v: string | undefined) => (v == null ? "—" : formatIndianFull(Number(v)));
  const variance = totals ? Number(totals.cost_variance_amount) : 0;

  return (
    <div className="p-8 space-y-8">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / DASHBOARD</p>
        <h1 className="text-2xl font-bold tracking-tight">Production Progress Dashboard</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Size/colour-wise pending quantities, material shortages, process-wise rejection &amp; rework, cost variance,
          and dispatch reconciliation — across every non-cancelled lot.
        </p>
      </div>

      {data && (
        <div className="flex items-center gap-2 flex-wrap">
          {Object.entries(data.lots_by_status).map(([status, count]) => (
            <span key={status} className="text-xs px-3 py-1.5 rounded-xl border border-border font-semibold">
              {STATUS_LABEL[status] ?? status}: <span className="tabular-nums">{count}</span>
            </span>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
        <StatCard label="Lots (not cancelled)" value={totals?.lots ?? "—"} />
        <StatCard label="Planned Qty" value={totals?.planned_qty.toLocaleString("en-IN") ?? "—"} />
        <StatCard label="Produced Qty" value={totals?.produced_qty.toLocaleString("en-IN") ?? "—"} />
        <StatCard label="Pending Qty" value={totals?.pending_qty.toLocaleString("en-IN") ?? "—"} />
        <StatCard label="Rejected" value={totals?.rejected_qty.toLocaleString("en-IN") ?? "—"} accent={totals && totals.rejected_qty > 0 ? "#1D0DB0" : undefined} />
        <StatCard label="Rework" value={totals?.rework_qty.toLocaleString("en-IN") ?? "—"} />
        <StatCard label="Material Shortage Lines" value={totals?.material_shortage_lines ?? "—"} accent={totals && totals.material_shortage_lines > 0 ? "#1D0DB0" : undefined} />
        <StatCard label="Cost Planned" value={money(totals?.cost_planned)} />
        <StatCard label="Cost Actual" value={money(totals?.cost_actual)} />
        <StatCard
          label="Cost Variance (costed lots)"
          value={totals ? `${variance < 0 ? "−" : ""}${formatIndianFull(Math.abs(variance))}` : "—"}
          accent={totals && variance < 0 ? "#1D0DB0" : "#0F78FF"}
        />
        <StatCard label="Dispatched" value={totals ? Number(totals.dispatched_qty).toLocaleString("en-IN") : "—"} />
        <StatCard label="Returned" value={totals ? Number(totals.returned_qty).toLocaleString("en-IN") : "—"} />
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">LOT-WISE BREAKDOWN</p>
            <p className="text-sm font-medium mt-0.5">{data?.rows.length ?? 0} lot{(data?.rows.length ?? 0) !== 1 ? "s" : ""}</p>
          </div>
          <input
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search lot, style, customer, status"
            aria-label="Search lots"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={rows as unknown as Record<string, unknown>[]}
            loading={isLoading}
            error={isError ? parseApiError(error, "Could not load the production dashboard.") : null}
            onRetry={() => refetch()}
            rowKey={(row) => row.lot_id as string}
            onRowClick={(row) => router.push(`/production/lots/${row.lot_id as string}`)}
            emptyMessage={search.trim() ? `No lots match "${search.trim()}".` : "No production lots yet (cancelled lots aren't shown)."}
          />
        </div>
      </div>
    </div>
  );
}
