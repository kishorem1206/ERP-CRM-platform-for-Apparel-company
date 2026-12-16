"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { DataTable, Column } from "@/components/shared/data-table";
import { formatDate, formatIndianFull } from "@/lib/format";

type ProductionOutput = Record<string, unknown> & {
  id: string;
  output_number: string;
  lot_number: string | null;
  product_name: string | null;
  product_code: string | null;
  sku: string | null;
  warehouse_name: string | null;
  output_date: string;
  quantity: string;
  rejected_qty: string | null;
  unit_abbreviation: string | null;
  unit_cost: string;
  total_cost: string;
};

const qtyText = (v: string | null, unit: string | null) =>
  `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 })} ${unit ?? ""}`.trim();

const columns: Column<ProductionOutput>[] = [
  { key: "output_number", header: "Output No.", sortable: true },
  { key: "lot_number", header: "Lot No.", sortable: true, render: (row) => row.lot_number ?? "—" },
  {
    key: "product_name", header: "Product / SKU", sortable: true,
    render: (row) => (
      <div>
        <p>{row.product_name ?? "—"}</p>
        {(row.sku || row.product_code) && <p className="text-[11px] font-mono text-muted-foreground">{row.sku || row.product_code}</p>}
      </div>
    ),
  },
  { key: "warehouse_name", header: "Warehouse", sortable: true, render: (row) => row.warehouse_name ?? "—" },
  { key: "output_date", header: "Date", sortable: true, render: (row) => formatDate(row.output_date) },
  { key: "quantity", header: "Qty", sortable: true, render: (row) => qtyText(row.quantity, row.unit_abbreviation) },
  {
    key: "rejected_qty",
    header: "Rejected",
    sortable: true,
    render: (row) =>
      row.rejected_qty && Number(row.rejected_qty) > 0 ? (
        <span className="font-semibold" style={{ color: "#B45309" }}>{qtyText(row.rejected_qty, row.unit_abbreviation)}</span>
      ) : (
        <span className="text-muted-foreground">—</span>
      ),
  },
  {
    key: "total_cost",
    header: "Total Cost",
    sortable: true,
    render: (row) => formatIndianFull(Number(row.total_cost)),
  },
];

/** Every output, 200 at a time (the API pages its results). */
async function fetchAllOutputs(): Promise<ProductionOutput[]> {
  const rows: ProductionOutput[] = [];
  for (let page = 1; page <= 100; page++) {
    const res = await api.get("/production/outputs", { params: { page, page_size: 200 } });
    const batch = (res.data.data ?? []) as ProductionOutput[];
    rows.push(...batch);
    const total = res.data.meta?.total ?? rows.length;
    if (rows.length >= total || batch.length === 0) break;
  }
  return rows;
}

export default function ProductionOutputsPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["production-outputs"],
    queryFn: fetchAllOutputs,
  });
  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return data ?? [];
    return (data ?? []).filter((o) => [o.output_number, o.lot_number, o.product_name, o.sku, o.product_code, o.warehouse_name]
      .some((v) => (v ?? "").toString().toLowerCase().includes(q)));
  }, [data, search]);
  const emptyMessage = search.trim() ? `No outputs match "${search.trim()}".` : "No production output recorded yet.";

  return (
    <div className="p-8 space-y-8">
      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / OUTPUT</p>
          <h1 className="text-2xl font-bold tracking-tight">Production Output</h1>
          <p className="text-sm text-muted-foreground mt-1">Finished goods each lot produced, by SKU. Output is recorded from the lot page.</p>
        </div>
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">OUTPUT RECORDS</p>
            <p className="text-sm font-medium mt-0.5">
              All recorded production outputs
              {data && <span className="text-muted-foreground font-normal"> · {data.length} {data.length === 1 ? "output" : "outputs"}</span>}
            </p>
          </div>
          <input
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search output no., lot, product, SKU"
            aria-label="Search outputs"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <DataTable
          columns={columns}
          data={rows}
          loading={isLoading}
          error={isError ? parseApiError(error, "Could not load production output.") : null}
          onRetry={() => refetch()}
          emptyMessage={emptyMessage}
          rowKey={(row) => row.id}
          onRowClick={(row) => router.push(`/production/outputs/${row.id}`)}
        />
      </div>
    </div>
  );
}
