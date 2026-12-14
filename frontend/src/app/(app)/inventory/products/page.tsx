"use client";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Search, X, GitMerge, ChevronDown, ChevronUp } from "lucide-react";
import api from "@/lib/api";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { ModalPortal } from "@/components/shared/modal-portal";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { ProductFormModal } from "@/components/inventory/product-form-modal";
import { KIND_LABELS, ProductKind, RAW_KINDS, kindLabel } from "@/lib/product-kinds";
import { Can, usePermissions } from "@/lib/permissions";
import { parseApiError } from "@/lib/api-error";

const INDIGO   = "#0049A7";
const LAVENDER = "#0F78FF";
const BLUE     = "#0049A7";
const TEAL     = "#8174F5";

type ProductType = ProductKind;

interface Product {
  id: string;
  code: string;
  name: string;
  product_type: ProductType;
  category_name: string | null;
  unit_abbreviation: string | null;
  hsn_code: string | null;
  gst_rate: string | null;
  cost_price: string | null;
  is_active: boolean;
  merged_into_id: string | null;
}


type Group = "raw" | "finished" | "";
const GROUPS: { label: string; value: Group }[] = [
  { label: "Raw Materials", value: "raw" },
  { label: "Finished Goods", value: "finished" },
  { label: "All", value: "" },
];

function getColumns(
  onEdit: (id: string) => void,
  onMerge: (id: string) => void,
  mergeTargetNames: Record<string, string>,
): Column<Record<string, unknown>>[] { return [
  { key: "code", header: "SKU", sortable: true },
  { key: "name", header: "Name", sortable: true },
  {
    key: "product_type",
    header: "Type",
    render: (row) => (
      <span className="text-xs text-muted-foreground whitespace-nowrap">
        {kindLabel(row.product_type as string)}
      </span>
    ),
  },
  { key: "category_name", header: "Sub-category", sortable: true },
  {
    key: "variants", header: "Variants", className: "text-right",
    render: (row) => {
      const n = (row.variants as unknown[] | undefined)?.length ?? 0;
      return <span className="text-xs text-muted-foreground">{n || "—"}</span>;
    },
  },
  { key: "unit_abbreviation", header: "Unit" },
  { key: "hsn_code", header: "HSN" },
  {
    key: "gst_rate",
    header: "GST %",
    render: (row) => row.gst_rate ? `${row.gst_rate}%` : "—",
    className: "text-right",
  },
  {
    key: "cost_price",
    header: "Cost",
    render: (row) =>
      row.cost_price
        ? new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(row.cost_price))
        : "—",
    className: "text-right",
  },
  {
    key: "is_active",
    header: "Status",
    render: (row) => {
      const mergedIntoId = row.merged_into_id as string | null;
      if (mergedIntoId) {
        const targetName = mergeTargetNames[mergedIntoId];
        return <StatusBadge status="inactive" label={targetName ? `Merged → ${targetName}` : "Merged"} />;
      }
      return <StatusBadge status={row.is_active ? "active" : "inactive"} />;
    },
  },
  {
    key: "edit",
    header: "",
    className: "w-16",
    render: (row) => (
      <div className="flex items-center gap-1">
        <Can perm="master_data.edit"><button
          onClick={(e) => { e.stopPropagation(); onEdit(row.id as string); }}
          className="p-1 rounded transition-colors hover:bg-muted text-muted-foreground"
          title="Edit product"
        >
          <Pencil className="h-3.5 w-3.5" />
        </button></Can>
        {!row.merged_into_id && (
          <Can perm="master_data.merge"><button
            onClick={(e) => { e.stopPropagation(); onMerge(row.id as string); }}
            className="p-1 rounded transition-colors hover:bg-muted text-muted-foreground"
            title="Merge into another product"
          >
            <GitMerge className="h-3.5 w-3.5" />
          </button></Can>
        )}
      </div>
    ),
  },
]; }

// ── Merge Product Modal ───────────────────────────────────────────────────────

