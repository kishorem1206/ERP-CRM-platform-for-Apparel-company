"use client";
import { useRouter } from "next/navigation";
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
  customer_name: string | null;
  delivery_date: string;
  purpose: string;
  transporter: string | null;
  lr_number: string | null;
  vehicle_number: string | null;
  status: string;
  items: { quantity: string }[];
};
type Row = Delivery & { pieces: number };

interface SOItemOut {
  id: string;
  product_id: string;
  variant_id: string | null;
  unit_id: string;
  quantity: string;
  delivered_qty: string;
  unit_price: string;
  product_name?: string;
  sku?: string | null;
}
interface SOListRow {
  id: string; order_number: string; customer_name?: string | null; status: string; order_date: string;
  items: { quantity: string; delivered_qty: string }[];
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
      aria-label={`Download packing slip for ${number}`}
      title={failed ? "The packing slip could not be made. Try again." : "Download packing slip"}
      className={`p-1.5 rounded-lg hover:bg-muted transition-colors ${failed ? "text-destructive" : "text-muted-foreground hover:text-foreground"}`}
    >
      <Printer className="h-3.5 w-3.5" />
    </button>
  );
}

const columns: Column<Row>[] = [
  { key: "delivery_number", header: "DC Number", sortable: true },
  { key: "sales_order_number", header: "Order", sortable: true, render: (row) => row.sales_order_number || "—" },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "delivery_date", header: "Date", sortable: true, render: (row) => formatDate(row.delivery_date) },
  { key: "purpose", header: "Purpose", sortable: true, render: (row) => PURPOSE_LABEL[row.purpose] ?? row.purpose },
  { key: "pieces", header: "Qty", sortable: true, className: "text-right", render: (row) => qty(row.pieces) },
  { key: "transporter", header: "Transporter", sortable: true, render: (row) => row.transporter || "—" },
  { key: "lr_number", header: "LR / Vehicle", sortable: true, render: (row) => [row.lr_number, row.vehicle_number].filter(Boolean).join(" · ") || "—" },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.status} /> },
  { key: "id", header: "", className: "w-10", render: (row) => <PackingSlipButton id={row.id} number={row.delivery_number} /> },
];

const input = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

