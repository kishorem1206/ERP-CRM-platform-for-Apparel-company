"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useQuickCustomer } from "@/components/sales/quick-customer";
import { DatePicker } from "@/components/shared/date-picker";
import { SalesLinesEditor, emptyLine, fetchAll, lineProblem, linePayload, localToday, useSalesMasters } from "@/components/sales/sales-lines";
import type { SalesLine, StockCheck } from "@/components/sales/sales-lines";
import { Can } from "@/lib/permissions";

// ── Palette ───────────────────────────────────────────────────────────────────
const BLUE = "#0049A7";

// ── StatusDot ─────────────────────────────────────────────────────────────────
const STATUS_HEX: Record<string, string> = {
  confirmed: "#0049A7", processing: "#A096F7", partial: "#8174F5", completed: "#0F78FF", cancelled: "#1D0DB0",
};

function StatusDot({ status }: { status: string }) {
  const color = STATUS_HEX[status?.toLowerCase()] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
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
type SalesOrder = Record<string, unknown> & {
  id: string;
  order_number: string;
  customer_name: string | null;
  customer_po_number: string | null;
  order_date: string;
  expected_delivery: string | null;
  status: string;
  total_amount: string;
  items: { quantity: string; delivered_qty: string }[];
};
type Row = SalesOrder & { total: number; delivered_pct: number };

// "Processing" is never set by anything, so it isn't offered as a filter.
const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Confirmed", value: "confirmed" },
  { label: "Partial", value: "partial" },
  { label: "Completed", value: "completed" },
  { label: "Cancelled", value: "cancelled" },
];

const columns: Column<Row>[] = [
  { key: "order_number", header: "Order #", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "customer_po_number", header: "Buyer PO", sortable: true, render: (row) => row.customer_po_number || "—" },
  { key: "order_date", header: "Order Date", sortable: true, render: (row) => formatDate(row.order_date) },
  { key: "expected_delivery", header: "Expected", sortable: true, render: (row) => (row.expected_delivery ? formatDate(row.expected_delivery) : "—") },
  { key: "delivered_pct", header: "Delivered", sortable: true, className: "text-right", render: (row) => `${row.delivered_pct}%` },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.status} /> },
  { key: "total", header: "Total", sortable: true, className: "text-right", render: (row) => formatRupees(row.total) },
];

