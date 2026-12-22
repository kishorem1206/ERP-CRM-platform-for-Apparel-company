"use client";
import { useRouter } from "next/navigation";
import { BulkPdfButton } from "@/components/shared/bulk-pdf";
import { useEffect, useMemo, useRef, useState } from "react";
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
import { SalesLinesEditor, boxesFor, emptyLine, fetchAll, lineProblem, linePayload, lineTotals, localToday, useSalesMasters } from "@/components/sales/sales-lines";
import { SkuPicker } from "@/components/sales/sku-picker";
import { OrderCharges, chargePayload, chargeProblem } from "@/components/sales/order-charges";
import { OrderImport } from "@/components/sales/order-import";
import type { ImportChoice } from "@/components/sales/order-import";
import { uploadAttachment } from "@/components/shared/attachments";
import type { ChargeRow } from "@/components/sales/order-charges";
import type { PickedRow } from "@/components/sales/sku-picker";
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
  total_qty: string;
  total_boxes: string;
  invoiced_amount: string | null;
  items: { quantity: string; delivered_qty: string }[];
};
type Row = SalesOrder & { form_no: string; total: number; qty: number; boxes: number; delivered_pct: number; billed: string };

interface FormAddress { id: string; address_type: string; text: string; state: string | null; state_code: number | null; is_default: boolean }
interface OrderTotals {
  lines: { order_discount_amount: string; taxable_amount: string; tax_amount: string; total_amount: string }[];
  charges: string[]; charge_names: string[];
  subtotal: string; discount_amount: string; charges_amount: string; taxable_amount: string;
  cgst_amount: string; sgst_amount: string; igst_amount: string; round_off: string; total_amount: string;
  /** Only for users with inventory.value. */
  costs?: OrderCosts | null;
}
export interface OrderCosts {
  lines: { unit_cost: string | null; source: string | null; cost_amount: string | null; margin: string | null; margin_pct: string | null; below_cost: boolean }[];
  cost_amount: string; sale_amount: string; margin: string; margin_pct: string | null; unknown_lines: number; below_cost_lines: number;
}

interface FormContext {
  company_state_code: number | null;
  price_list_id: string | null;
  price_list_name: string | null;
  agent_id: string | null;
  agent_commission_pct: string | null;
  addresses: FormAddress[];
  ship_to_address_id: string | null;
  intrastate: boolean;
  transport_name: string | null;
  destination: string | null;
  unpaid_balance: string;
  credit_limit: string;
  agents: { id: string; name: string }[];
}

// "Processing" is never set by anything, so it isn't offered as a filter.
const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Confirmed", value: "confirmed" },
  { label: "Partial", value: "partial" },
  { label: "Completed", value: "completed" },
  { label: "Cancelled", value: "cancelled" },
];

const num = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 2 });

const columns: Column<Row>[] = [
  {
    key: "form_no", header: "Buyer PO No.", sortable: true,
    render: (row) => (
      <div>
        <div className="font-medium">{row.form_no}</div>
        {row.customer_po_number && <div className="text-[11px] text-muted-foreground">{row.order_number}</div>}
      </div>
    ),
  },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "order_date", header: "Created", sortable: true, render: (row) => formatDate(row.order_date) },
  { key: "expected_delivery", header: "Due", sortable: true, render: (row) => (row.expected_delivery ? formatDate(row.expected_delivery) : "—") },
  { key: "qty", header: "Qty", sortable: true, className: "text-right", render: (row) => num(row.qty) },
  { key: "boxes", header: "Boxes", sortable: true, className: "text-right", render: (row) => (row.boxes ? num(row.boxes) : "—") },
  { key: "delivered_pct", header: "Packed", sortable: true, className: "text-right", render: (row) => `${row.delivered_pct}%` },
  { key: "billed", header: "Invoiced", sortable: true, render: (row) => row.billed },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.status} /> },
  { key: "total", header: "Net Total", sortable: true, className: "text-right", render: (row) => formatRupees(row.total) },
];

const inputCls = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const labelCls = "text-xs font-medium text-muted-foreground";

/** Intrastate (CGST + SGST) unless both states are known and differ - the server's rule. */
function sameState(companyState: number | null | undefined, address: FormAddress | undefined) {
  if (companyState == null || !address || address.state_code == null) return true;
  return Number(companyState) === Number(address.state_code);
}

