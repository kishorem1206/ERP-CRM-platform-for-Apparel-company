"use client";
import { useRouter } from "next/navigation";
import { BulkPdfButton } from "@/components/shared/bulk-pdf";
import { useEffect, useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X, Printer } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { fetchAll, localToday } from "@/components/sales/sales-lines";
import { downloadPackingSlip } from "@/components/sales/packing-slip";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";

// ── Palette ───────────────────────────────────────────────────────────────────
const TEAL = "#8174F5";

// ── StatusDot ─────────────────────────────────────────────────────────────────
const STATUS_HEX: Record<string, string> = {
  draft: "#94A3B8", planned: "#0049A7", approved: "#0F78FF",
  in_production: "#8174F5", qc: "#A096F7", packing: "#A096F7",
  completed: "#0F78FF", cancelled: "#1D0DB0",
  pending: "#0049A7", received: "#0F78FF", partial: "#A096F7",
  paid: "#0F78FF", unpaid: "#1D0DB0", overdue: "#1D0DB0",
  sent: "#0F78FF", confirmed: "#0F78FF", delivered: "#0F78FF",
  converted: "#0F78FF", domestic: "#0049A7", export: "#0049A7",
  dispatched: "#8174F5",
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
type Delivery = Record<string, unknown> & {
  id: string;
  delivery_number: string;
  sales_order_number: string | null;
  sales_order_po: string | null;
  destination: string | null;
  customer_name: string | null;
  delivery_date: string;
  purpose: string;
  transporter: string | null;
  lr_number: string | null;
  vehicle_number: string | null;
  invoiced?: boolean | null;
  status: string;
  items: { quantity: string }[];
};
type Row = Delivery & { pieces: number };

interface SOItemOut {
  id: string;
  is_free?: boolean;
  pieces_per_box?: number | null;
  product_id: string;
  variant_id: string | null;
  unit_id: string;
  quantity: string;
  delivered_qty: string;
  unit_price: string;
  product_name?: string;
  sku?: string | null;
}
interface SODetail {
  id: string; order_number: string; customer_po_number: string | null; customer_id: string; order_date: string; status: string;
  transport_name: string | null; destination: string | null; items: SOItemOut[];
}
interface OpenForm {
  id: string; order_number: string; customer_po_number: string | null; order_date: string; status: string;
  qty_ordered: string; qty_left: string; boxes_left: string; transport_name: string | null; destination: string | null;
}

interface StockBalanceRow {
  product_id: string;
  variant_id: string | null;
  balance: string;
}

const PURPOSE_OPTIONS = [
  { value: "sale", label: "Sale" },
  { value: "sample", label: "Sample" },
  { value: "job_work_return", label: "Job-work return" },
  { value: "branch_transfer", label: "Branch transfer" },
  { value: "other", label: "Other" },
];
const PURPOSE_LABEL = Object.fromEntries(PURPOSE_OPTIONS.map((o) => [o.value, o.label]));

const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });
const pendingOf = (it: { quantity: string; delivered_qty: string }) => Math.max(Number(it.quantity) - Number(it.delivered_qty), 0);

function PackingSlipButton({ id, number }: { id: string; number: string }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <button
      onClick={(e) => {
        e.stopPropagation();
        setBusy(true); setFailed(false);
        downloadPackingSlip(id, number).catch(() => setFailed(true)).finally(() => setBusy(false));
      }}
      disabled={busy}
      aria-label={`Print packing list ${number}`}
      title={failed ? "The packing list could not be made. Try again." : "Print packing list"}
      className={`p-1.5 rounded-lg hover:bg-muted transition-colors ${failed ? "text-destructive" : "text-muted-foreground hover:text-foreground"}`}
    >
      <Printer className="h-3.5 w-3.5" />
    </button>
  );
}

