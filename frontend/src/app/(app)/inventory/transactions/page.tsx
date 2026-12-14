"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { DataTable, Column } from "@/components/shared/data-table";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { fmtDate } from "@/components/documents/pdf-document-page";
import { useProductOptions, useWarehouseOptions } from "@/components/reports/filter-sources";

const INDIGO = "#0049A7";
const TEAL = "#8174F5";
const PAGE_SIZE = 50;

type Transaction = Record<string, unknown> & {
  id: string;
  transaction_type: string;
  reference_type: string | null;
  reference_number: string | null;
  reference_link: string | null;
  product_id: string;
  product_name: string | null;
  sku: string | null;
  warehouse_name: string | null;
  quantity: string;
  unit_name: string | null;
  unit_cost: string | null;
  total_cost: string | null;
  direction: number;
  transaction_date: string;
  notes: string | null;
  created_by_name: string | null;
};

// Every kind of movement gets a tab; kinds not listed here still get one
// (from the company's own data), named from their code.
const TYPE_LABEL: Record<string, string> = {
  stock_in: "Stock In",
  stock_out: "Stock Out",
  transfer_in: "Transfer In",
  transfer_out: "Transfer Out",
  adjustment: "Adjustment",
  batch_split: "Batch Split",
  receipt: "Receipt",
};
const BASE_TYPES = ["stock_in", "stock_out", "transfer_in", "transfer_out", "adjustment"];

const REFERENCE_LABEL: Record<string, string> = {
  manual: "Manual entry",
  adjustment: "Adjustment",
  purchase_entry: "GRN",
  delivery: "Delivery",
  sales_return: "Sales return",
  lot: "Material lot",
  fabric_dyeing: "Dyeing",
  fabric_production: "Fabric production",
  fabric_production_return: "Fabric production return",
  material_issue: "Material issue",
  mis_return: "Material return",
  production_output: "Production output",
  retail_invoice: "Retail bill",
  retail_invoice_cancel: "Retail bill cancelled",
  retail_return: "Retail return",
  transfer: "Transfer",
  batch_split: "Batch split",
  opening_balance: "Opening balance",
  demo_seed: "Demo data",
};