function MergeProductModal({ source, onClose }: { source: Product; onClose: () => void }) {
  const qc = useQueryClient();
  const [targetId, setTargetId] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  // Its own list, not the table's (which may be searched, filtered or paged):
  // every active product of the same kind can be the target.
  const { data: sameKind, isLoading: targetsLoading } = useQuery({
    queryKey: ["products", "merge-targets", source.product_type],
    queryFn: async () => (await api.get(`/products?product_type=${source.product_type}&page_size=1000`)).data.data as Product[],
  });
  const targetOptions = (sameKind ?? [])
    .filter((p) => p.id !== source.id && p.is_active && !p.merged_into_id)
    .map((p) => ({ value: p.id, label: p.name, meta: p.code }));

  const mut = useMutation({
    mutationFn: () => api.post(`/products/${source.id}/merge`, { target_product_id: targetId, notes: notes || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["products"] });
      qc.invalidateQueries({ queryKey: ["product-merge-logs"] });
      onClose();
    },
    onError: (e: unknown) => {
      setError(parseApiError(e, "Merge failed."));
    },
  });

  return (
    <ModalPortal>
    <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
      <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-md mx-auto">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">Merge Product</h2>
          <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-4">
          <p className="text-sm">
            Merging <span className="font-semibold">{source.name}</span> ({source.code}) into another product.
          </p>
          <div className="rounded-xl border px-3 py-2.5 text-xs" style={{ background: "#1D0DB00D", borderColor: "#1D0DB04D", color: "#1D0DB0" }}>
            This moves all of {source.name}&rsquo;s history (stock, orders, quotations, purchases) to the target
            and deactivates {source.name}. This cannot be easily undone.
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Merge into * <span className="font-normal">(same kind: {KIND_LABELS[source.product_type]})</span></label>
            <SearchableSelect
              value={targetId}
              onChange={setTargetId}
              placeholder={targetsLoading ? "Loading…" : "Select the product to keep…"}
              accent={INDIGO}
              options={targetOptions}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Notes</label>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none"
              placeholder="Why these products are being merged" />
          </div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button
              onClick={() => { setError(""); mut.mutate(); }}
              disabled={!targetId || mut.isPending}
              className="px-4 py-1.5 rounded bg-violet-500 hover:bg-violet-600 text-white text-sm font-semibold disabled:opacity-50"
            >
              {mut.isPending ? "Merging…" : "Merge"}
            </button>
          </div>
        </div>
      </div>
    </div>
    </ModalPortal>
  );
}

// ── Merge History Panel ───────────────────────────────────────────────────────

interface MergeLog {
  id: string;
  source_name: string;
  source_code: string;
  target_name: string;
  target_code: string;
  merged_by_name: string | null;
  merged_at: string;
  notes: string | null;
}

