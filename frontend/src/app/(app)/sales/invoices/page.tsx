"use client";
import { useRouter } from "next/navigation";
import { BulkPdfButton } from "@/components/shared/bulk-pdf";
import { useEffect, useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useQuickCustomer } from "@/components/sales/quick-customer";
import { fetchAll, localToday } from "@/components/sales/sales-lines";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";
import { InvoiceFromPackingLists } from "@/components/sales/invoice-from-packing-lists";

// ── Palette ───────────────────────────────────────────────────────────────────
const INDIGO = "#0049A7";

// ── StatusDot ─────────────────────────────────────────────────────────────────
const STATUS_HEX: Record<string, string> = {
  paid: "#0F78FF", unpaid: "#1D0DB0", partial: "#A096F7", cancelled: "#94A3B8", overdue: "#DC2626",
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
type Invoice = {
  id: string;
  invoice_number: string;
  customer_id: string;
  customer_name: string | null;
  sales_order_id: string | null;
  sales_order_number: string | null;
  delivery_id: string | null;
  delivery_number: string | null;
  source?: string | null;
  invoice_date: string;
  due_date: string | null;
  status: string;
  total_amount: string;
  paid_amount: string;
  balance_amount: string;
};

interface Customer { id: string; legal_name: string; credit_days?: number | null }
interface OrderLine {
  id: string; quantity: string; taxable_amount: string;
  cgst_amount: string; sgst_amount: string; igst_amount: string;
}
interface Order {
  id: string; order_number: string; customer_id: string; customer_name: string | null;
  order_date: string; status: string;
  taxable_amount: string; cgst_amount: string; sgst_amount: string; igst_amount: string; total_amount: string;
  items: OrderLine[];
}
interface Challan {
  id: string; delivery_number: string; sales_order_id: string; sales_order_number: string | null; sales_order_po: string | null;
  customer_id: string; customer_name: string | null; delivery_date: string; purpose: string;
  items: { so_item_id: string; quantity: string }[];
}

type Row = Invoice & { total: number; paid: number; balance: number; overdue: boolean };

const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Unpaid", value: "unpaid" },
  { label: "Partial", value: "partial" },
  { label: "Paid", value: "paid" },
  { label: "Overdue", value: "overdue" },
];

const PURPOSE_LABEL: Record<string, string> = {
  sale: "Sale", sample: "Sample", job_work_return: "Job-work return", branch_transfer: "Branch transfer", other: "Other",
};

const columns: Column<Row>[] = [
  { key: "invoice_number", header: "Invoice #", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "sales_order_number", header: "Order", sortable: true, render: (row) => row.sales_order_number || "—" },
  {
    key: "delivery_number", header: "Packing list", sortable: true,
    render: (row) => row.delivery_number
      || (row.source === "packing_lists" ? <span className="text-muted-foreground">Packing lists</span>
        : row.sales_order_number ? <span className="text-muted-foreground">Whole order</span> : "—"),
  },
  { key: "invoice_date", header: "Date", sortable: true, render: (row) => formatDate(row.invoice_date) },
  {
    key: "due_date", header: "Due", sortable: true,
    render: (row) => row.due_date
      ? <span className={row.overdue ? "text-destructive font-medium" : ""}>{formatDate(row.due_date)}</span>
      : "—",
  },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.overdue ? "overdue" : row.status} /> },
  { key: "total", header: "Total", sortable: true, className: "text-right", render: (row) => formatRupees(row.total) },
  { key: "paid", header: "Paid", sortable: true, className: "text-right", render: (row) => formatRupees(row.paid) },
  {
    key: "balance",
    header: "Balance",
    sortable: true,
    className: "text-right font-medium",
    render: (row) => (
      <span className={row.balance > 0 ? "text-destructive" : "text-[#0F78FF]"}>
        {formatRupees(row.balance)}
      </span>
    ),
  },
];

const n = (v: unknown) => Number(v ?? 0) || 0;
const addDays = (iso: string, days: number) => {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d + days);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
};

/** What a packing list will bill: each line's share of its order line's
 *  taxable value and GST, rounded to the rupee — the same sum the server makes. */
function challanAmounts(ch: Challan, order: Order | undefined) {
  const lines = new Map((order?.items ?? []).map((l) => [l.id, l]));
  let taxable = 0, cgst = 0, sgst = 0, igst = 0;
  for (const it of ch.items ?? []) {
    const l = lines.get(it.so_item_id);
    if (!l || n(l.quantity) <= 0) continue;
    const f = n(it.quantity) / n(l.quantity);
    taxable += n(l.taxable_amount) * f; cgst += n(l.cgst_amount) * f;
    sgst += n(l.sgst_amount) * f; igst += n(l.igst_amount) * f;
  }
  const r = (v: number) => Math.round(v * 100) / 100;
  taxable = r(taxable); cgst = r(cgst); sgst = r(sgst); igst = r(igst);
  const exact = r(taxable + cgst + sgst + igst);
  const total = Math.round(exact);          // half a rupee goes up, as on the server
  return { taxable, cgst, sgst, igst, roundOff: r(total - exact), total };
}

