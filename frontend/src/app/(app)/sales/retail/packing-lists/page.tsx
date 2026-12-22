"use client";
import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Receipt, Search } from "lucide-react";
import api from "@/lib/api";
import { BulkPdfButton } from "@/components/shared/bulk-pdf";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { InvoiceFromPacking } from "@/components/retail/invoice-from-packing";
import { Can } from "@/lib/permissions";
import { RETAIL_ACCENT, packingStatusLabel, rupees, type RetailPackingList } from "@/lib/retail";

const STATUSES = ["", "packed", "invoiced", "cancelled"];
const badge = (s: string) => ({ packed: "open", invoiced: "completed" }[s] ?? s);
const qty = (v: unknown) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

export default function RetailPackingListsPage() {
  const router = useRouter();
  const [status, setStatus] = useState("packed");
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [invoicing, setInvoicing] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["retail-packing-lists", status, search],
    queryFn: async () => (await api.get("/retail/packing-lists", { params: { status: status || undefined, search: search || undefined, page_size: 200 } })).data.data as RetailPackingList[],
  });
  const rows = data ?? [];
  const chosen = rows.filter((r) => picked.includes(r.id));
  const customers = new Set(chosen.map((r) => r.customer_id));
  const mixed = customers.size > 1;
  function toggle(r: RetailPackingList) {
    setPicked((p) => (p.includes(r.id) ? p.filter((x) => x !== r.id) : [...p, r.id]));
  }
  const columns: Column<Record<string, unknown>>[] = [
    {
      key: "pick", header: "", className: "w-8",
      render: (r) => r.status === "packed" ? (
        <input type="checkbox" aria-label={`Select ${r.packing_number as string}`} checked={picked.includes(r.id as string)}
          onClick={(e) => e.stopPropagation()} onChange={() => toggle(r as unknown as RetailPackingList)} className="h-4 w-4" />
      ) : null,
    },
    { key: "packing_number", header: "Packing #" },
    { key: "packing_date", header: "Date" },
    { key: "order_number", header: "Order" },
    { key: "customer_name", header: "Customer", render: (r) => <span>{r.customer_name as string}<span className="block text-[11px] text-muted-foreground">{r.customer_mobile as string}</span></span> },
    { key: "status", header: "Status", render: (r) => <StatusBadge status={badge(r.status as string)} label={packingStatusLabel(r.status as string)} /> },
    { key: "invoice_number", header: "Invoice", render: (r) => (r.invoice_number as string) || "—" },
    { key: "total_qty", header: "Pieces", className: "text-right", render: (r) => qty(r.total_qty) },
    { key: "value", header: "Value", className: "text-right", render: (r) => rupees(r.value as string, 0) },
  ];
  return (
    <div className="p-8 space-y-6">
      {invoicing && chosen.length > 0 && !mixed && <InvoiceFromPacking lists={chosen} onClose={() => setInvoicing(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETAIL</p>
          <h1 className="text-2xl font-bold tracking-tight">Retail Packing Lists</h1>
          <p className="text-sm text-muted-foreground mt-1">What&apos;s been packed against retail orders. Tick one customer&apos;s packed lists to invoice them together.</p>
        </div>
        <div className="flex items-center gap-2">
          <Can perm="retail.view"><BulkPdfButton kinds={["retail-packing-lists"]} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium border border-border hover:bg-muted" /></Can>
          <Can perm="retail.create">
            <button disabled={!chosen.length || mixed} onClick={() => setInvoicing(true)}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white disabled:opacity-40" style={{ background: RETAIL_ACCENT }}>
              <Receipt className="h-4 w-4" /> Make invoice{chosen.length ? ` (${chosen.length})` : ""}
            </button>
          </Can>
        </div>
      </div>
      {mixed && <p className="text-sm text-destructive">One invoice is for one customer — untick the lists for the other customer.</p>}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <input className="rounded-lg border border-input bg-background pl-8 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Packing #, order #, customer…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="flex flex-wrap items-center gap-1 p-1 bg-muted/50 rounded-xl">
          {STATUSES.map((s) => (
            <button key={s || "all"} onClick={() => { setStatus(s); setPicked([]); }}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${status === s ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
              {s ? packingStatusLabel(s) : "All"}
            </button>
          ))}
        </div>
        <Link href="/sales/retail/orders" className="text-sm underline text-muted-foreground">Pack from an order →</Link>
      </div>
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <DataTable columns={columns} data={rows as unknown as Record<string, unknown>[]} loading={isLoading}
          onRowClick={(r) => router.push(`/sales/retail/packing-lists/${r.id as string}`)} emptyMessage="No packing lists" />
      </div>
    </div>
  );
}