const titleCase = (code: string) => code.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
const typeLabel = (t: string) => TYPE_LABEL[t] ?? titleCase(t);
const refLabel = (t: string | null) => (t ? REFERENCE_LABEL[t] ?? titleCase(t) : "—");
const qtyText = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const rupees = (v: string | null) =>
  v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function TransactionsPage() {
  const { can } = usePermissions();
  const canSeeValue = can("inventory.value");
  const [typeFilter, setTypeFilter] = useState("all");
  const [productId, setProductId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const productOptions = useProductOptions();
  const warehouseOptions = useWarehouseOptions();

  // Search as you type, without a request per key.
  useEffect(() => {
    const t = setTimeout(() => setSearch(searchText.trim()), 300);
    return () => clearTimeout(t);
  }, [searchText]);
  // Any filter change starts again from the first page.
  useEffect(() => setPage(1), [typeFilter, productId, warehouseId, fromDate, toDate, search]);

  const { data: kinds } = useQuery({
    queryKey: ["inventory-transaction-types"],
    queryFn: async () => (await api.get("/inventory/transaction-types")).data.data as string[],
  });
  const tabs = ["all", ...BASE_TYPES, ...(kinds ?? []).filter((k) => !BASE_TYPES.includes(k))];

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["inventory-transactions", typeFilter, productId, warehouseId, fromDate, toDate, search, page],
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const params: Record<string, string | number> = { page, page_size: PAGE_SIZE };
      if (typeFilter !== "all") params.transaction_type = typeFilter;
      if (productId) params.product_id = productId;
      if (warehouseId) params.warehouse_id = warehouseId;
      if (fromDate) params.from_date = fromDate;
      if (toDate) params.to_date = toDate;
      if (search) params.q = search;
      const res = await api.get("/inventory/transactions", { params });
      return { rows: (res.data.data ?? []) as Transaction[], total: Number(res.data.meta?.total ?? 0) };
    },
  });
  const rows = data?.rows ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const first = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const last = Math.min(page * PAGE_SIZE, total);
  const filtered = typeFilter !== "all" || productId || warehouseId || fromDate || toDate || search;

  const columns: Column<Transaction>[] = [
    { key: "transaction_date", header: "Date", render: (r) => <span className="whitespace-nowrap">{fmtDate(r.transaction_date)}</span> },
    {
      key: "transaction_type",
      header: "Type",
      render: (r) => (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
          style={{ background: `${TEAL}18`, color: TEAL }}>
          {typeLabel(r.transaction_type)}
        </span>
      ),
    },
    {
      key: "reference_type",
      header: "Reference",
      render: (r) => (
        <span className="whitespace-nowrap">
          <span className="text-muted-foreground">{refLabel(r.reference_type)}</span>
          {r.reference_number && (
            r.reference_link ? (
              <Link href={r.reference_link} onClick={(e) => e.stopPropagation()}
                className="ml-1 font-medium hover:underline" style={{ color: INDIGO }}>
                {r.reference_number}
              </Link>
            ) : (
              <span className="ml-1 font-medium">{r.reference_number}</span>
            )
          )}
        </span>
      ),
    },
    {
      key: "product_name",
      header: "Product",
      render: (r) => (
        <span>
          {r.product_name ?? "—"}
          {r.sku && <span className="text-muted-foreground"> ({r.sku})</span>}
        </span>
      ),
    },
    { key: "warehouse_name", header: "Warehouse", render: (r) => r.warehouse_name ?? "—" },
    {
      key: "quantity",
      header: "Qty",
      className: "text-right",
      render: (r) => (
        <span className={`font-semibold tabular-nums whitespace-nowrap ${r.direction === 1 ? "text-[#0F78FF]" : "text-[#1D0DB0]"}`}>
          {r.direction === 1 ? "+" : "−"}{qtyText(r.quantity)}{r.unit_name ? ` ${r.unit_name}` : ""}
        </span>
      ),
    },
    // Values only for users allowed to see them; others don't get two empty columns.
    ...(canSeeValue
      ? [
          { key: "unit_cost", header: "Unit Cost", className: "text-right", render: (r: Transaction) => rupees(r.unit_cost) },
          { key: "total_cost", header: "Total", className: "text-right", render: (r: Transaction) => rupees(r.total_cost) },
        ]
      : []),
    { key: "created_by_name", header: "By", render: (r) => r.created_by_name ?? "—" },
    { key: "notes", header: "Notes", render: (r) => r.notes ?? "" },
  ];

  const clearAll = () => {
    setTypeFilter("all"); setProductId(""); setWarehouseId(""); setFromDate(""); setToDate(""); setSearchText(""); setSearch("");
  };

  return (
    <div className="p-4 sm:p-8 space-y-6">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            INVENTORY / TRANSACTIONS
          </p>
          <h1 className="text-2xl font-bold tracking-tight">Stock Transactions</h1>
          <p className="text-sm text-muted-foreground mt-1">Every inbound and outbound stock movement.</p>
        </div>
      </div>

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {tabs.map((t) => (
          <button
            key={t}
            onClick={() => setTypeFilter(t)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              typeFilter === t ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t === "all" ? "All" : typeLabel(t)}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <SearchableSelect clearable options={productOptions} value={productId} onChange={setProductId}
          placeholder="All products" accent={INDIGO} />
        <SearchableSelect clearable options={warehouseOptions} value={warehouseId} onChange={setWarehouseId}
          placeholder="All warehouses" accent={INDIGO} />
        <DatePicker value={fromDate} onChange={setFromDate} max={toDate || undefined} placeholder="From date" />
        <DatePicker value={toDate} onChange={setToDate} min={fromDate || undefined} placeholder="To date" />
      </div>
      <div className="flex items-center gap-3 flex-wrap">
        <input
          type="text"
          placeholder="Search product, SKU or notes…"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          className="w-full max-w-sm rounded-xl border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        {filtered && (
          <button onClick={clearAll} className="text-xs font-semibold text-muted-foreground hover:text-foreground">
            Clear filters
          </button>
        )}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">TRANSACTION LOG</p>
            <p className="text-sm font-medium mt-0.5">
              {error ? "—" : isLoading ? "Loading…" : `${total.toLocaleString("en-IN")} record${total !== 1 ? "s" : ""}`}
              {isFetching && !isLoading && <span className="ml-2 text-xs text-muted-foreground">Updating…</span>}
            </p>
          </div>
        </div>
        <DataTable
          columns={columns}
          data={rows}
          pageSize={PAGE_SIZE}
          loading={isLoading}
          error={error ? parseApiError(error, "Could not load stock movements.") : null}
          onRetry={() => refetch()}
          emptyMessage={filtered ? "No movements match these filters." : "No stock movements yet."}
        />
        {!error && total > PAGE_SIZE && (
          <div className="flex items-center justify-between px-6 py-3 border-t border-border text-xs text-muted-foreground">
            <span>Showing {first.toLocaleString("en-IN")}–{last.toLocaleString("en-IN")} of {total.toLocaleString("en-IN")}</span>
            <div className="flex items-center gap-2">
              <button aria-label="Previous page" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}
                className="p-1.5 rounded-lg border border-border hover:bg-muted disabled:opacity-40">
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span>Page {page} of {pages}</span>
              <button aria-label="Next page" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}
                className="p-1.5 rounded-lg border border-border hover:bg-muted disabled:opacity-40">
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