// ── Modal ─────────────────────────────────────────────────────────────────────
function AddDeliveryModal({ onClose, initialSoId = "" }: { onClose: () => void; initialSoId?: string }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [soId, setSoId] = useState(initialSoId);
  const [warehouseId, setWarehouseId] = useState("");
  const [deliveryDate, setDeliveryDate] = useState(localToday());
  const [purpose, setPurpose] = useState("sale");
  const [transporter, setTransporter] = useState("");
  const [lrNumber, setLrNumber] = useState("");
  const [vehicleNumber, setVehicleNumber] = useState("");
  const [cartonCount, setCartonCount] = useState("");
  const [packageCount, setPackageCount] = useState("");
  const [grossWeight, setGrossWeight] = useState("");
  const [netWeight, setNetWeight] = useState("");
  const [packingMarks, setPackingMarks] = useState("");
  const [notes, setNotes] = useState("");
  const [itemQtys, setItemQtys] = useState<Record<string, string>>({});
  const [itemReturnable, setItemReturnable] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");

  // Orders with something left to deliver (confirmed or partly delivered).
  const { data: salesOrders } = useQuery({
    queryKey: ["sales-orders", "all"],
    queryFn: () => fetchAll<SOListRow>("/sales/orders"),
  });
  const openOrders = (salesOrders ?? []).filter((o) =>
    (o.status === "confirmed" || o.status === "processing" || o.status === "partial")
    && o.items.some((i) => pendingOf(i) > 0));
  const { data: warehouses } = useQuery({
    queryKey: ["warehouses-list"],
    queryFn: async () => ((await api.get("/master/warehouses")).data.data ?? []) as { id: string; name: string; is_active?: boolean }[],
  });
  const { data: soDetail, isLoading: soLoading } = useQuery({
    queryKey: ["so-detail", soId],
    queryFn: async () => (await api.get(`/sales/orders/${soId}`)).data.data as { order_number: string; order_date: string; status: string; items: SOItemOut[] },
    enabled: !!soId,
  });
  const { data: balances, isError: balanceHidden } = useQuery({
    queryKey: ["stock-balance-for-delivery", warehouseId],
    queryFn: async () => ((await api.get("/inventory/balance", { params: { warehouse_id: warehouseId } })).data.data ?? []) as StockBalanceRow[],
    enabled: !!warehouseId,
    retry: false,
  });

  const soItems: SOItemOut[] = soDetail?.items ?? [];
  // Stock of the exact SKU (product + variant) in the chosen warehouse.
  const available = (it: SOItemOut): number | null => {
    if (!warehouseId || !balances) return null;
    return balances.filter((b) => b.product_id === it.product_id && (b.variant_id ?? null) === (it.variant_id ?? null))
      .reduce((t, b) => t + Number(b.balance), 0);
  };
  const qtyFor = (it: SOItemOut) => itemQtys[it.id] ?? String(pendingOf(it));
  const chosen = soItems.filter((it) => Number(qtyFor(it)) > 0);

  const lineIssue = soItems.map((it, i) => {
    const v = qtyFor(it);
    const n = v.trim() === "" ? 0 : Number(v);
    if (!(n >= 0)) return `Line ${i + 1}: quantity can't be negative`;
    if (n > pendingOf(it)) return `Line ${i + 1}: only ${qty(pendingOf(it))} left to deliver`;
    return "";
  }).find(Boolean);
  const problem = !soId ? "Pick a sales order"
    : !warehouseId ? "Pick the warehouse the goods leave from"
    : !deliveryDate ? "Pick the delivery date"
    : soDetail && deliveryDate < soDetail.order_date ? "The delivery date can't be before the order date"
    : lineIssue ? lineIssue
    : soItems.length > 0 && chosen.length === 0 ? "Enter a quantity on at least one line"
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
        lr_number: lrNumber.trim() || null,
        vehicle_number: vehicleNumber.trim() || null,
        carton_count: cartonCount ? Number(cartonCount) : null,
        package_count: packageCount ? Number(packageCount) : null,
        gross_weight: grossWeight ? Number(grossWeight) : null,
        net_weight: netWeight ? Number(netWeight) : null,
        packing_marks: packingMarks.trim() || null,
        notes: notes.trim() || null,
        items: chosen.map((it) => ({
          so_item_id: it.id,
          product_id: it.product_id,
          variant_id: it.variant_id,
          quantity: Number(qtyFor(it)),
          returnable: itemReturnable[it.id] ?? true,
        })),
      }),
    onMutate: () => setError(""),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["deliveries"] });
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      qc.invalidateQueries({ queryKey: ["doc-sales-order", soId] });
      qc.invalidateQueries({ queryKey: ["so-deliveries", soId] });
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/deliveries/${id}`); else onClose();
    },
    onError: (e: unknown) => {
      const err = (e as { response?: { data?: { error?: { available?: string; shortage?: string } } } })?.response?.data?.error;
      const extra = err && typeof err === "object" && err.shortage && Number(err.shortage) > 0
        ? ` (available: ${qty(err.available ?? 0)}, short by: ${qty(err.shortage)})` : "";
      setError(parseApiError(e, "The delivery challan could not be saved.") + extra);
    },
  });

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-3xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Delivery Challan</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Sales Order *</label>
            <SearchableSelect
              value={soId}
              onChange={(v) => { setSoId(v); setItemQtys({}); setItemReturnable({}); }}
              placeholder="Select an order with goods to deliver…"
              accent="#8174F5"
              options={[
                { value: "", label: "Select an order with goods to deliver…" },
                ...openOrders.map((s) => {
                  const left = s.items.reduce((t, i) => t + pendingOf(i), 0);
                  return {
                    value: s.id,
                    label: s.customer_name ? `${s.order_number} — ${s.customer_name}` : s.order_number,
                    meta: `${qty(left)} to deliver${s.status === "partial" ? " · part delivered" : ""}`,
                  };
                }),
                // Keep an order passed in the link visible even while the list loads.
                ...(soId && soDetail && !openOrders.some((o) => o.id === soId)
                  ? [{ value: soId, label: soDetail.order_number }] : []),
              ]}
            />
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
            <label className="text-xs font-medium text-muted-foreground">Delivery Date *</label>
            <DatePicker value={deliveryDate} onChange={(v) => setDeliveryDate(v)} required />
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
          <div>
            <label className="text-xs font-medium text-muted-foreground">Transporter</label>
            <input value={transporter} maxLength={200} onChange={(e) => setTransporter(e.target.value)} className={input} placeholder="Transport company name" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">LR Number</label>
            <input value={lrNumber} maxLength={100} onChange={(e) => setLrNumber(e.target.value)} className={input} placeholder="Lorry receipt number" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Vehicle Number</label>
            <input value={vehicleNumber} maxLength={30} onChange={(e) => setVehicleNumber(e.target.value.toUpperCase())} className={input} placeholder="MH12AB1234" />
          </div>
        </div>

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
              <label className="text-xs font-medium text-muted-foreground">Gross Weight (kg)</label>
              <input type="number" min="0" step="0.001" value={grossWeight} onChange={(e) => setGrossWeight(e.target.value)} className={input} />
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

        {soId && (
          <div>
            <span className="text-xs font-medium text-muted-foreground">Items from the sales order (set a line to 0 to leave it for later)</span>
            {soLoading ? (
              <p className="text-xs text-muted-foreground mt-2">Loading items…</p>
            ) : soItems.length === 0 ? (
              <p className="text-xs text-muted-foreground mt-2">No items found in this order.</p>
            ) : (
              <div className="border rounded mt-2 overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Product / SKU</th>
                      <th className="text-right px-2 py-1.5 font-medium">Ordered</th>
                      <th className="text-right px-2 py-1.5 font-medium">Delivered</th>
                      <th className="text-right px-2 py-1.5 font-medium">Pending</th>
                      <th className="text-right px-2 py-1.5 font-medium">In stock</th>
                      <th className="text-right px-2 py-1.5 font-medium">Deliver Qty</th>
                      <th className="text-center px-2 py-1.5 font-medium">Returnable</th>
                    </tr>
                  </thead>
                  <tbody>
                    {soItems.map((it, i) => {
                      const requested = Number(qtyFor(it)) || 0;
                      const avail = available(it);
                      const short = avail !== null && requested > avail;
                      return (
                        <tr key={it.id} className="border-t">
                          <td className="px-2 py-1">{it.product_name ?? "—"}{it.sku && <div className="text-[11px] text-muted-foreground">SKU {it.sku}</div>}</td>
                          <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(it.quantity)}</td>
                          <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(it.delivered_qty)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{qty(pendingOf(it))}</td>
                          <td className="px-2 py-1 text-right tabular-nums" style={short ? { color: "#1D0DB0", fontWeight: 600 } : undefined}>
                            {avail === null ? (balanceHidden ? "n/a" : "—") : qty(avail)}
                            {short && <span className="block text-[10px]">short {qty(requested - avail!)}</span>}
                          </td>
                          <td className="px-2 py-1">
                            <input
                              type="number" min="0" step="any" max={pendingOf(it)}
                              aria-label={`Line ${i + 1} deliver quantity`}
                              value={qtyFor(it)}
                              disabled={pendingOf(it) === 0}
                              onChange={(e) => setItemQtys((q) => ({ ...q, [it.id]: e.target.value }))}
                              className="w-24 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring float-right disabled:opacity-50"
                            />
                          </td>
                          <td className="px-2 py-1 text-center">
                            <input
                              type="checkbox"
                              aria-label={`Line ${i + 1} returnable`}
                              checked={itemReturnable[it.id] ?? true}
                              onChange={(e) => setItemReturnable((r) => ({ ...r, [it.id]: e.target.checked }))}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} maxLength={5000} onChange={(e) => setNotes(e.target.value)} rows={2}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        </div>
        {error ? <p role="alert" className="text-xs text-destructive">{error}</p>
          : problem && <p className="text-xs text-muted-foreground">{problem}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Create Delivery"}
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
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [presetSoId, setPresetSoId] = useState("");

  // "Create Delivery Challan" on a sales order links here with ?order=<id>.
  useEffect(() => {
    const order = new URLSearchParams(window.location.search).get("order");
    if (order) { setPresetSoId(order); setShowAdd(true); }
  }, []);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["deliveries", "all"],
    queryFn: () => fetchAll<Delivery>("/sales/deliveries"),
  });

  const counts = useMemo(() => {
    const c: Record<string, number> = { "": data?.length ?? 0 };
    for (const d of data ?? []) c[d.purpose] = (c[d.purpose] ?? 0) + 1;
    return c;
  }, [data]);

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((d) => !purposeFilter || d.purpose === purposeFilter)
      .filter((d) => !s || [d.delivery_number, d.sales_order_number, d.customer_name, d.transporter, d.lr_number, d.vehicle_number]
        .some((v) => (v ?? "").toLowerCase().includes(s)))
      .map((d) => ({ ...d, pieces: (d.items ?? []).reduce((t, i) => t + Number(i.quantity), 0) }));
  }, [data, purposeFilter, search]);

  const emptyMessage = search.trim()
    ? `No challans match "${search.trim()}".`
    : purposeFilter ? `No ${PURPOSE_LABEL[purposeFilter]?.toLowerCase()} challans.` : "No delivery challans yet. Open a sales order and use Create Delivery Challan.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddDeliveryModal initialSoId={presetSoId} onClose={() => { setShowAdd(false); setPresetSoId(""); }} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / DELIVERIES</p>
          <h1 className="text-2xl font-bold tracking-tight">Delivery Challans</h1>
          <p className="text-sm text-muted-foreground mt-1">Goods sent out against sales orders. Each challan takes the stock out of the warehouse.</p>
        </div>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: TEAL }}
        >
          <Plus className="h-4 w-4" /> New Delivery
        </button></Can>
      </div>

      {/* Filter tab strip: challans are dispatched when saved, so filter by purpose */}
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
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

      {/* Table card */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL DELIVERY CHALLANS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search DC, order, customer, LR, vehicle"
            aria-label="Search delivery challans"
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
            error={isError ? parseApiError(error, "The delivery challans could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