const columns: Column<Row>[] = [
  { key: "delivery_number", header: "Packing List No.", sortable: true },
  { key: "sales_order_po", header: "Buyer PO", sortable: true, render: (row) => row.sales_order_po || row.sales_order_number || "—" },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "delivery_date", header: "Date", sortable: true, render: (row) => formatDate(row.delivery_date) },
  { key: "purpose", header: "Purpose", sortable: true, render: (row) => PURPOSE_LABEL[row.purpose] ?? row.purpose },
  { key: "pieces", header: "Qty", sortable: true, className: "text-right", render: (row) => qty(row.pieces) },
  { key: "transporter", header: "Transport", sortable: true, render: (row) => row.transporter || "—" },
  { key: "destination", header: "Goods To", sortable: true, render: (row) => row.destination || "—" },
  { key: "lr_number", header: "LR / Vehicle", sortable: true, render: (row) => [row.lr_number, row.vehicle_number].filter(Boolean).join(" · ") || "—" },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.status} /> },
  {
    key: "invoiced", header: "Invoice", sortable: true,
    render: (row) => row.invoiced ? <span className="text-xs font-semibold text-[#0F78FF]">Invoiced</span>
      : row.purpose === "sale" ? <span className="text-xs font-semibold text-amber-700">Pending</span> : "—",
  },
  { key: "id", header: "", className: "w-10", render: (row) => <PackingSlipButton id={row.id} number={row.delivery_number} /> },
];

const input = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