// ── Modal ─────────────────────────────────────────────────────────────────────
function AddInvoiceModal({ invoices, onClose, presetDelivery = "" }: { invoices: Invoice[]; onClose: () => void; presetDelivery?: string }) {
  const qc = useQueryClient();
  const router = useRouter();
  const today = localToday();
  const [mode, setMode] = useState<"pls" | "challan" | "order">("pls");
  const [customerId, setCustomerId] = useState("");
  const [soId, setSoId] = useState("");
  const [deliveryId, setDeliveryId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(today);
  const [dueDate, setDueDate] = useState("");
  const [dueTouched, setDueTouched] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const quickCustomer = useQuickCustomer();

  const { data: customers } = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<Customer>("/sales/customers"),
  });
  const { data: orders } = useQuery({
    queryKey: ["sales-orders", "all"],
    queryFn: () => fetchAll<Order>("/sales/orders"),
  });
  const { data: challans } = useQuery({
    queryKey: ["deliveries", "all"],
    queryFn: () => fetchAll<Challan>("/sales/deliveries"),
  });

  // Goods are billed once: a challan already on an invoice is gone, and an
  // order is billed either whole or by its challans.
  const { invoicedChallans, ordersWhole, ordersByChallan } = useMemo(() => {
    const live = invoices.filter((i) => i.status !== "cancelled");
    const chMap = new Map((challans ?? []).map((c) => [c.id, c]));
    const byChallan = new Set<string>();
    for (const i of live) {
      if (!i.delivery_id) continue;
      const so = i.sales_order_id ?? chMap.get(i.delivery_id)?.sales_order_id;
      if (so) byChallan.add(so);
    }
    return {
      invoicedChallans: new Set(live.map((i) => i.delivery_id).filter(Boolean) as string[]),
      ordersWhole: new Set(live.filter((i) => !i.delivery_id && i.sales_order_id).map((i) => i.sales_order_id as string)),
      ordersByChallan: byChallan,
    };
  }, [invoices, challans]);

  const orderById = useMemo(() => new Map((orders ?? []).map((o) => [o.id, o])), [orders]);
  const openChallans = (challans ?? []).filter((c) => !invoicedChallans.has(c.id) && !ordersWhole.has(c.sales_order_id));
  const openOrders = (orders ?? []).filter((o) =>
    !["draft", "cancelled"].includes(o.status) && !ordersWhole.has(o.id) && !ordersByChallan.has(o.id));

  const challan = (challans ?? []).find((c) => c.id === deliveryId);
  const order = soId ? orderById.get(soId) : undefined;
  const customer = (customers ?? []).find((c) => c.id === customerId);

  // The due date follows the customer's credit days until it is set by hand.
  useEffect(() => {
    if (dueTouched) return;
    const days = customer?.credit_days;
    setDueDate(customerId && days ? addDays(invoiceDate, days) : "");
  }, [customerId, customer?.credit_days, invoiceDate, dueTouched]);

  function chooseChallan(id: string) {
    setDeliveryId(id);
    const c = (challans ?? []).find((x) => x.id === id);
    if (c) { setCustomerId(c.customer_id); setSoId(c.sales_order_id); }
    else setSoId("");
  }
  // "Create Invoice" on a packing list opens this with that list chosen.
  const [presetDone, setPresetDone] = useState(!presetDelivery);
  useEffect(() => {
    if (presetDone || !challans || mode === "pls") return;
    setPresetDone(true);
    if (openChallans.some((c) => c.id === presetDelivery)) chooseChallan(presetDelivery);
    else setError("That packing list is already billed, or its order form was billed whole.");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [challans, presetDone]);
  function chooseOrder(id: string) {
    setSoId(id);
    const o = orderById.get(id);
    if (o) setCustomerId(o.customer_id);
  }
  function chooseCustomer(id: string) {
    setCustomerId(id);
    if (challan && challan.customer_id !== id) { setDeliveryId(""); if (mode === "challan") setSoId(""); }
    if (mode === "order" && order && order.customer_id !== id) setSoId("");
  }
  function chooseMode(m: "pls" | "challan" | "order") {
    setMode(m); setDeliveryId(""); setSoId(""); setError("");
  }

  const amounts = mode === "challan"
    ? (challan ? challanAmounts(challan, orderById.get(challan.sales_order_id)) : null)
    : (order ? {
        taxable: n(order.taxable_amount), cgst: n(order.cgst_amount), sgst: n(order.sgst_amount), igst: n(order.igst_amount), total: n(order.total_amount),
        roundOff: Math.round((n(order.total_amount) - n(order.taxable_amount) - n(order.cgst_amount) - n(order.sgst_amount) - n(order.igst_amount)) * 100) / 100,
      } : null);
  const billedFrom = mode === "challan" ? challan?.delivery_date : order?.order_date;

  const problem =
    mode === "challan" && !deliveryId ? "Choose the packing list to bill."
    : mode === "order" && !soId ? "Choose the sales order to bill."
    : !invoiceDate ? "Enter the invoice date."
    : billedFrom && invoiceDate < billedFrom ? `The invoice date can't be before the ${mode === "challan" ? "packing list" : "order"} date (${formatDate(billedFrom)}).`
    : dueDate && dueDate < invoiceDate ? "The due date can't be before the invoice date."
    : "";

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/invoices", {
        customer_id: customerId || null,
        sales_order_id: soId || null,
        delivery_id: mode === "challan" ? deliveryId || null : null,
        invoice_date: invoiceDate,
        due_date: dueDate || null,
        notes: notes.trim() || null,
      }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["invoices"] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/invoices/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The invoice could not be saved.")),
  });

  const challanOptions = openChallans
    .filter((c) => !customerId || c.customer_id === customerId)
    .map((c) => ({
      value: c.id,
      label: `${c.delivery_number} · ${c.sales_order_po || c.sales_order_number || "—"} · ${c.customer_name ?? ""}`,
      meta: `${formatDate(c.delivery_date)}${c.purpose !== "sale" ? ` · ${PURPOSE_LABEL[c.purpose] ?? c.purpose}` : ""}`,
    }));
  const orderOptions = openOrders
    .filter((o) => !customerId || o.customer_id === customerId)
    .map((o) => ({
      value: o.id,
      label: `${o.order_number} · ${o.customer_name ?? ""}`,
      meta: `${formatDate(o.order_date)} · ${formatRupees(o.total_amount)}`,
    }));

  const modeSwitch = (
    <div className="flex gap-1 p-1 bg-muted/50 rounded-lg w-fit" role="radiogroup" aria-label="What this invoice bills">
      {([["pls", "Packing lists"], ["order", "A whole order form"]] as const).map(([v, l]) => (
        <button key={v} type="button" role="radio" aria-checked={mode === v} onClick={() => chooseMode(v)}
          className={`px-3 py-1 rounded-md text-xs font-semibold ${mode === v ? "bg-card shadow-sm text-foreground" : "text-muted-foreground"}`}>
          {l}
        </button>
      ))}
    </div>
  );

  if (mode === "pls") {
    return (
      <ModalShell onClose={onClose} maxWidth="max-w-6xl">
        <div className="flex items-center justify-between gap-4 px-5 py-4 border-b">
          <h2 className="font-semibold text-base">New Invoice</h2>
          {modeSwitch}
          <button onClick={onClose} aria-label="Close" className="ml-auto text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <InvoiceFromPackingLists onClose={onClose} presetDelivery={presetDelivery} />
      </ModalShell>
    );
  }

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-lg">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Invoice</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-3"
        onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}
      >
        <div>
          <span className="text-xs font-medium text-muted-foreground">Bill</span>
          <div className="mt-1">{modeSwitch}</div>
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Customer</label>
          {quickCustomer.modal}
          <SearchableSelect
            onCreate={quickCustomer.onCreate}
            createNoun="customer"
            value={customerId}
            onChange={chooseCustomer}
            placeholder="Any customer…"
            accent={INDIGO}
            clearable
            options={(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name }))}
          />
        </div>
        {mode === "challan" ? (
          <div>
            <label className="text-xs font-medium text-muted-foreground">Packing List *</label>
            <SearchableSelect
              value={deliveryId}
              onChange={chooseChallan}
              placeholder="Select packing list…"
              accent={INDIGO}
              options={challanOptions}
            />
            {challans && challanOptions.length === 0 && (
              <p className="mt-1 text-xs text-muted-foreground">
                {customerId ? "No packing lists left to invoice for this customer." : "No packing lists left to invoice."}
              </p>
            )}
            {challan && (
              <p className="mt-1 text-xs text-muted-foreground">
                Buyer PO {challan.sales_order_po || challan.sales_order_number} · packed {formatDate(challan.delivery_date)}
              </p>
            )}
          </div>
        ) : (
          <div>
            <label className="text-xs font-medium text-muted-foreground">Order Form *</label>
            <SearchableSelect
              value={soId}
              onChange={chooseOrder}
              placeholder="Select order…"
              accent={INDIGO}
              options={orderOptions}
            />
            <p className="mt-1 text-xs text-muted-foreground">Bills every line of the order form. Order forms already billed by packing list aren&apos;t listed.</p>
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Invoice Date *</label>
            <DatePicker value={invoiceDate} onChange={(v) => setInvoiceDate(v)} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Due Date</label>
            <DatePicker value={dueDate} onChange={(v) => { setDueTouched(true); setDueDate(v); }} />
            {!dueTouched && customer?.credit_days ? (
              <p className="mt-1 text-[11px] text-muted-foreground">{customer.credit_days} days&apos; credit</p>
            ) : null}
          </div>
        </div>
        {amounts && (
          <div className="rounded-lg border bg-muted/30 px-4 py-3 text-sm space-y-1" aria-label="Amount to bill">
            <div className="flex justify-between"><span className="text-muted-foreground">Taxable</span><span>{formatRupees(amounts.taxable)}</span></div>
            {amounts.igst > 0
              ? <div className="flex justify-between"><span className="text-muted-foreground">IGST</span><span>{formatRupees(amounts.igst)}</span></div>
              : <>
                  <div className="flex justify-between"><span className="text-muted-foreground">CGST</span><span>{formatRupees(amounts.cgst)}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">SGST</span><span>{formatRupees(amounts.sgst)}</span></div>
                </>}
            {amounts.roundOff !== 0 && (
              <div className="flex justify-between"><span className="text-muted-foreground">Round off</span><span>{formatRupees(amounts.roundOff)}</span></div>
            )}
            <div className="flex justify-between font-semibold border-t pt-1"><span>Total</span><span>{formatRupees(amounts.total)}</span></div>
          </div>
        )}
        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="inv-notes">Notes</label>
          <textarea id="inv-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        </div>
        {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Create Invoice"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function InvoicesPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [presetDelivery, setPresetDelivery] = useState("");

  // "Create Invoice" on a packing list links here with ?delivery=<id>.
  useEffect(() => {
    const d = new URLSearchParams(window.location.search).get("delivery");
    if (d) { setPresetDelivery(d); setShowAdd(true); }
  }, []);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["invoices", "all"],
    queryFn: () => fetchAll<Invoice>("/sales/invoices"),
  });

  const today = localToday();
  const all = useMemo<Row[]>(() => (data ?? []).map((i) => {
    const balance = n(i.balance_amount);
    return {
      ...i, total: n(i.total_amount), paid: n(i.paid_amount), balance,
      overdue: i.status !== "cancelled" && balance > 0 && !!i.due_date && i.due_date < today,
    };
  }), [data, today]);

  const matches = (r: Row, f: string) => !f || (f === "overdue" ? r.overdue : r.status === f);
  const counts = useMemo(() => Object.fromEntries(STATUS_FILTERS.map((f) => [f.value, all.filter((r) => matches(r, f.value)).length])), [all]);

  const rows = useMemo(() => {
    const s = search.trim().toLowerCase();
    return all
      .filter((r) => matches(r, statusFilter))
      .filter((r) => !s || [r.invoice_number, r.customer_name, r.sales_order_number, r.delivery_number]
        .some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [all, statusFilter, search]);

  const emptyMessage = search.trim()
    ? `No invoices match "${search.trim()}".`
    : statusFilter ? `No ${STATUS_FILTERS.find((f) => f.value === statusFilter)?.label.toLowerCase()} invoices.`
    : "No invoices yet. Use New Invoice to bill a packing list.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && (!presetDelivery || data) && (
        <AddInvoiceModal invoices={data ?? []} presetDelivery={presetDelivery}
          onClose={() => { setShowAdd(false); setPresetDelivery(""); }} />
      )}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / INVOICES</p>
          <h1 className="text-2xl font-bold tracking-tight">Invoices</h1>
          <p className="text-sm text-muted-foreground mt-1">GST invoices — track payments and outstanding balances.</p>
        </div>
        <div className="flex items-center gap-2">
        <Can perm="sales.view"><BulkPdfButton kinds={["invoices"]} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium border border-border hover:bg-muted" /></Can>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: INDIGO }}
        >
          <Plus className="h-4 w-4" /> New Invoice
        </button></Can>
        </div>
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
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL INVOICES</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search invoice, customer, order, challan"
            aria-label="Search invoices"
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
            onRowClick={(row) => router.push(`/sales/invoices/${row.id}`)}
            emptyMessage={emptyMessage}
            error={isError ? parseApiError(error, "The invoices could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
