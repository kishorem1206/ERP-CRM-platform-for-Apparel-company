"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { DataTable, Column } from "@/components/shared/data-table";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { fmtDate } from "@/components/documents/pdf-document-page";

// ── Palette ───────────────────────────────────────────────────────────────────
const BLUE     = "#0049A7";
const LAVENDER = "#0F78FF";

// ── Type badge using StatusDot pattern ───────────────────────────────────────
const TYPE_HEX: Record<string, string> = {
  yarn:   "#A096F7",
  fabric: BLUE,
  trim:   LAVENDER,
  packing: "#0E9F8E",
  finished_good: "#D97706",
};
const TYPE_LABEL: Record<string, string> = {
  yarn: "Yarn", fabric: "Fabric", trim: "Trim", packing: "Packing", finished_good: "Finished good",
};

function TypeDot({ type }: { type: string }) {
  const color = TYPE_HEX[type?.toLowerCase()] ?? "#94A3B8";
  const label = TYPE_LABEL[type?.toLowerCase()] ?? (type ?? "").replace(/_/g, " ");
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

// ── Types ─────────────────────────────────────────────────────────────────────
interface Lot {
  id: string;
  lot_number: string;
  material_type: string;
  product_id: string | null;
  product_name: string | null;
  sku: string | null;
  unit: string | null;
  blend_composition: string | null;
  fibre_type: string | null;
  yarn_count: string | null;
  construction: string | null;
  trim_type: string | null;
  colour: string | null;
  gsm: number | null;
  unit_cost: string | null;
  invoice_number: string | null;
  warehouse_name: string | null;
  supplier_name: string | null;
  received_date: string | null;
  received_qty: string | null;
  stock_qty: string | null;
}

const TYPE_FILTERS = [
  { label: "All", value: "" },
  { label: "Yarn", value: "yarn" },
  { label: "Fabric", value: "fabric" },
  { label: "Trims", value: "trim" },
  { label: "Packing", value: "packing" },
  { label: "Finished goods", value: "finished_good" },
];
const SORTS = [
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "lot", label: "Lot number A–Z" },
  { value: "-lot", label: "Lot number Z–A" },
];
const PAGE_SIZE = 50;

function lotSummary(lot: Lot): string {
  if (lot.material_type === "yarn") {
    const parts = [lot.yarn_count, lot.blend_composition || lot.fibre_type].filter(Boolean);
    return parts.join(" · ") || "—";
  }
  if (lot.material_type === "fabric") {
    const parts = [lot.construction, lot.gsm ? `${Number(lot.gsm)} GSM` : null, lot.blend_composition || lot.fibre_type, lot.colour].filter(Boolean);
    return parts.join(" · ") || "—";
  }
  return [lot.trim_type, lot.colour].filter(Boolean).join(" · ") || "—";
}

const qty = (v: string | null, unit: string | null) =>
  v == null ? "—" : `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 })}${unit ? " " + unit : ""}`;