// ── Modal ─────────────────────────────────────────────────────────────────────
// A packing list is made from one of the customer's open order forms: it
// takes what is still left, the user keeps only what is ready to go (change
// the quantity, take lines off, add them back), and saving takes that stock
// out. "Mark the order form completed" closes whatever this list leaves.
function AddDeliveryModal({ onClose, initialSoId = "" }: { onClose: () => void; initialSoId?: string }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [customerId, setCustomerId] = useState("");
  const [soId, setSoId] = useState(initialSoId);
  const [warehouseId, setWarehouseId] = useState("");
  const [deliveryDate, setDeliveryDate] = useState(localToday());
  const [purpose, setPurpose] = useState("sale");
  const [transporter, setTransporter] = useState("");
  const [destination, setDestination] = useState("");
  const [lrNumber, setLrNumber] = useState("");
  const [vehicleNumber, setVehicleNumber] = useState("");
  const [cartonCount, setCartonCount] = useState("");
  const [packageCount, setPackageCount] = useState("");
  const [grossWeight, setGrossWeight] = useState("");
  const [netWeight, setNetWeight] = useState("");
  const [packingMarks, setPackingMarks] = useState("");
  const [notes, setNotes] = useState("");
  const [itemQtys, setItemQtys] = useState<Record<string, string>>({});
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [itemReturnable, setItemReturnable] = useState<Record<string, boolean>>({});
  const [closeRest, setCloseRest] = useState(false);
  const [closeReason, setCloseReason] = useState("");
  const [printAfter, setPrintAfter] = useState(true);
  const [error, setError] = useState("");

  const { data: customers } = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<{ id: string; legal_name: string; code?: string | null }>("/sales/customers"),
  });
  const { data: openForms, isLoading: formsLoading } = useQuery({
    queryKey: ["open-for-packing", customerId],
    queryFn: async () => ((await api.get("/sales/orders/open-for-packing", { params: { customer_id: customerId } })).data.data ?? []) as OpenForm[],
    enabled: !!customerId,
  });
  const { data: warehouses } = useQuery({
    queryKey: ["warehouses-list"],
    queryFn: async () => ((await api.get("/master/warehouses")).data.data ?? []) as { id: string; name: string; is_active?: boolean }[],
  });
  const { data: soDetail, isLoading: soLoading } = useQuery({
    queryKey: ["so-detail", soId],
    queryFn: async () => (await api.get(`/sales/orders/${soId}`)).data.data as SODetail,
    enabled: !!soId,
  });
  const { data: balances, isError: balanceHidden } = useQuery({
    queryKey: ["stock-balance-for-delivery", warehouseId],
    queryFn: async () => ((await api.get("/inventory/balance", { params: { warehouse_id: warehouseId } })).data.data ?? []) as StockBalanceRow[],
    enabled: !!warehouseId,
    retry: false,
  });

  // An order form opened from its own page brings its customer along.
  useEffect(() => {
    if (soDetail && !customerId) setCustomerId(soDetail.customer_id);
  }, [soDetail, customerId]);
  // Transport and destination start from the order form.
  const loadedFor = soDetail?.id;
  useEffect(() => {
    if (!soDetail) return;
    setTransporter(soDetail.transport_name ?? "");
    setDestination(soDetail.destination ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedFor]);

  function pickCustomer(v: string) {
    setCustomerId(v);
    if (soDetail && soDetail.customer_id !== v) pickOrder("");
  }
  function pickOrder(v: string) {
    setSoId(v); setItemQtys({}); setRemoved(new Set()); setItemReturnable({}); setCloseRest(false); setCloseReason("");
    if (!v) { setTransporter(""); setDestination(""); }
  }

  const soItems: SOItemOut[] = soDetail?.items ?? [];
  const leftLines = soItems.filter((it) => pendingOf(it) > 0);
  const onList = leftLines.filter((it) => !removed.has(it.id));
  const offList = leftLines.filter((it) => removed.has(it.id));
  // Stock of the exact SKU (product + variant) in the chosen warehouse.
  const available = (it: SOItemOut): number | null => {
    if (!warehouseId || !balances) return null;
    return balances.filter((b) => b.product_id === it.product_id && (b.variant_id ?? null) === (it.variant_id ?? null))
      .reduce((t, b) => t + Number(b.balance), 0);
  };
  const qtyFor = (it: SOItemOut) => itemQtys[it.id] ?? String(pendingOf(it));
  const packOf = (it: SOItemOut) => { const v = qtyFor(it).trim(); return v === "" ? 0 : Number(v); };
  const boxesOf = (it: SOItemOut) => it.pieces_per_box ? packOf(it) / it.pieces_per_box : null;
  const chosen = onList.filter((it) => packOf(it) > 0);
  const packedQty = chosen.reduce((t, it) => t + packOf(it), 0);
  const packedBoxes = chosen.reduce((t, it) => t + (boxesOf(it) ?? 0), 0);
  const leftAfter = leftLines.reduce((t, it) => t + pendingOf(it), 0) - packedQty;

  const lineIssue = onList.map((it) => {
    const n = packOf(it);
    const name = it.sku ?? it.product_name ?? "A line";
    if (!(n >= 0)) return `${name}: the quantity can't be negative`;
    if (n > pendingOf(it)) return `${name}: only ${qty(pendingOf(it))} left to pack`;
    return "";
  }).find(Boolean);
  const problem = !customerId ? "Pick the customer"
    : !soId ? "Pick the order form to pack"
    : !warehouseId ? "Pick the warehouse the goods leave from"
    : !deliveryDate ? "Pick the packing date"
    : soDetail && deliveryDate < soDetail.order_date ? "The packing date can't be before the order form date"
    : lineIssue ? lineIssue
    : soDetail && chosen.length === 0 ? "Pack a quantity on at least one line"
    : [cartonCount, packageCount, grossWeight, netWeight].some((v) => v !== "" && !(Number(v) >= 0)) ? "Packing figures can't be negative"
    : "";

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/deliveries", {
        sales_order_id: soId,
        warehouse_id: warehouseId,
        delivery_date: deliveryDate,
        purpose,
        transporter: transporter.trim() || null,
        destination: destination.trim() || null,
        lr_number: lrNumber.trim() || null,
        vehicle_number: vehicleNumber.trim() || null,
        carton_count: cartonCount ? Number(cartonCount) : null,
        package_count: packageCount ? Number(packageCount) : null,
        gross_weight: grossWeight ? Number(grossWeight) : null,
        net_weight: netWeight ? Number(netWeight) : null,
        packing_marks: packingMarks.trim() || null,
        notes: notes.trim() || null,
        close_order: closeRest && leftAfter > 0,
        close_reason: closeRest && leftAfter > 0 ? closeReason.trim() || null : null,
        items: chosen.map((it) => ({
          so_item_id: it.id,
          product_id: it.product_id,
          variant_id: it.variant_id,
          quantity: packOf(it),
          returnable: itemReturnable[it.id] ?? true,
        })),
      }),
    onMutate: () => setError(""),
    onSuccess: async (res) => {
      qc.invalidateQueries({ queryKey: ["deliveries"] });
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      qc.invalidateQueries({ queryKey: ["open-for-packing"] });
      qc.invalidateQueries({ queryKey: ["doc-sales-order", soId] });
      qc.invalidateQueries({ queryKey: ["so-deliveries", soId] });
      qc.invalidateQueries({ queryKey: ["so-detail", soId] });
      const saved = res.data?.data as { id?: string; delivery_number?: string } | undefined;
      if (!saved?.id) { onClose(); return; }
      let printFailed = false;
      if (printAfter) await downloadPackingSlip(saved.id, saved.delivery_number ?? "").catch(() => { printFailed = true; });
      router.push(`/sales/deliveries/${saved.id}${printFailed ? "?print_error=1" : ""}`);
    },
    onError: (e: unknown) => {
      const err = (e as { response?: { data?: { error?: { available?: string; shortage?: string } } } })?.response?.data?.error;
      const extra = err && typeof err === "object" && err.shortage && Number(err.shortage) > 0
        ? ` (available: ${qty(err.available ?? 0)}, short by: ${qty(err.shortage)})` : "";
      setError(parseApiError(e, "The packing list could not be saved.") + extra);
    },
  });

  const formOptions = [
    { value: "", label: "Select an order form…" },
    ...(openForms ?? []).map((f) => ({
      value: f.id,
      label: f.customer_po_number || f.order_number,
      meta: `${formatDate(f.order_date)} · ${qty(f.qty_left)} of ${qty(f.qty_ordered)} left`
        + `${Number(f.boxes_left) > 0 ? ` · ${qty(f.boxes_left)} boxes` : ""}${f.status === "partial" ? " · part packed" : ""}`,
    })),
    // An order form passed in the link stays visible even if it isn't in the list.
    ...(soId && soDetail && !(openForms ?? []).some((f) => f.id === soId)
      ? [{ value: soId, label: soDetail.customer_po_number || soDetail.order_number }] : []),
  ];

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-4xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Packing List</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Customer *</label>
            <SearchableSelect
              value={customerId}
              onChange={pickCustomer}
              placeholder="Select customer…"
              accent="#8174F5"
              options={[
                { value: "", label: "Select customer…" },
                ...(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name, meta: c.code ?? undefined })),
              ]}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Order Form (buyer PO) *</label>
            <SearchableSelect
              value={soId}
              onChange={pickOrder}
              placeholder={customerId ? "Select an order form…" : "Pick the customer first"}
              accent="#8174F5"
              disabled={!customerId}
              options={formOptions}
            />
            {customerId && !formsLoading && openForms && openForms.length === 0 && !soId && (
              <p className="mt-1 text-xs text-muted-foreground">No open order forms for this customer: everything is packed, billed whole or closed.</p>
            )}
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Warehouse *</label>
            <SearchableSelect
              value={warehouseId}
              onChange={(v) => setWarehouseId(v)}
              placeholder="Select warehouse…"
              accent="#8174F5"
              options={[
                { value: "", label: "Select warehouse…" },
                ...(warehouses ?? []).filter((w) => w.is_active !== false || w.id === warehouseId).map((w) => ({ value: w.id, label: w.name })),
              ]}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Packing Date *</label>
            <DatePicker value={deliveryDate} onChange={(v) => setDeliveryDate(v)} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Transport</label>
            <input value={transporter} maxLength={200} onChange={(e) => setTransporter(e.target.value)} className={input} placeholder="Transport company name" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Goods To (destination)</label>
            <input value={destination} maxLength={150} onChange={(e) => setDestination(e.target.value)} className={input} placeholder="City or place" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">LR Number</label>
            <input value={lrNumber} maxLength={100} onChange={(e) => setLrNumber(e.target.value)} className={input} placeholder="Lorry receipt number" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Vehicle Number</label>
            <input value={vehicleNumber} maxLength={30} onChange={(e) => setVehicleNumber(e.target.value.toUpperCase())} className={input} placeholder="TN39AB1234" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Purpose</label>
            <SearchableSelect
              value={purpose}
              onChange={(v) => setPurpose(v || "sale")}
              placeholder="Purpose of movement…"
              accent="#8174F5"
              clearable={false}
              options={PURPOSE_OPTIONS}
            />
          </div>
        </div>

        {soId && (
          <div>
            <span className="text-xs font-medium text-muted-foreground">What goes in this packing list (change a quantity, or take a line off for later)</span>
            {soLoading ? (
              <p className="text-xs text-muted-foreground mt-2">Loading the order form…</p>
            ) : leftLines.length === 0 ? (
              <p className="text-xs text-muted-foreground mt-2">Nothing is left to pack on this order form.</p>
            ) : (
              <div className="border rounded mt-2 overflow-x-auto">
                <table className="w-full text-xs" aria-label="Packing list lines">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Product / SKU</th>
                      <th className="text-right px-2 py-1.5 font-medium">Ordered</th>
                      <th className="text-right px-2 py-1.5 font-medium">Left</th>
                      <th className="text-right px-2 py-1.5 font-medium">In stock</th>
                      <th className="text-right px-2 py-1.5 font-medium">Pack Qty</th>
                      <th className="text-right px-2 py-1.5 font-medium">Boxes</th>
                      <th className="text-center px-2 py-1.5 font-medium">Returnable</th>
                      <th className="w-8" />
                    </tr>
                  </thead>
                  <tbody>
                    {onList.length === 0 && (
                      <tr><td colSpan={8} className="px-2 py-3 text-center text-muted-foreground">Every line is taken off. Add one back below.</td></tr>
                    )}
                    {onList.map((it) => {
                      const name = it.sku ?? it.product_name ?? "line";
                      const requested = packOf(it) || 0;
                      const avail = available(it);
                      const short = avail !== null && requested > avail;
                      const boxes = boxesOf(it);
                      return (
                        <tr key={it.id} className="border-t">
                          <td className="px-2 py-1">
                            {it.product_name ?? "—"}
                            {it.is_free && <span className="ml-1.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">Free</span>}
                            {it.sku && <div className="text-[11px] text-muted-foreground">SKU {it.sku}</div>}
                          </td>
                          <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(it.quantity)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{qty(pendingOf(it))}</td>
                          <td className="px-2 py-1 text-right tabular-nums" style={short ? { color: "#1D0DB0", fontWeight: 600 } : undefined}>
                            {avail === null ? (balanceHidden ? "n/a" : "—") : qty(avail)}
                            {short && <span className="block text-[10px]">short {qty(requested - avail!)}</span>}
                          </td>
                          <td className="px-2 py-1">
                            <input
                              type="number" min="0" step="any" max={pendingOf(it)}
                              aria-label={`Pack quantity for ${name}`}
                              value={qtyFor(it)}
                              onChange={(e) => setItemQtys((q) => ({ ...q, [it.id]: e.target.value }))}
                              className="w-24 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring float-right"
                            />
                          </td>
                          <td className="px-2 py-1 text-right tabular-nums">
                            {boxes === null ? "—" : qty(Math.round(boxes * 100) / 100)}
                            {it.pieces_per_box ? <span className="block text-[10px] text-muted-foreground">{it.pieces_per_box}/box</span> : null}
                          </td>
                          <td className="px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              aria-label={`${name} returnable`}
                              checked={itemReturnable[it.id] ?? true}
                              onChange={(e) => setItemReturnable((r) => ({ ...r, [it.id]: e.target.checked }))}
                            />
                          </td>
                          <td className="px-1 py-1 text-center">
                            <button type="button" aria-label={`Take ${name} off this packing list`} title="Take off this packing list"
                              onClick={() => setRemoved((s) => new Set(s).add(it.id))}
                              className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                  <tfoot className="border-t bg-muted/30">
                    <tr>
                      <td className="px-2 py-1.5 font-medium" colSpan={4}>{chosen.length} line{chosen.length !== 1 ? "s" : ""} packed</td>
                      <td className="px-2 py-1.5 text-right font-semibold tabular-nums" aria-label="Packed quantity">{qty(packedQty)}</td>
                      <td className="px-2 py-1.5 text-right font-semibold tabular-nums" aria-label="Packed boxes">{packedBoxes ? qty(Math.round(packedBoxes * 100) / 100) : "—"}</td>
                      <td colSpan={2} />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
            {offList.length > 0 && (
              <div className="mt-2 rounded border border-dashed px-3 py-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Taken off ({offList.length})</span>
                  <button type="button" className="text-xs text-primary hover:underline" onClick={() => setRemoved(new Set())}>Add all back</button>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {offList.map((it) => {
                    const name = it.sku ?? it.product_name ?? "line";
                    return (
                      <button type="button" key={it.id} aria-label={`Add ${name} back`}
                        onClick={() => setRemoved((s) => { const n = new Set(s); n.delete(it.id); return n; })}
                        className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs hover:bg-muted">
                        <Plus className="h-3 w-3" /> {name} · {qty(pendingOf(it))}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        <div>
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Packing Details</p>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Cartons</label>
              <input type="number" min="0" step="1" value={cartonCount} onChange={(e) => setCartonCount(e.target.value)} className={input} />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Packages</label>
              <input type="number" min="0" step="1" value={packageCount} onChange={(e) => setPackageCount(e.target.value)} className={input} />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground" htmlFor="pl-bundle-weight">Bundle Weight (kg)</label>
              <input id="pl-bundle-weight" type="number" min="0" step="0.001" value={grossWeight} onChange={(e) => setGrossWeight(e.target.value)} className={input} />
              <p className="mt-1 text-[11px] text-muted-foreground">One packing list is one bundle; the invoice adds up the weights.</p>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Net Weight (kg)</label>
              <input type="number" min="0" step="0.001" value={netWeight} onChange={(e) => setNetWeight(e.target.value)} className={input} />
            </div>
          </div>
          <div className="mt-3">
            <label className="text-xs font-medium text-muted-foreground">Packing Marks</label>
            <input value={packingMarks} maxLength={2000} onChange={(e) => setPackingMarks(e.target.value)} className={input} placeholder="e.g. Handle with care, This side up" />
          </div>
        </div>

        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} maxLength={5000} onChange={(e) => setNotes(e.target.value)} rows={2}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        </div>

        <div className="space-y-2 rounded-lg border bg-muted/20 px-3 py-2.5">
          {soDetail && leftAfter > 0 && (
            <div>
              <label className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-0.5" checked={closeRest} onChange={(e) => setCloseRest(e.target.checked)} />
                <span>Mark the order form completed
                  <span className="block text-xs text-muted-foreground">The {qty(leftAfter)} not packed here won&apos;t be sent; the order form leaves the open list.</span>
                </span>
              </label>
              {closeRest && (
                <input value={closeReason} maxLength={500} onChange={(e) => setCloseReason(e.target.value)} className={input}
                  aria-label="Why the rest won't be sent" placeholder="Why the rest won't be sent (optional)" />
              )}
            </div>
          )}
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={printAfter} onChange={(e) => setPrintAfter(e.target.checked)} />
            Print the packing list after saving
          </label>
        </div>

        {error ? <p role="alert" className="text-xs text-destructive">{error}</p>
          : problem && <p className="text-xs text-muted-foreground">{problem}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Save Packing List"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function DeliveriesPage() {
  const router = useRouter();
  const [purposeFilter, setPurposeFilter] = useState("");
  const [billingFilter, setBillingFilter] = useState<"pending" | "invoiced" | "">("pending");
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [presetSoId, setPresetSoId] = useState("");

  // "Create Packing List" on an order form links here with ?order=<id>.
  useEffect(() => {
    const order = new URLSearchParams(window.location.search).get("order");
    if (order) { setPresetSoId(order); setShowAdd(true); }
  }, []);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["deliveries", "all"],
    queryFn: () => fetchAll<Delivery>("/sales/deliveries"),
  });

  // Pending: sales packing lists no invoice bills yet; once invoiced they leave it.
  const billingOf = (d: Delivery) => (d.invoiced ? "invoiced" : d.purpose === "sale" ? "pending" : "");
  const billingCounts = useMemo(() => {
    const c: Record<string, number> = { "": data?.length ?? 0, pending: 0, invoiced: 0 };
    for (const d of data ?? []) { const b = billingOf(d); if (b) c[b] += 1; }
    return c;
  }, [data]);
  const counts = useMemo(() => {
    const inBilling = (data ?? []).filter((d) => !billingFilter || billingOf(d) === billingFilter);
    const c: Record<string, number> = { "": inBilling.length };
    for (const d of inBilling) c[d.purpose] = (c[d.purpose] ?? 0) + 1;
    return c;
  }, [data, billingFilter]);

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((d) => !billingFilter || billingOf(d) === billingFilter)
      .filter((d) => !purposeFilter || d.purpose === purposeFilter)
      .filter((d) => !s || [d.delivery_number, d.sales_order_number, d.sales_order_po, d.customer_name, d.transporter, d.destination, d.lr_number, d.vehicle_number]
        .some((v) => (v ?? "").toLowerCase().includes(s)))
      .map((d) => ({ ...d, pieces: (d.items ?? []).reduce((t, i) => t + Number(i.quantity), 0) }));
  }, [data, purposeFilter, billingFilter, search]);

  const emptyMessage = search.trim()
    ? `No packing lists match "${search.trim()}".`
    : billingFilter === "pending" ? "No packing lists waiting to be invoiced."
    : billingFilter === "invoiced" ? "No invoiced packing lists yet."
    : purposeFilter ? `No ${PURPOSE_LABEL[purposeFilter]?.toLowerCase()} packing lists.` : "No packing lists yet. Use New Packing List to pack an order form.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddDeliveryModal initialSoId={presetSoId} onClose={() => { setShowAdd(false); setPresetSoId(""); }} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / PACKING LISTS</p>
          <h1 className="text-2xl font-bold tracking-tight">Packing Lists</h1>
          <p className="text-sm text-muted-foreground mt-1">What is packed and sent from each order form. Saving one takes the stock out of the warehouse.</p>
        </div>
        <div className="flex items-center gap-2">
        <Can perm="sales.view"><BulkPdfButton kinds={["packing-lists", "delivery-challans"]} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium border border-border hover:bg-muted" /></Can>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: TEAL }}
        >
          <Plus className="h-4 w-4" /> New Packing List
        </button></Can>
        </div>
      </div>

      {/* Filter tab strips: invoicing, then purpose (packing lists are dispatched when saved) */}
      <div className="flex flex-wrap items-center gap-3">
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap" role="group" aria-label="Invoicing">
        {([["pending", "Pending invoice"], ["invoiced", "Invoiced"], ["", "All"]] as const).map(([value, label]) => (
          <button
            key={value || "all"}
            onClick={() => setBillingFilter(value)}
            aria-pressed={billingFilter === value}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              billingFilter === value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {label}{data ? ` (${billingCounts[value] ?? 0})` : ""}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap" role="group" aria-label="Purpose">
        {[{ label: "All", value: "" }, ...PURPOSE_OPTIONS].map((t) => (
          <button
            key={t.value}
            onClick={() => setPurposeFilter(t.value)}
            aria-pressed={purposeFilter === t.value}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              purposeFilter === t.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t.label}{data ? ` (${counts[t.value] ?? 0})` : ""}
          </button>
        ))}
      </div>
      </div>

      {/* Table card */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL PACKING LISTS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search number, buyer PO, customer, transport, LR"
            aria-label="Search packing lists"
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
            onRowClick={(row) => router.push(`/sales/deliveries/${row.id}`)}
            emptyMessage={emptyMessage}
            error={isError ? parseApiError(error, "The packing lists could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
