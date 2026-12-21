"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { fetchAll } from "@/components/sales/sales-lines";
import type { Proforma } from "@/components/sales/proformas";

type Row = { [K in keyof Proforma]: Proforma[K] } & { po: string };

const columns: Column<Row>[] = [
  { key: "proforma_number", header: "Proforma #", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (r) => r.customer_name || "—" },
  { key: "po", header: "Order form", sortable: true },
  { key: "proforma_date", header: "Date", sortable: true, render: (r) => formatDate(r.proforma_date) },
  { key: "valid_until", header: "Valid until", render: (r) => (r.valid_until ? formatDate(r.valid_until) : "—") },
  { key: "total_amount", header: "Total", className: "text-right", render: (r) => formatRupees(r.total_amount) },
  { key: "advance_requested", header: "Advance asked", className: "text-right", render: (r) => (r.advance_requested ? formatRupees(r.advance_requested) : "—") },
  { key: "received_here", header: "Received", className: "text-right", render: (r) => formatRupees(r.received_here) },
  { key: "status", header: "Status", render: (r) => (r.status === "cancelled" ? <span className="text-destructive">Cancelled</span> : "Issued") },
];

const STATUS_OPTIONS = [{ value: "issued", label: "Issued" }, { value: "cancelled", label: "Cancelled" }];

export default function ProformasPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["proformas", "all"],
    queryFn: () => fetchAll<Proforma>("/sales/proformas"),
  });
  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((p) => !status || p.status === status)
      .map((p) => ({ ...p, po: p.customer_po_number || p.order_number || "—" }))
      .filter((p) => !s || [p.proforma_number, p.customer_name, p.po, p.order_number].some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [data, search, status]);
  return (
    <div className="p-8 space-y-8">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / PROFORMAS</p>
        <h1 className="text-2xl font-bold tracking-tight">Proforma Invoices</h1>
        <p className="text-sm text-muted-foreground mt-1">Estimates sent after an order form to collect an advance. Create one from the order form.</p>
      </div>
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <p className="text-sm font-medium">{rows.length} proforma{rows.length !== 1 ? "s" : ""}</p>
          <div className="flex gap-2 items-center flex-wrap">
            <div className="w-40" aria-label="Status filter">
              <SearchableSelect value={status} onChange={setStatus} options={STATUS_OPTIONS} placeholder="All statuses" clearable />
            </div>
            <input type="search" aria-label="Search proformas" value={search} onChange={(e) => setSearch(e.target.value)}
              placeholder="Search proforma, customer, order form"
              className="w-72 rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </div>
        </div>
        <div className="p-6">
          <DataTable columns={columns} data={rows} loading={isLoading} rowKey={(r) => r.id}
            onRowClick={(r) => router.push(`/sales/proformas/${r.id}`)}
            emptyMessage={search.trim() || status ? "No proformas match." : "No proformas yet. Open an order form and use Create proforma."}
            error={isError ? parseApiError(error, "The proformas could not be loaded.") : null}
            onRetry={() => refetch()} />
        </div>
      </div>
    </div>
  );
}