// ── Page ──────────────────────────────────────────────────────────────────────
export default function LotsPage() {
  const router = useRouter();
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  const [typeFilter, setTypeFilter] = useState("");
  const [trimType, setTrimType] = useState("");
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchText.trim()), 300);
    return () => clearTimeout(t);
  }, [searchText]);
  useEffect(() => setPage(1), [search, typeFilter, trimType, sort]);

  const list = useQuery({
    queryKey: ["material-lots", typeFilter, typeFilter === "trim" ? trimType : "", search, sort, page],
    queryFn: async () => {
      const r = await api.get("/materials/lots", {
        params: {
          page, page_size: PAGE_SIZE, sort, q: search || undefined, material_type: typeFilter || undefined,
          trim_type: typeFilter === "trim" && trimType ? trimType : undefined,
        },
      });
      return { rows: r.data.data as Lot[], total: (r.data.meta?.total ?? 0) as number };
    },
    placeholderData: keepPreviousData,
    retry: (n, e) => (e as { response?: { status?: number } })?.response?.status !== 403 && n < 2,
  });

  const { data: trimTypeCounts } = useQuery({
    queryKey: ["material-lots-trim-types"],
    queryFn: async () => (await api.get("/materials/lots/trim-types")).data.data as { trim_type: string; count: number }[],
    enabled: typeFilter === "trim",
  });

  const lots = list.data?.rows ?? [];
  const total = list.data?.total ?? 0;
  const trimTotalCount = (trimTypeCounts ?? []).reduce((sum, t) => sum + t.count, 0);
  const denied = (list.error as { response?: { status?: number } } | null)?.response?.status === 403;
  const loadError = list.isError
    ? (denied ? "You don't have access to material lots." : parseApiError(list.error, "Couldn't load the material lots."))
    : null;

  function selectTypeFilter(value: string) {
    setTypeFilter(value);
    setTrimType("");
  }

  const columns: Column<Record<string, unknown>>[] = [
    { key: "lot_number", header: "Lot #", render: (row) => <span className="font-mono text-xs font-medium">{row.lot_number as string}</span> },
    { key: "material_type", header: "Type", render: (row) => <TypeDot type={row.material_type as string} /> },
    {
      key: "product_name", header: "Item / SKU",
      render: (row) => {
        const lot = row as unknown as Lot;
        return lot.product_name ? (
          <div className="min-w-0">
            <p className="text-sm">{lot.product_name}</p>
            {lot.sku && <p className="font-mono text-[11px] text-muted-foreground">{lot.sku}</p>}
          </div>
        ) : <span className="text-xs text-muted-foreground italic">Not linked</span>;
      },
    },
    { key: "summary", header: "Specification", render: (row) => <span className="text-sm text-muted-foreground">{lotSummary(row as unknown as Lot)}</span> },
    { key: "warehouse_name", header: "Warehouse", render: (row) => (row.warehouse_name as string) || "—" },
    { key: "received_date", header: "Received", render: (row) => <span className="whitespace-nowrap">{row.received_date ? fmtDate(row.received_date as string) : "—"}</span> },
    { key: "supplier_name", header: "Supplier", render: (row) => (row.supplier_name as string) || "—" },
    { key: "received_qty", header: "Qty received", render: (row) => <span className="whitespace-nowrap tabular-nums">{qty(row.received_qty as string | null, row.unit as string | null)}</span> },
    {
      key: "stock_qty", header: "In stock",
      render: (row) => {
        const n = Number(row.stock_qty ?? 0);
        return <span className={`whitespace-nowrap tabular-nums ${n <= 0 ? "text-muted-foreground" : "font-medium"}`}>{n <= 0 ? "Used up" : qty(row.stock_qty as string, row.unit as string | null)}</span>;
      },
    },
    ...(showValue ? [{ key: "unit_cost", header: "Rate", render: (row: Record<string, unknown>) => row.unit_cost != null && Number(row.unit_cost) > 0 ? `₹${Number(row.unit_cost).toFixed(2)}` : "—" }] : []),
    { key: "invoice_number", header: "Invoice", render: (row) => (row.invoice_number as string) || "—" },
  ];

  const emptyMessage = search
    ? `No lots match "${search}".`
    : "No lots yet. A lot is created when stock is received: a GRN, Stock In, or the Create menu.";

  return (
    <div className="p-8 space-y-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">INVENTORY / MATERIALS</p>
          <h1 className="text-2xl font-bold tracking-tight">Material Lots</h1>
          <p className="text-sm text-muted-foreground mt-1">Every lot of stock received (yarn, fabric, trims, packing and finished goods), with what is left.</p>
        </div>
      </div>

      <div className="flex flex-wrap gap-3 items-center">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            className="w-72 rounded-xl border border-input bg-background pl-8 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Lot, item, SKU, colour, invoice, supplier"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
          />
        </div>
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
          {TYPE_FILTERS.map((t) => (
            <button
              key={t.value}
              onClick={() => selectTypeFilter(t.value)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
                typeFilter === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="w-48"><SearchableSelect value={sort} onChange={(v) => setSort(v || "newest")} options={SORTS} placeholder="Sort" /></div>
      </div>

      {typeFilter === "trim" && (
        <div className="flex flex-wrap gap-1.5 -mt-4">
          <button
            onClick={() => setTrimType("")}
            className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
              trimType === "" ? "bg-primary/10 text-primary border-primary/40" : "bg-background border-border text-muted-foreground hover:border-foreground/30"
            }`}
          >
            All Types{trimTotalCount ? ` (${trimTotalCount})` : ""}
          </button>
          {(trimTypeCounts ?? []).map(({ trim_type: tt, count }) => (
            <button
              key={tt}
              onClick={() => setTrimType(tt)}
              className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
                trimType === tt ? "bg-primary/10 text-primary border-primary/40" : "bg-background border-border text-muted-foreground hover:border-foreground/30"
              }`}
            >
              {tt} ({count})
            </button>
          ))}
        </div>
      )}

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{search ? "MATCHING LOTS" : "ALL LOTS"}</p>
            <p className="text-sm font-medium mt-0.5">{list.isError ? "—" : `${total} record${total !== 1 ? "s" : ""}`}</p>
          </div>
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={lots as unknown as Record<string, unknown>[]}
            pageSize={PAGE_SIZE}
            loading={list.isLoading}
            error={loadError}
            onRetry={denied ? undefined : () => list.refetch()}
            emptyMessage={emptyMessage}
            onRowClick={(row) => router.push(`/inventory/lots/${row.id as string}`)}
          />
        </div>
        {total > 0 && !list.isError && (
          <div className="flex items-center justify-between px-6 py-3 border-t border-border text-xs text-muted-foreground">
            <span>Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}</span>
            <span className="flex gap-2">
              <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="px-3 py-1 rounded-lg border disabled:opacity-40">Previous</button>
              <button disabled={page * PAGE_SIZE >= total} onClick={() => setPage((p) => p + 1)} className="px-3 py-1 rounded-lg border disabled:opacity-40">Next</button>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