function MergeHistoryPanel() {
  const [open, setOpen] = useState(false);
  const { data } = useQuery({
    queryKey: ["product-merge-logs"],
    queryFn: async () => (await api.get("/products/merge-logs?page_size=50")).data.data as MergeLog[],
    enabled: open,
  });

  return (
    <div className="bg-card border border-border rounded-2xl overflow-hidden">
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-6 py-4 text-left"
      >
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Merge History</p>
        {open ? <ChevronUp className="h-4 w-4 text-muted-foreground" /> : <ChevronDown className="h-4 w-4 text-muted-foreground" />}
      </button>
      {open && (
        <div className="border-t border-border divide-y divide-border">
          {!data || data.length === 0 ? (
            <p className="px-6 py-6 text-sm text-muted-foreground text-center">No merges recorded yet.</p>
          ) : (
            data.map((log) => (
              <div key={log.id} className="px-6 py-3 text-sm flex items-center justify-between gap-4">
                <div>
                  <span className="font-medium">{log.source_name}</span>
                  <span className="text-muted-foreground"> ({log.source_code}) &rarr; </span>
                  <span className="font-medium">{log.target_name}</span>
                  <span className="text-muted-foreground"> ({log.target_code})</span>
                  {log.notes && <p className="text-xs text-muted-foreground mt-0.5">{log.notes}</p>}
                </div>
                <div className="text-right text-xs text-muted-foreground whitespace-nowrap">
                  <div>{log.merged_by_name ?? "—"}</div>
                  <div>{new Date(log.merged_at).toLocaleString()}</div>
                </div>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function ProductsPage() {
  const [group, setGroup] = useState<Group>("raw");
  const [typeFilter, setTypeFilter] = useState("");
  const [status, setStatus] = useState<"active" | "inactive" | "all">("active");
  const { can } = usePermissions();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [editingProductId, setEditingProductId] = useState<string | null>(null);
  const [mergingProductId, setMergingProductId] = useState<string | null>(null);

  const LIMIT = 1000;
  const { data: result, isLoading, error, refetch } = useQuery({
    queryKey: ["products", group, typeFilter, search, status],
    queryFn: async () => {
      const params = new URLSearchParams({ page_size: String(LIMIT), status });
      if (group) params.set("group", group);
      if (group === "raw" && typeFilter) params.set("product_type", typeFilter);
      if (search) params.set("search", search);
      const res = await api.get(`/products?${params}`);
      return { rows: res.data?.data as Product[], total: (res.data?.meta?.total as number | undefined) ?? 0 };
    },
  });
  const data = result?.rows;
  const total = result?.total ?? 0;

  // Merged products leave this list (they are listed under Merge History).
  const mergeTargetNames = Object.fromEntries((data ?? []).map((p) => [p.id, p.name]));
  const mergingProduct = (data ?? []).find((p) => p.id === mergingProductId) ?? null;

  return (
    <div className="p-8 space-y-8">
      {showAdd && <ProductFormModal onClose={() => setShowAdd(false)} />}
      {editingProductId && <ProductFormModal productId={editingProductId} onClose={() => setEditingProductId(null)} />}
      {mergingProduct && (
        <MergeProductModal source={mergingProduct} onClose={() => setMergingProductId(null)} />
      )}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            INVENTORY / PRODUCTS
          </p>
          <h1 className="text-2xl font-bold tracking-tight">Products</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Raw materials (yarn, fabric, trims, packing) and the finished goods production makes.
          </p>
        </div>
        <Can perm="master_data.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: LAVENDER }}
        >
          <Plus className="h-4 w-4" /> Add Raw Material
        </button></Can>
      </div>

      {/* Filters row */}
      <div className="flex flex-wrap items-center gap-3">
        {/* Group tabs, then the kind inside Raw Materials */}
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
          {GROUPS.map((g) => (
            <button
              key={g.value}
              onClick={() => { setGroup(g.value); setTypeFilter(""); }}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
                group === g.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {g.label}
            </button>
          ))}
        </div>
        {group === "raw" && (
          <div className="flex items-center gap-1 flex-wrap">
            {[{ value: "", label: "All kinds" }, ...RAW_KINDS].map((k) => (
              <button
                key={k.value}
                onClick={() => setTypeFilter(k.value)}
                className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
                  typeFilter === k.value ? "border-transparent text-white" : "text-muted-foreground hover:text-foreground"
                }`}
                style={typeFilter === k.value ? { background: LAVENDER } : undefined}
              >
                {k.label}
              </button>
            ))}
          </div>
        )}

        {/* Active / inactive */}
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit">
          {([["active", "Active"], ["inactive", "Inactive"], ["all", "Any status"]] as const).map(([v, label]) => (
            <button key={v} onClick={() => setStatus(v)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
                status === v ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}>
              {label}
            </button>
          ))}
        </div>

        {/* Search */}
        <div className="flex items-center gap-2 border rounded-xl px-3 py-1.5 bg-background flex-1 max-w-xs">
          <Search className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search SKU or name..."
            className="text-sm bg-transparent outline-none w-full"
          />
        </div>

        {data && (
          <span className="text-xs text-muted-foreground ml-auto">
            {total > data.length
              ? `Showing ${data.length} of ${total} products — search to narrow`
              : `${total} product${total !== 1 ? "s" : ""}`}
          </span>
        )}
      </div>

      {/* Table card */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">
              PRODUCT MASTER
            </p>
            <p className="text-sm font-medium mt-0.5">
              {group === "finished" ? "Made by production — each Style creates its product and SKUs"
                : group === "raw" ? `Raw materials${typeFilter ? ` · ${KIND_LABELS[typeFilter as ProductKind]}` : ""}`
                : "Raw materials and finished goods"}
            </p>
          </div>
        </div>
        <div className="p-0">
          <DataTable
            columns={getColumns((id) => setEditingProductId(id), (id) => setMergingProductId(id), mergeTargetNames)}
            data={(data ?? []) as unknown as Record<string, unknown>[]}
            loading={isLoading}
            error={error ? parseApiError(error, "Couldn't load products.") : null}
            onRetry={() => refetch()}
            emptyMessage={
              status !== "active" || search ? "No products match."
              : group === "finished" ? "No finished goods yet. Saving a Style in Production creates one."
              : can("master_data.create") ? "No products yet. Click '+ Add Raw Material' to create one."
              : "No products yet."
            }
            rowKey={(row) => row.id as string}
            onRowClick={(row) => setEditingProductId(row.id as string)}
            pageSize={25}
          />
        </div>
      </div>

      <MergeHistoryPanel />
    </div>
  );
}
