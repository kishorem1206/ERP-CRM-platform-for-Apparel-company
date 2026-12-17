"use client";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Pencil, Plus, Trash2 } from "lucide-react";
import api from "@/lib/api";
import { PurchaseListFilters } from "@/components/purchase/list-filters";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { Can, usePermissions } from "@/lib/permissions";
import { parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { PO_STATUS_LABEL } from "@/lib/po-tolerance";
import { POFormModal, poDeletable, poEditable } from "@/components/purchase/po-form-modal";

const BLUE = "#0049A7";

interface PurchaseOrder {
  id: string;
  po_number: string;
  vendor_name: string | null;
  order_date: string;
  expected_date: string | null;
  status: string;
  total_amount: string;
  items?: { received_qty: string }[];
}

const rowBtn =
  "inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold border border-border hover:bg-muted disabled:opacity-50";

const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "Approved", value: "approved" },
  { label: "Partial", value: "partial" },
  { label: "Received", value: "received" },
  { label: "Awaiting close approval", value: "close_requested" },
  { label: "Closed", value: "closed" },
  { label: "Cancelled", value: "cancelled" },
];

const baseColumns: Column<Record<string, unknown>>[] = [
  { key: "po_number", header: "PO Number", sortable: true },
  { key: "vendor_name", header: "Vendor", sortable: true, render: (row) => (row.vendor_name as string) || "—" },
  { key: "order_date", header: "Order Date", sortable: true },
  { key: "expected_date", header: "Expected", render: (row) => (row.expected_date as string) || "—" },
  { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status as string} label={PO_STATUS_LABEL[row.status as string]} /> },
  {
    key: "total_amount",
    header: "Total",
    className: "text-right",
    render: (row) =>
      new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(row.total_amount)),
  },
];


export default function PurchaseOrdersPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [vendorId, setVendorId] = useState("");
  const onSearch = useCallback((t: string) => { setSearch(t); setPage(1); }, []);
  const [showAdd, setShowAdd] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [approveError, setApproveError] = useState("");
  const qc = useQueryClient();
  const { can } = usePermissions();

  const approve = useMutation({
    mutationFn: (id: string) => api.post(`/purchase/orders/${id}/approve`),
    onSuccess: () => {
      setApproveError("");
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
    },
    onError: (e: unknown) => setApproveError(parseApiError(e, "Could not approve this PO.")),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/purchase/orders/${id}`),
    onSuccess: () => {
      setApproveError("");
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
    },
    onError: (e: unknown) => setApproveError(parseApiError(e, "Could not delete this PO.")),
  });

  const showActions = can("purchase.approve") || can("purchase.edit") || can("purchase.delete");
  const columns: Column<Record<string, unknown>>[] = showActions
    ? [
        ...baseColumns,
        {
          key: "actions",
          header: "",
          className: "text-right",
          render: (row) => {
            const po = row as unknown as PurchaseOrder;
            const stop = (e: React.MouseEvent) => e.stopPropagation();
            return (
              <div className="flex justify-end gap-1.5" onClick={stop}>
                {po.status === "draft" && can("purchase.approve") && (
                  <button onClick={() => approve.mutate(po.id)} disabled={approve.isPending} className={rowBtn} style={{ color: BLUE }}>
                    <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                  </button>
                )}
                {poEditable(po) && can("purchase.edit") && (
                  <button onClick={() => setEditId(po.id)} className={rowBtn} title="Edit this PO" aria-label={`Edit ${po.po_number}`}>
                    <Pencil className="h-3.5 w-3.5" /> Edit
                  </button>
                )}
                {poDeletable(po) && can("purchase.delete") && (
                  <button
                    onClick={() => { if (confirm(`Delete ${po.po_number}? This can't be undone.`)) remove.mutate(po.id); }}
                    disabled={remove.isPending} className={`${rowBtn} text-destructive`} title="Delete this PO" aria-label={`Delete ${po.po_number}`}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            );
          },
        },
      ]
    : baseColumns;

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["purchase-orders", statusFilter, page, search, vendorId],
    retry: retryUnlessClientError,
    queryFn: async () => {
      const params = new URLSearchParams({ page: String(page), page_size: "50" });
      if (statusFilter) params.set("status", statusFilter);
      if (search) params.set("search", search);
      if (vendorId) params.set("vendor_id", vendorId);
      const res = await api.get(`/purchase/orders?${params}`);
      return res.data;
    },
  });

  const orders: PurchaseOrder[] = data?.data ?? [];
  const total: number = data?.meta?.total ?? 0;

  return (
    <div className="p-8 space-y-8">
      {showAdd && <POFormModal onClose={() => setShowAdd(false)} />}
      {editId && <POFormModal editId={editId} onClose={() => setEditId(null)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PURCHASE / ORDERS</p>
          <h1 className="text-2xl font-bold tracking-tight">Purchase Orders</h1>
          <p className="text-sm text-muted-foreground mt-1">Raise and track orders to your vendors.</p>
        </div>
        <Can perm="purchase.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
          style={{ background: BLUE }}
        >
          <Plus className="h-4 w-4" /> New PO
        </button></Can>
      </div>

      {/* Filter tab strip */}
      <PurchaseListFilters label="Search purchase orders" placeholder="Search PO number or vendor…" onSearch={onSearch}
        vendorId={vendorId} onVendor={(v) => { setVendorId(v); setPage(1); }} />

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.value}
            onClick={() => { setStatusFilter(f.value); setPage(1); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              statusFilter === f.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">PURCHASE ORDERS</p>
            <p className="text-sm font-medium mt-0.5">{total} orders total</p>
          </div>
        </div>
        {approveError && <p className="px-6 py-2 text-xs text-destructive border-b border-border">{approveError}</p>}
        <DataTable
          columns={columns}
          data={orders as unknown as Record<string, unknown>[]}
          loading={isLoading}
          onRowClick={(row) => router.push(`/purchase/orders/${row.id as string}`)}
          emptyMessage={search || vendorId ? "Nothing matches the search or vendor." : "No purchase orders found"}
          error={isError ? parseApiError(error, "The purchase orders could not be loaded.") : null}
          onRetry={() => refetch()}
        />
      </div>
    </div>
  );
}