// ── Order form ────────────────────────────────────────────────────────────────
function OrderFormModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [customerId, setCustomerId] = useState("");
  const [buyerPo, setBuyerPo] = useState("");
  const [orderDate, setOrderDate] = useState(localToday());
  const [dueDate, setDueDate] = useState("");
  const [shipTo, setShipTo] = useState("");
  const [priceListId, setPriceListId] = useState("");
  const [agentId, setAgentId] = useState("");
  const [commission, setCommission] = useState("");
  const [transport, setTransport] = useState("");
  const [destination, setDestination] = useState("");
  const [intrastate, setIntrastate] = useState(true);
  const [notes, setNotes] = useState("");
  const [customerPoQuantity, setCustomerPoQuantity] = useState("");
  const [poTolerancePct, setPoTolerancePct] = useState("5");
  const [tab, setTab] = useState<"items" | "entries" | "other" | "notes">("items");
  const [items, setItems] = useState<SalesLine[]>([emptyLine()]);
  const [charges, setCharges] = useState<ChargeRow[]>([]);
  const [received, setReceived] = useState("");
  const [receiptMode, setReceiptMode] = useState("cash");
  const [receiptRef, setReceiptRef] = useState("");
  const [error, setError] = useState("");
  const [picking, setPicking] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);

  // Lines from "Import buyer order" are added as the buyer wrote them (one
  // line per row); the PO number and date are taken when chosen.
  const addImported = (c: ImportChoice) => {
    setItems((prev) => [
      ...prev.filter((it) => it.product_id),
      ...c.lines.map((l) => {
        const buyer = c.useBuyerRates && l.file_rate != null;
        return {
          ...emptyLine(),
          product_id: l.product_id, variant_id: l.variant_id ?? "", unit_id: l.unit_id ?? "",
          quantity: String(Number(l.quantity)),
          unit_price: buyer ? String(Number(l.file_rate)) : l.rate_source === "not_found" ? "0" : String(Number(l.rate)),
          price_source: buyer || l.rate_source === "not_found" ? "" : l.rate_source,
          gst_rate: l.gst_rate != null ? String(Number(l.gst_rate)) : "0",
          hsn_code: l.hsn_code ?? "",
          pieces_per_box: l.pieces_per_box, boxes: boxesFor(Number(l.quantity), l.pieces_per_box),
        };
      }),
    ]);
    if (c.poNumber) setBuyerPo(c.poNumber);
    if (c.poDate) setOrderDate(c.poDate);
    setImportFile(c.file);
    setImporting(false);
  };

  // Rows from "Select products": the same SKU adds to its line's quantity;
  // new SKUs become lines with the rate, HSN, GST and pieces per box shown.
  const addPicked = (rows: PickedRow[]) => {
    setItems((prev) => {
      const next = prev.filter((it) => it.product_id);
      for (const r of rows) {
        const at = next.findIndex((it) => !it.is_free && it.product_id === r.product_id && (it.variant_id || null) === (r.variant_id || null));
        if (at >= 0) {
          const q = (Number(next[at].quantity) || 0) + r.quantity;
          next[at] = { ...next[at], quantity: String(q), ...(next[at].boxes_typed ? {} : { boxes: boxesFor(q, next[at].pieces_per_box) }) };
        } else {
          next.push({
            ...emptyLine(),
            product_id: r.product_id, variant_id: r.variant_id ?? "", unit_id: r.unit_id ?? "",
            quantity: String(r.quantity),
            unit_price: r.rate_source === "not_found" ? "0" : String(Number(r.rate)),
            price_source: r.rate_source === "not_found" ? "" : r.rate_source,
            gst_rate: r.gst_rate != null ? String(Number(r.gst_rate)) : "0",
            hsn_code: r.hsn_code ?? "",
            pieces_per_box: r.pieces_per_box, boxes: boxesFor(r.quantity, r.pieces_per_box),
          });
        }
      }
      return next.length ? next : [emptyLine()];
    });
    setPicking(false);
  };

  const quickCustomer = useQuickCustomer();
  const { customers, products, units, productById } = useSalesMasters();
  const { data: priceLists } = useQuery({
    queryKey: ["price-lists"],
    queryFn: () => api.get("/sales/price-lists").then((r) => r.data),
    select: (d) => (d?.data ?? []) as { id: string; name: string; kind?: string }[],
  });
  const { data: ctx, isFetching: ctxLoading } = useQuery({
    queryKey: ["order-form-context", customerId],
    queryFn: () => api.get("/sales/orders/form-context", { params: { customer_id: customerId } }).then((r) => r.data.data as FormContext),
    enabled: !!customerId,
  });

  // A customer's defaults fill the form once, when it is picked.
  const filledFor = useRef("");
  useEffect(() => {
    if (!ctx || !customerId || filledFor.current === customerId) return;
    filledFor.current = customerId;
    setShipTo(ctx.ship_to_address_id ?? "");
    setIntrastate(ctx.intrastate);
    setPriceListId(ctx.price_list_id ?? "");
    setAgentId(ctx.agent_id ?? "");
    setCommission(ctx.agent_id && ctx.agent_commission_pct != null ? String(Number(ctx.agent_commission_pct)) : "");
    setTransport(ctx.transport_name ?? "");
    setDestination(ctx.destination ?? "");
  }, [ctx, customerId]);

  const pickShipTo = (v: string) => {
    setShipTo(v);
    if (ctx) setIntrastate(sameState(ctx.company_state_code, ctx.addresses.find((a) => a.id === v)));
  };

  const tol = Number(poTolerancePct);
  const comm = commission.trim() === "" ? null : Number(commission);
  const problem = !customerId ? "Pick a customer"
    : !buyerPo.trim() ? "Enter the buyer's PO number"
    : !orderDate ? "Pick the create date"
    : dueDate && dueDate < orderDate ? "Due date can't be before the create date"
    : comm != null && !(comm >= 0 && comm <= 100) ? "Commission must be 0–100%"
    : customerPoQuantity && !(Number(customerPoQuantity) > 0) ? "PO quantity must be more than 0"
    : poTolerancePct.trim() === "" || !(tol >= 0 && tol <= 100) ? "Tolerance must be 0–100%"
    : items.map((it, i) => lineProblem(it, i + 1)).find(Boolean)
      ?? charges.map((c, i) => chargeProblem(c, i + 1)).find(Boolean)
      ?? (received.trim() !== "" && !(Number(received) > 0) ? "Received amount must be more than 0" : "");

  // The totals come from the server, worked out exactly as saving would
  // (entries spread over the lines, coupons checked, free lines, round-off).
  const linesOk = !items.some((it, i) => lineProblem(it, i + 1));
  const chargesOk = !charges.some((c, i) => chargeProblem(c, i + 1));
  const totalsBody = linesOk && chargesOk
    ? JSON.stringify({ items: items.map(linePayload), charges: charges.map(chargePayload), intrastate })
    : "";
  const [debouncedBody, setDebouncedBody] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebouncedBody(totalsBody), 300);
    return () => clearTimeout(t);
  }, [totalsBody]);
  const totalsQ = useQuery({
    queryKey: ["order-form-totals", debouncedBody],
    queryFn: () => api.post("/sales/orders/totals", JSON.parse(debouncedBody)).then((r) => r.data.data as OrderTotals),
    enabled: !!debouncedBody,
    retry: false,
    staleTime: 60_000,
  });
  const totals = debouncedBody === totalsBody ? totalsQ.data : undefined;
  const totalsError = debouncedBody && debouncedBody === totalsBody && totalsQ.error
    ? parseApiError(totalsQ.error, "The totals could not be worked out.") : "";
  const tooMuch = totals && received.trim() !== "" && Number(received) > Number(totals.total_amount)
    ? `Received amount can't be more than the net total (${formatRupees(Number(totals.total_amount))})` : "";
  const blocker = problem || totalsError || tooMuch;

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/orders", {
        customer_id: customerId,
        customer_po_number: buyerPo.trim(),
        order_date: orderDate,
        expected_delivery: dueDate || null,
        ship_to_address_id: shipTo || null,
        price_list_id: priceListId || null,
        agent_id: agentId || null,
        agent_commission_pct: agentId ? comm : null,
        transport_name: transport.trim() || null,
        destination: destination.trim() || null,
        intrastate,
        notes: notes.trim() || null,
        customer_po_quantity: customerPoQuantity ? Number(customerPoQuantity) : null,
        po_tolerance_pct: tol,
        items: items.map(linePayload),
        charges: charges.map(chargePayload),
        ...(received.trim() !== "" ? {
          received_amount: Number(received), receipt_mode: receiptMode, receipt_reference: receiptRef.trim() || null,
        } : {}),
      }),
    onMutate: () => setError(""),
    onSuccess: async (res) => {
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      qc.invalidateQueries({ queryKey: ["order-form-context"] });
      const id = res.data?.data?.id;
      if (!id) { onClose(); return; }
      // The buyer's file goes with the saved order form; if it can't be
      // attached, the order page says so (the order itself is saved).
      let note = "";
      if (importFile) {
        try { await uploadAttachment("sales_order", id, importFile); }
        catch (e) { note = `?attach_error=${encodeURIComponent(parseApiError(e, "the file could not be attached"))}`; }
      }
      router.push(`/sales/orders/${id}${note}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The order form could not be saved.")),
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

  const filled = items.filter((it) => it.product_id);
  const totalQty = filled.reduce((s, it) => s + (Number(it.quantity) || 0), 0);
  const totalBoxes = filled.reduce((s, it) => s + (Number(it.boxes) || 0), 0);
  const estimate = filled.reduce((s, it) => { const t = lineTotals(it, intrastate); return s + t.taxable + t.tax; }, 0);
  const unpaid = Number(ctx?.unpaid_balance ?? 0);
  // A warning only: the order still saves over the customer's credit limit.
  const creditLimit = Number(ctx?.credit_limit ?? 0);
  const orderTotal = totals ? Number(totals.total_amount) : estimate;
  const overCredit = creditLimit > 0 && filled.length > 0 && unpaid + orderTotal > creditLimit
    ? `Over the credit limit: unpaid ${formatRupees(unpaid)} + this order ${formatRupees(orderTotal)} = ${formatRupees(unpaid + orderTotal)}, limit ${formatRupees(creditLimit)}`
    : "";
  const listOptions = (priceLists ?? []).map((l) => ({ value: l.id, label: l.name, meta: l.kind === "retail" ? "Retail" : "Wholesale" }));
  if (ctx?.price_list_id && !listOptions.some((o) => o.value === ctx.price_list_id)) {
    listOptions.push({ value: ctx.price_list_id, label: ctx.price_list_name ?? "Customer's list", meta: "Customer's list" });
  }

  const TABS = [
    ["items", `Items${filled.length ? ` (${filled.length})` : ""}`],
    ["entries", `Other entries${charges.length || received ? ` (${charges.length + (received ? 1 : 0)})` : ""}`],
    ["other", "Other details"], ["notes", "Notes"],
  ] as const;

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-6xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Order Form</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!blocker) mut.mutate(); }}
      >
        <div className="grid grid-cols-4 gap-3">
          {/* First row on its own 12 columns, so both dates show the full year. */}
          <div className="col-span-4 grid grid-cols-12 gap-3">
          <div className="col-span-5">
            <label className={labelCls}>Customer *</label>
            {quickCustomer.modal}
            <SearchableSelect
              onCreate={quickCustomer.onCreate}
              createNoun="customer"
              value={customerId}
              onChange={(v) => { setCustomerId(v); if (!v) filledFor.current = ""; }}
              placeholder="Select customer…"
              accent={BLUE}
              options={[
                { value: "", label: "Select customer…" },
                ...(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name, meta: c.code })),
              ]}
            />
            {customerId && ctx && !ctxLoading && (
              <p className={`text-[11px] mt-1 ${unpaid > 0 ? "text-amber-600" : "text-emerald-600"}`}>
                {unpaid > 0 ? `Unpaid invoices ${formatRupees(unpaid)}` : "No unpaid invoices"}
              </p>
            )}
          </div>
          <label className="block col-span-3">
            <span className={labelCls}>Buyer PO No. *</span>
            <input value={buyerPo} maxLength={100} onChange={(e) => setBuyerPo(e.target.value)}
              placeholder="The buyer's order number" className={inputCls} />
          </label>
          <div className="col-span-4 grid grid-cols-2 gap-2">
            <div>
              <label className={labelCls}>Create Date *</label>
              <DatePicker value={orderDate} onChange={(v) => setOrderDate(v)} required />
            </div>
            <div>
              <label className={labelCls}>Due Date</label>
              <DatePicker value={dueDate} onChange={(v) => setDueDate(v)} />
            </div>
          </div>
          </div>

          <div className="col-span-2">
            <label className={labelCls}>Ship To</label>
            <SearchableSelect
              value={shipTo}
              onChange={pickShipTo}
              disabled={!customerId}
              placeholder={customerId ? (ctx?.addresses.length ? "Same as billing" : "No addresses on this customer") : "Pick a customer first"}
              accent={BLUE}
              options={[
                { value: "", label: "Same as billing" },
                ...(ctx?.addresses ?? []).map((a) => ({
                  value: a.id, label: a.text || "(no address lines)",
                  meta: [a.address_type === "shipping" ? "Shipping" : "Billing", a.state].filter(Boolean).join(" · "),
                })),
              ]}
            />
          </div>
          <div>
            <label className={labelCls}>Price List</label>
            <SearchableSelect
              value={priceListId}
              onChange={setPriceListId}
              placeholder="Customer / product prices"
              accent={BLUE}
              options={[{ value: "", label: "Customer / product prices" }, ...listOptions]}
            />
          </div>
          <div className="flex items-end pb-1.5">
            <label className="flex items-center gap-2 text-sm cursor-pointer">
              <input type="checkbox" checked={!intrastate} onChange={(e) => setIntrastate(!e.target.checked)} className="rounded border-input" />
              IGST (interstate)
            </label>
          </div>

          <div>
            <label className={labelCls}>Agent</label>
            <SearchableSelect
              value={agentId}
              onChange={(v) => { setAgentId(v); if (!v) setCommission(""); }}
              placeholder="Direct (no agent)"
              accent={BLUE}
              options={[
                { value: "", label: "Direct (no agent)" },
                ...(ctx?.agents ?? []).map((a) => ({ value: a.id, label: a.name })),
              ]}
            />
          </div>
          <label className="block">
            <span className={labelCls}>Commission %</span>
            <input type="number" min="0" max="100" step="0.01" value={commission} disabled={!agentId}
              onChange={(e) => setCommission(e.target.value)} className={`${inputCls} disabled:opacity-50`} />
          </label>
          <label className="block">
            <span className={labelCls}>Transport</span>
            <input value={transport} maxLength={150} onChange={(e) => setTransport(e.target.value)} className={inputCls} />
          </label>
          <label className="block">
            <span className={labelCls}>Goods To (destination)</span>
            <input value={destination} maxLength={150} onChange={(e) => setDestination(e.target.value)} className={inputCls} />
          </label>
        </div>

        <div role="tablist" className="flex items-center gap-1 border-b">
          {TABS.map(([key, label]) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={`px-3 py-2 text-xs font-semibold -mb-px border-b-2 ${tab === key ? "border-[#0049A7] text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
              {label}
            </button>
          ))}
        </div>

        <div hidden={tab !== "items"}>
          {importing && (
            <OrderImport customerId={customerId} priceListId={priceListId} orderDate={orderDate} currentPo={buyerPo} accent={BLUE}
              onAdd={addImported} onClose={() => setImporting(false)} />
          )}
          {picking && (
            <SkuPicker customerId={customerId} priceListId={priceListId} onDate={orderDate} accent={BLUE}
              onAdd={addPicked} onClose={() => setPicking(false)} />
          )}
          <SalesLinesEditor
            items={items} setItems={setItems} customerId={customerId} priceListId={priceListId} onDate={orderDate} intrastate={intrastate}
            accent={BLUE} products={products} units={units} productById={productById} showBoxes allowFree hideSummary
            actions={
              <>
                {importFile && <span className="text-[11px] text-muted-foreground">Imported from {importFile.name}</span>}
                <button type="button" onClick={() => setImporting(true)} disabled={!customerId}
                  title={customerId ? undefined : "Pick a customer first"}
                  className="text-xs font-semibold px-2.5 py-1 rounded border border-input hover:bg-muted disabled:opacity-50">
                  Import buyer order
                </button>
                <button type="button" onClick={() => setPicking(true)}
                  className="text-xs font-semibold px-2.5 py-1 rounded border border-[#0049A7] text-[#0049A7] hover:bg-[#0049A7]/5">
                  Select products
                </button>
              </>
            }
            onLineSettled={runStockCheck}
            qtyExtra={(it) => it.stock_check && (
              <p className={`text-[10px] mt-0.5 leading-tight ${it.stock_check.can_fulfill ? "text-muted-foreground" : "text-amber-600"}`}>
                {Number(it.stock_check.available_stock).toLocaleString("en-IN")} avail · {Number(it.stock_check.committed_quantity).toLocaleString("en-IN")} committed
              </p>
            )}
          />
        </div>

        <div hidden={tab !== "entries"} className="space-y-4">
          <OrderCharges charges={charges} setCharges={setCharges} applied={totals?.charges} accent={BLUE} />
          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">Received with the order</p>
            <div className="grid grid-cols-3 gap-3 max-w-xl">
              <label className="block">
                <span className={labelCls}>Received Amount</span>
                <input type="number" min="0" step="0.01" value={received} onChange={(e) => setReceived(e.target.value)} className={inputCls} />
              </label>
              <div>
                <label className={labelCls}>Mode</label>
                <SearchableSelect value={receiptMode} onChange={(v) => setReceiptMode(v || "cash")} accent={BLUE} placeholder="Mode…"
                  disabled={!received.trim()}
                  options={[["cash", "Cash"], ["upi", "UPI"], ["neft", "NEFT"], ["rtgs", "RTGS"], ["cheque", "Cheque"], ["other", "Other"]]
                    .map(([value, label]) => ({ value, label }))} />
              </div>
              <label className="block">
                <span className={labelCls}>Reference</span>
                <input value={receiptRef} maxLength={100} disabled={!received.trim()} placeholder="UTR / cheque no."
                  onChange={(e) => setReceiptRef(e.target.value)} className={`${inputCls} disabled:opacity-50`} />
              </label>
            </div>
            <p className="text-[11px] text-muted-foreground mt-1">Saved as a receipt against this order form; it settles the order&apos;s invoice.</p>
          </div>
        </div>

        <div hidden={tab !== "other"} className="space-y-2">
          <p className="text-xs text-muted-foreground">If the buyer&apos;s PO states a total quantity, the order must stay within the tolerance of it.</p>
          <div className="grid grid-cols-3 gap-3 max-w-xl">
            <label className="block">
              <span className={labelCls}>PO Quantity</span>
              <input type="number" min="0" step="any" value={customerPoQuantity} onChange={(e) => setCustomerPoQuantity(e.target.value)} className={inputCls} />
            </label>
            <label className="block">
              <span className={labelCls}>Tolerance %</span>
              <input type="number" min="0" max="100" step="0.1" value={poTolerancePct} onChange={(e) => setPoTolerancePct(e.target.value)} className={inputCls} />
            </label>
          </div>
          {customerPoQuantity && Number(customerPoQuantity) > 0 && (
            <p className="text-[11px] text-muted-foreground">
              The order&apos;s total quantity ({num(totalQty)}) must stay within ±{poTolerancePct || 0}% of {customerPoQuantity}.
            </p>
          )}
        </div>

        <div hidden={tab !== "notes"}>
          <label className="block">
            <span className={labelCls}>Notes</span>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={4} maxLength={5000}
              className={`${inputCls} resize-none`} />
          </label>
        </div>

        <div className="flex flex-wrap items-end justify-between gap-3 border-t pt-3">
          <div className="text-xs text-muted-foreground tabular-nums space-y-1" aria-label="Order totals">
            <p>
              Count <span className="font-semibold text-foreground">{filled.length}</span> · Qty{" "}
              <span className="font-semibold text-foreground">{num(totalQty)}</span>
              {totalBoxes > 0 && <> · Boxes <span className="font-semibold text-foreground">{num(totalBoxes)}</span></>}
            </p>
            {totals ? (
              <p>
                Sub Total <span className="text-foreground">{formatRupees(Number(totals.subtotal))}</span>
                {Number(totals.discount_amount) > 0 && <> · Discount <span className="text-emerald-700">− {formatRupees(Number(totals.discount_amount))}</span></>}
                {Number(totals.charges_amount) > 0 && <> · Charges <span className="text-foreground">+ {formatRupees(Number(totals.charges_amount))}</span></>}
                {" "}· Tax <span className="text-foreground">{formatRupees(Number(totals.cgst_amount) + Number(totals.sgst_amount) + Number(totals.igst_amount))}</span>
                {" "}· Round Off <span className="text-foreground">{formatRupees(Number(totals.round_off))}</span>
                {" "}· Net Total <span className="font-semibold text-foreground text-sm">{formatRupees(Number(totals.total_amount))}</span>
              </p>
            ) : null}
            {totals?.costs && (
              <p aria-label="Cost and margin">
                Cost <span className="text-foreground">{formatRupees(Number(totals.costs.cost_amount))}</span>
                {" "}· Margin <span className={`font-semibold ${Number(totals.costs.margin) < 0 ? "text-destructive" : "text-foreground"}`}>
                  {formatRupees(Number(totals.costs.margin))}{totals.costs.margin_pct != null && ` (${Number(totals.costs.margin_pct)}%)`}</span>
                {totals.costs.below_cost_lines > 0 && (
                  <span className="text-destructive"> · Below cost: {totals.costs.lines.map((l, i) => l.below_cost ? `line ${i + 1}${productById.get(items[i]?.product_id)?.name ? ` (${productById.get(items[i].product_id)!.name})` : ""}` : null).filter(Boolean).join(", ")}</span>
                )}
                {totals.costs.unknown_lines > 0 && <> · {totals.costs.unknown_lines} line{totals.costs.unknown_lines > 1 ? "s" : ""} with no cost</>}
              </p>
            )}
            {!totals && (
              <p>Net Total <span className="font-semibold text-foreground">{formatRupees(estimate)}</span>{filled.length > 0 && !totalsError && " (working out…)"}</p>
            )}
            {overCredit && <p role="status" aria-label="Credit limit warning" className="text-amber-700 font-medium">{overCredit}</p>}
          </div>
          <div className="flex items-center gap-3">
            {error ? <p role="alert" className="text-xs text-destructive">{error}</p>
              : problem ? <p className="text-xs text-muted-foreground">{problem}</p>
              : (totalsError || tooMuch) && <p role="alert" className="text-xs text-destructive">{totalsError || tooMuch}</p>}
            <button type="button" onClick={onClose}
              className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button type="submit" disabled={mut.isPending || !!blocker}
              className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
              {mut.isPending ? "Saving…" : "Save Order Form"}
            </button>
          </div>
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
        const total = Number(o.total_amount);
        const invoiced = Number(o.invoiced_amount ?? 0);
        const billed = invoiced <= 0 ? "Not yet" : invoiced + 0.5 >= total ? "Invoiced" : "Part";
        return {
          ...o, form_no: o.customer_po_number || o.order_number, total, billed,
          qty: Number(o.total_qty) || ordered, boxes: Number(o.total_boxes) || 0,
          delivered_pct: ordered > 0 ? Math.round((delivered / ordered) * 100) : 0,
        };
      });
  }, [data, statusFilter, search]);

  const emptyMessage = search.trim()
    ? `No orders match "${search.trim()}".`
    : statusFilter ? `No ${statusFilter} order forms.` : "No order forms yet. Book one from a buyer's PO, or convert an approved quotation.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && <OrderFormModal onClose={() => setShowAdd(false)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / ORDER FORMS</p>
          <h1 className="text-2xl font-bold tracking-tight">Order Forms</h1>
          <p className="text-sm text-muted-foreground mt-1">Buyers&apos; orders booked for the team to pack. Open one to see what is left to send.</p>
        </div>
        <div className="flex items-center gap-2">
        <Can perm="sales.view"><BulkPdfButton kinds={["order-forms"]} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium border border-border hover:bg-muted" /></Can>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: BLUE }}
        >
          <Plus className="h-4 w-4" /> New Order Form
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
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL ORDER FORMS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search buyer PO, customer, order ref"
            aria-label="Search order forms"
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
            error={isError ? parseApiError(error, "The order forms could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
