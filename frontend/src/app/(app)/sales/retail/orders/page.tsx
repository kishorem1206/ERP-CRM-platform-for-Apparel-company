"use client";
import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import api from "@/lib/api";
import { BulkPdfButton } from "@/components/shared/bulk-pdf";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { Can } from "@/lib/permissions";
import { RETAIL_ACCENT, orderStatusLabel, rupees } from "@/lib/retail";

const STATUSES = ["", "open", "partial", "completed", "cancelled"];
const badge = (s: string) => s;
const qty = (v: unknown) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

const columns: Column<Record<string, unknown>>[] = [
  { key: "order_number", header: "Order #" },
  { key: "order_date", header: "Date" },
  { key: "customer_name", header: "Customer", render: (r) => <span>{r.customer_name as string}<span className="block text-[11px] text-muted-foreground">{r.customer_mobile as string}</span></span> },
  { key: "due_date", header: "Due", render: (r) => (r.due_date as string) || "—" },
  { key: "status", header: "Status", render: (r) => <StatusBadge status={badge(r.status as string)} label={orderStatusLabel(r.status as string)} /> },
  { key: "packed_qty", header: "Packed", className: "text-right", render: (r) => `${qty(r.packed_qty)} / ${qty(r.total_qty)}` },
  { key: "advance_available", header: "Advance held", className: "text-right", render: (r) => Number(r.advance_available) > 0 ? rupees(r.advance_available as string, 0) : "—" },
  { key: "total_amount", header: "Total", className: "text-right", render: (r) => rupees(r.total_amount as string, 0) },
];

export default function RetailOrdersPage() {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const { data, isLoading } = useQuery({
    queryKey: ["retail-orders", status, search],
    queryFn: async () => (await api.get("/retail/orders", { params: { status: status || undefined, search: search || undefined, page_size: 100 } })).data,
  });
  return (
    <div className="p-8 space-y-6">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETAIL</p>
          <h1 className="text-2xl font-bold tracking-tight">Retail Orders</h1>
          <p className="text-sm text-muted-foreground mt-1">Orders packed and delivered later — pack them, then invoice the packing lists. MRP prices include GST.</p>
        </div>
        <div className="flex items-center gap-2">
          <Can perm="retail.view"><BulkPdfButton kinds={["retail-orders"]} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium border border-border hover:bg-muted" /></Can>
          <Can perm="retail.create">
            <Link href="/sales/retail/orders/create" className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white" style={{ background: RETAIL_ACCENT }}>
              <Plus className="h-4 w-4" /> New order
            </Link>
          </Can>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <input className="rounded-lg border border-input bg-background pl-8 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Order #, customer or mobile…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="flex flex-wrap items-center gap-1 p-1 bg-muted/50 rounded-xl">
          {STATUSES.map((s) => (
            <button key={s || "all"} onClick={() => setStatus(s)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${status === s ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
              {s ? orderStatusLabel(s) : "All"}
            </button>
          ))}
        </div>
      </div>
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <DataTable columns={columns} data={(data?.data ?? []) as Record<string, unknown>[]} loading={isLoading}
          onRowClick={(r) => router.push(`/sales/retail/orders/${r.id as string}`)} emptyMessage="No retail orders yet" />
      </div>
    </div>
  );
}