// ── Modal ─────────────────────────────────────────────────────────────────────
function AddSOModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [customerId, setCustomerId] = useState("");
  const [orderDate, setOrderDate] = useState(localToday());
  const [expectedDelivery, setExpectedDelivery] = useState("");
  const [notes, setNotes] = useState("");
  const [intrastate, setIntrastate] = useState(true);
  const [customerPoNumber, setCustomerPoNumber] = useState("");
  const [customerPoQuantity, setCustomerPoQuantity] = useState("");
  const [poTolerancePct, setPoTolerancePct] = useState("5");
  const [items, setItems] = useState<SalesLine[]>([emptyLine()]);
  const [error, setError] = useState("");

  const quickCustomer = useQuickCustomer();
  const { customers, products, units, productById } = useSalesMasters();

  const tol = Number(poTolerancePct);
  const problem = !customerId ? "Pick a customer"
    : !orderDate ? "Pick the order date"
    : expectedDelivery && expectedDelivery < orderDate ? "Expected delivery can't be before the order date"
    : customerPoQuantity && !(Number(customerPoQuantity) > 0) ? "PO quantity must be more than 0"
    : poTolerancePct.trim() === "" || !(tol >= 0 && tol <= 100) ? "Tolerance must be 0–100%"
    : items.map((it, i) => lineProblem(it, i + 1)).find(Boolean) ?? "";

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/orders", {
        customer_id: customerId,
        order_date: orderDate,
        expected_delivery: expectedDelivery || null,
        notes: notes.trim() || null,
        intrastate,
        customer_po_number: customerPoNumber.trim() || null,
        customer_po_quantity: customerPoQuantity ? Number(customerPoQuantity) : null,
        po_tolerance_pct: tol,
        items: items.map(linePayload),
      }),
    onMutate: () => setError(""),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/orders/${id}`); else onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "The sales order could not be saved.")),
  });

  // Informational only (ERP Upgrade §2): available, committed and remaining
  // stock for the line's product/variant, so the user can judge whether the
  // order can be met. It never blocks the order.
  const runStockCheck = (i: number, line: SalesLine) => {
    if (!line.product_id || !(Number(line.quantity) > 0)) return;
    api
      .get("/sales/orders/stock-check", { params: { product_id: line.product_id, variant_id: line.variant_id || undefined, quantity: line.quantity } })
      .then((res) => {
        const result = res.data?.data as StockCheck | undefined;
        if (!result) return;
        setItems((prev) => prev.map((it, idx) => (idx === i && it.product_id === line.product_id ? { ...it, stock_check: result } : it)));
      })
      .catch(() => undefined);
  };

  const totalQty = items.reduce((s, it) => s + (Number(it.quantity) || 0), 0);

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-6xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Sales Order</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Customer *</label>
            {quickCustomer.modal}
            <SearchableSelect
              onCreate={quickCustomer.onCreate}
              createNoun="customer"
              value={customerId}
              onChange={(v) => setCustomerId(v)}
              placeholder="Select customer…"
              accent={BLUE}
              options={[
                { value: "", label: "Select customer…" },
                ...(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name, meta: c.code })),
              ]}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Order Date *</label>
            <DatePicker value={orderDate} onChange={(v) => setOrderDate(v)} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Expected Delivery</label>
            <DatePicker value={expectedDelivery} onChange={(v) => setExpectedDelivery(v)} />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input type="checkbox" id="intrastate-so" checked={intrastate} onChange={(e) => setIntrastate(e.target.checked)}
            className="rounded border-input" />
          <label htmlFor="intrastate-so" className="text-sm">Intrastate (CGST+SGST). Untick for an interstate buyer (IGST).</label>
        </div>

        <div>
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Buyer&apos;s PO (optional)</p>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">PO Number</label>
              <input value={customerPoNumber} maxLength={100} onChange={(e) => setCustomerPoNumber(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">PO Quantity</label>
              <input type="number" min="0" step="any" value={customerPoQuantity} onChange={(e) => setCustomerPoQuantity(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Tolerance %</label>
              <input type="number" min="0" max="100" step="0.1" value={poTolerancePct} onChange={(e) => setPoTolerancePct(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
          </div>
          {customerPoQuantity && Number(customerPoQuantity) > 0 && (
            <p className="text-[11px] text-muted-foreground mt-1.5">
              The order&apos;s total quantity ({totalQty.toLocaleString("en-IN")}) must stay within ±{poTolerancePct || 0}% of {customerPoQuantity}.
            </p>
          )}
        </div>

        <SalesLinesEditor
          items={items} setItems={setItems} customerId={customerId} onDate={orderDate} intrastate={intrastate}
          accent={BLUE} products={products} units={units} productById={productById}
          onLineSettled={runStockCheck}
          qtyExtra={(it) => it.stock_check && (
            <p className={`text-[10px] mt-0.5 leading-tight ${it.stock_check.can_fulfill ? "text-muted-foreground" : "text-amber-600"}`}>
              {Number(it.stock_check.available_stock).toLocaleString("en-IN")} avail · {Number(it.stock_check.committed_quantity).toLocaleString("en-IN")} committed
            </p>
          )}
        />

        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        </div>
        {error ? <p role="alert" className="text-xs text-destructive">{error}</p>
          : problem && <p className="text-xs text-muted-foreground">{problem}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Create Order"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function SalesOrdersPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["sales-orders", "all"],
    queryFn: () => fetchAll<SalesOrder>("/sales/orders"),
  });

  const counts = useMemo(() => {
    const c: Record<string, number> = { "": data?.length ?? 0 };
    for (const o of data ?? []) c[o.status] = (c[o.status] ?? 0) + 1;
    return c;
  }, [data]);

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((o) => !statusFilter || o.status === statusFilter)
      .filter((o) => !s || [o.order_number, o.customer_name, o.customer_po_number, o.status].some((v) => (v ?? "").toLowerCase().includes(s)))
      .map((o) => {
        const ordered = (o.items ?? []).reduce((t, i) => t + Number(i.quantity), 0);
        const delivered = (o.items ?? []).reduce((t, i) => t + Number(i.delivered_qty), 0);
        return { ...o, total: Number(o.total_amount), delivered_pct: ordered > 0 ? Math.round((delivered / ordered) * 100) : 0 };
      });
  }, [data, statusFilter, search]);

  const emptyMessage = search.trim()
    ? `No orders match "${search.trim()}".`
    : statusFilter ? `No ${statusFilter} orders.` : "No sales orders yet. Create one, or convert an approved quotation.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddSOModal onClose={() => setShowAdd(false)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / ORDERS</p>
          <h1 className="text-2xl font-bold tracking-tight">Sales Orders</h1>
          <p className="text-sm text-muted-foreground mt-1">Confirmed orders from buyers. Open one to see what is left to deliver.</p>
        </div>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: BLUE }}
        >
          <Plus className="h-4 w-4" /> New Order
        </button></Can>
      </div>

      {/* Filter tab strip */}
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {STATUS_FILTERS.map((t) => (
          <button
            key={t.value}
            onClick={() => setStatusFilter(t.value)}
            aria-pressed={statusFilter === t.value}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              statusFilter === t.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t.label}{data ? ` (${counts[t.value] ?? 0})` : ""}
          </button>
        ))}
      </div>

      {/* Table card */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL ORDERS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search order, customer, buyer PO"
            aria-label="Search sales orders"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={rows}
            loading={isLoading}
            rowKey={(row) => row.id}
            onRowClick={(row) => router.push(`/sales/orders/${row.id}`)}
            emptyMessage={emptyMessage}
            error={isError ? parseApiError(error, "The sales orders could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
