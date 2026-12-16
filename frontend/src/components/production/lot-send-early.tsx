"use client";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate } from "@/lib/format";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useQuickCustomer } from "@/components/sales/quick-customer";
import { fetchAll, localToday } from "@/components/sales/sales-lines";

const INDIGO = "#0049A7";
const inputCls =
  "w-full rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const INR = (v: number) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const n = (v: number | string | null | undefined) => Number(v) || 0;
const pcs = (v: number | string) => n(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

export interface SkuProgressRow {
  product_id: string | null; product_name: string | null; variant_id: string | null; sku: string | null;
  colour_name: string | null; size_name: string | null;
  planned_qty: number; received_qty: number | string; sent_qty: number | string; short_qty: number | string;
}
interface DispatchLine {
  id: string; product_id: string; product_name: string | null; variant_id: string | null; sku: string | null;
  quantity: number | string; selling_price: number | string; amount: number | string;
}
export interface LotDispatch {
  id: string; dispatch_number: string; dispatch_date: string; customer_id: string; customer_name: string | null;
  warehouse_id: string; notes: string | null; total_qty: number | string; total_amount: number | string;
  lines: DispatchLine[];
}
/** The lot fields the Send early step needs. */
export interface SendEarlyLot {
  id: string; lot_number: string; customer_id: string | null;
  actual_selling_price: number | null; target_sp: number | null;
}

// Under the lot's own key, so anything that refreshes the lot refreshes these.
export const skuProgressKey = (lotId: string) => ["production-lot", lotId, "sku-progress"];
export const dispatchesKey = (lotId: string) => ["production-lot", lotId, "dispatches"];

export function useSkuProgress(lotId: string) {
  return useQuery({
    queryKey: skuProgressKey(lotId),
    queryFn: async () => (await api.get(`/production/lots/${lotId}/sku-progress`)).data.data as SkuProgressRow[],
  });
}
export function useLotDispatches(lotId: string) {
  return useQuery({
    queryKey: dispatchesKey(lotId),
    queryFn: async () => (await api.get(`/production/lots/${lotId}/dispatches`)).data.data as LotDispatch[],
  });
}

const rowKey = (r: SkuProgressRow) => `${r.product_id ?? ""}|${r.variant_id ?? ""}`;
const rowLabel = (r: SkuProgressRow) => r.sku ?? r.product_name ?? "—";

// ── The cart ─────────────────────────────────────────────────────────────────
/**
 * Send some SKUs of an open lot to a customer before the rest are finished.
 * The pieces are recorded as the lot's output and leave stock at once; the
 * price per piece is kept for the lot's ROI.
 */
export function SendEarlyModal({ lot, onClose }: { lot: SendEarlyLot; onClose: () => void }) {
  const qc = useQueryClient();
  const quickCustomer = useQuickCustomer();
  const defaultPrice = lot.actual_selling_price ?? lot.target_sp;
  const [customerId, setCustomerId] = useState(lot.customer_id ?? "");
  const [warehouseId, setWarehouseId] = useState("");
  const [date, setDate] = useState(localToday());
  const [notes, setNotes] = useState("");
  const [cart, setCart] = useState<Record<string, { qty: string; price: string }>>({});
  const [error, setError] = useState("");

  const progress = useSkuProgress(lot.id);
  const customers = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<{ id: string; legal_name: string; code?: string | null }>("/sales/customers"),
  });
  const warehouses = useQuery({
    queryKey: ["master-warehouses"],
    queryFn: async () => (await api.get("/master/warehouses")).data.data as { id: string; name: string }[],
  });
  useEffect(() => {
    if (!warehouseId && warehouses.data?.length === 1) setWarehouseId(warehouses.data[0].id);
  }, [warehouses.data, warehouseId]);

  const rows = (progress.data ?? []).filter((r) => r.product_id);
  const priceOf = (k: string) => cart[k]?.price ?? (defaultPrice != null ? String(defaultPrice) : "");
  const setCell = (k: string, field: "qty" | "price", value: string) =>
    setCart((c) => ({ ...c, [k]: { qty: c[k]?.qty ?? "", price: c[k]?.price ?? priceOf(k), [field]: value } }));

  const picked = rows
    .map((r) => ({ r, qty: cart[rowKey(r)]?.qty ?? "", price: priceOf(rowKey(r)) }))
    .filter((x) => x.qty.trim() !== "");
  const badQty = picked.filter((x) => !(Number(x.qty) > 0));
  const noPrice = picked.filter((x) => x.price.trim() === "" || Number.isNaN(Number(x.price)) || Number(x.price) < 0);
  const overLeft = picked.filter((x) => Number(x.qty) > n(x.r.short_qty) && n(x.r.planned_qty) > 0);
  const totalQty = picked.reduce((t, x) => t + (Number(x.qty) || 0), 0);
  const totalValue = picked.reduce((t, x) => t + (Number(x.qty) || 0) * (Number(x.price) || 0), 0);

  const blocker = !customerId ? "Choose the customer."
    : !warehouseId ? "Choose the warehouse the pieces leave from."
      : !date ? "Choose the date sent."
        : picked.length === 0 ? "Enter a quantity for at least one SKU."
          : badQty.length ? `Quantity must be more than 0 (${badQty.map((x) => rowLabel(x.r)).join(", ")}).`
            : noPrice.length ? `Enter the selling price per piece (${noPrice.map((x) => rowLabel(x.r)).join(", ")}).`
              : "";

  const mut = useMutation({
    mutationFn: async () => {
      // One send per product (a lot nearly always has one).
      const byProduct = new Map<string, typeof picked>();
      for (const x of picked) byProduct.set(x.r.product_id!, [...(byProduct.get(x.r.product_id!) ?? []), x]);
      const numbers: string[] = [];
      for (const [productId, lines] of byProduct) {
        const res = await api.post(`/production/lots/${lot.id}/dispatches`, {
          customer_id: customerId, warehouse_id: warehouseId, dispatch_date: date, product_id: productId,
          notes: notes.trim() || null,
          lines: lines.map((x) => ({ variant_id: x.r.variant_id, quantity: Number(x.qty), selling_price: Number(x.price) })),
        });
        numbers.push(res.data.data.dispatch_number);
      }
      return numbers;
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lot.id] });   // the lot, its SKU progress and sends
      qc.invalidateQueries({ queryKey: ["production-outputs", "lot", lot.id] });
    },
    onSuccess: () => onClose(),
    onError: (e) => setError(parseApiError(e, "Couldn't send these pieces.")),
  });

  return (
    <ModalShell maxWidth="max-w-4xl" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <div>
          <h2 className="text-lg font-semibold">Send early · {lot.lot_number}</h2>
          <p className="text-xs text-muted-foreground mt-0.5">
            Pieces sent now are recorded as this lot&apos;s output and leave stock straight away. The lot stays open for the other SKUs.
          </p>
        </div>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Customer *</label>
            <SearchableSelect
              value={customerId}
              onChange={setCustomerId}
              placeholder="Select customer…"
              accent={INDIGO}
              clearable
              onCreate={quickCustomer.onCreate}
              createNoun="customer"
              options={(customers.data ?? []).map((c) => ({ value: c.id, label: c.legal_name, meta: c.code ?? undefined }))}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Warehouse *</label>
            <SearchableSelect
              value={warehouseId}
              onChange={setWarehouseId}
              placeholder="Select warehouse…"
              accent={INDIGO}
              options={(warehouses.data ?? []).map((w) => ({ value: w.id, label: w.name }))}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Date sent *</label>
            <DatePicker value={date} onChange={(v) => setDate(v)} />
          </div>
        </div>

        {progress.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading SKUs…</p>
        ) : progress.isError ? (
          <p className="text-sm text-red-600" role="alert">{parseApiError(progress.error, "Couldn't load this lot's SKUs.")}</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            This lot has no planned SKUs and no output yet, so there is nothing to pick. Plan the sizes on the lot, or use Record Output first.
          </p>
        ) : (
          <div className="border border-border rounded-xl overflow-hidden">
            <table className="w-full text-sm" aria-label="Send early by SKU">
              <thead className="bg-muted/50 text-xs text-muted-foreground">
                <tr>
                  <th className="text-left font-medium px-3 py-2">SKU</th>
                  <th className="text-right font-medium px-3 py-2">Planned</th>
                  <th className="text-right font-medium px-3 py-2">Received</th>
                  <th className="text-right font-medium px-3 py-2">Sent</th>
                  <th className="text-right font-medium px-3 py-2">Left</th>
                  <th className="text-right font-medium px-3 py-2 w-28">Qty</th>
                  <th className="text-right font-medium px-3 py-2 w-36">Price / pc (₹)</th>
                  <th className="text-right font-medium px-3 py-2">Amount</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const k = rowKey(r);
                  const q = cart[k]?.qty ?? "";
                  const p = priceOf(k);
                  const over = q !== "" && Number(q) > n(r.short_qty) && n(r.planned_qty) > 0;
                  return (
                    <tr key={k} className="border-t border-border">
                      <td className="px-3 py-1.5">
                        <div className="font-medium">{rowLabel(r)}</div>
                        <div className="text-[11px] text-muted-foreground">
                          {[r.colour_name, r.size_name].filter(Boolean).join(" · ") || r.product_name}
                        </div>
                      </td>
                      <td className="px-3 py-1.5 text-right text-muted-foreground">{r.planned_qty || "—"}</td>
                      <td className="px-3 py-1.5 text-right text-muted-foreground">{pcs(r.received_qty)}</td>
                      <td className="px-3 py-1.5 text-right text-muted-foreground">{pcs(r.sent_qty)}</td>
                      <td className="px-3 py-1.5 text-right">{r.planned_qty ? pcs(r.short_qty) : "—"}</td>
                      <td className="px-3 py-1.5">
                        <input type="number" min={0} inputMode="numeric" aria-label={`Qty ${rowLabel(r)}`}
                          className={`${inputCls} text-right ${over ? "border-amber-500" : ""}`} value={q}
                          onChange={(e) => setCell(k, "qty", e.target.value)} />
                      </td>
                      <td className="px-3 py-1.5">
                        <input type="number" min={0} step="0.01" aria-label={`Price ${rowLabel(r)}`}
                          className={`${inputCls} text-right`} value={p}
                          onChange={(e) => setCell(k, "price", e.target.value)} />
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        {q !== "" && Number(q) > 0 && p !== "" ? INR(Number(q) * (Number(p) || 0)) : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot className="bg-muted/30 font-semibold">
                <tr className="border-t border-border">
                  <td className="px-3 py-2" colSpan={5}>Cart · {picked.length} SKU{picked.length === 1 ? "" : "s"}</td>
                  <td className="px-3 py-2 text-right" data-testid="cart-qty">{pcs(totalQty)}</td>
                  <td />
                  <td className="px-3 py-2 text-right" data-testid="cart-value">{INR(totalValue)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
        {overLeft.length > 0 && (
          <p className="text-xs text-amber-700">
            More than planned is left for {overLeft.map((x) => rowLabel(x.r)).join(", ")}. That&apos;s allowed; the extra pieces count as output too.
          </p>
        )}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea rows={2} maxLength={2000} className={inputCls} value={notes} aria-label="Notes"
            placeholder="Courier, docket number, who took it…" onChange={(e) => setNotes(e.target.value)} />
        </div>
        <p className="text-[11px] text-muted-foreground">
          The price per piece is used for this lot&apos;s ROI. The lot can only be marked completed once every planned SKU is received or sent (or use Close early).
        </p>
        {error && <p className="text-sm text-red-600" role="alert">{error}</p>}
      </div>
      <div className="flex items-center justify-end gap-3 p-6 border-t">
        {blocker && !mut.isPending && <p className="mr-auto text-xs text-muted-foreground">{blocker}</p>}
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={!!blocker || mut.isPending}
          className="px-4 py-2 text-sm font-semibold text-white rounded-xl disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Sending…" : `Send ${totalQty > 0 ? `${pcs(totalQty)} pcs` : ""}`.trim()}
        </button>
      </div>
      {quickCustomer.modal}
    </ModalShell>
  );
}

// ── Lot page cards ───────────────────────────────────────────────────────────
export function LotDispatchList({ lotId }: { lotId: string }) {
  const q = useLotDispatches(lotId);
  if (q.isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (q.isError) return <p className="text-sm text-red-600" role="alert">{parseApiError(q.error, "Couldn't load the early sends.")}</p>;
  const rows = q.data ?? [];
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">Nothing sent early yet.</p>;
  const qty = rows.reduce((t, d) => t + n(d.total_qty), 0);
  const value = rows.reduce((t, d) => t + n(d.total_amount), 0);
  return (
    <div className="space-y-3">
      {rows.map((d) => (
        <div key={d.id} className="border border-border rounded-xl overflow-hidden" data-testid="lot-dispatch">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 bg-muted/40 text-xs">
            <span className="font-semibold text-sm">{d.dispatch_number}</span>
            <span>{formatDate(d.dispatch_date)}</span>
            <span>To <span className="font-medium">{d.customer_name ?? "—"}</span></span>
            <span className="ml-auto font-semibold">{pcs(d.total_qty)} pcs · {INR(n(d.total_amount))}</span>
          </div>
          <table className="w-full text-sm">
            <tbody>
              {d.lines.map((l) => (
                <tr key={l.id} className="border-t border-border">
                  <td className="px-4 py-1.5 font-medium">{l.sku ?? l.product_name ?? "—"}</td>
                  <td className="px-4 py-1.5 text-right text-muted-foreground">{pcs(l.quantity)} × {INR(n(l.selling_price))}</td>
                  <td className="px-4 py-1.5 text-right w-32">{INR(n(l.amount))}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.notes && <p className="px-4 py-2 text-xs text-muted-foreground border-t border-border">{d.notes}</p>}
        </div>
      ))}
      {rows.length > 1 && (
        <p className="text-xs text-right font-semibold">Total sent early: {pcs(qty)} pcs · {INR(value)}</p>
      )}
    </div>
  );
}

export function SkuProgressTable({ lotId }: { lotId: string }) {
  const q = useSkuProgress(lotId);
  if (q.isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (q.isError) return <p className="text-sm text-red-600" role="alert">{parseApiError(q.error, "Couldn't load SKU progress.")}</p>;
  const rows = q.data ?? [];
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">No planned SKUs or output yet.</p>;
  const short = rows.filter((r) => n(r.short_qty) > 0);
  return (
    <div className="space-y-2">
      <div className="border border-border rounded-xl overflow-hidden">
        <table className="w-full text-sm" aria-label="SKU progress">
          <thead className="bg-muted/50 text-xs text-muted-foreground">
            <tr>
              <th className="text-left font-medium px-3 py-2">SKU</th>
              <th className="text-left font-medium px-3 py-2">Colour</th>
              <th className="text-left font-medium px-3 py-2">Size</th>
              <th className="text-right font-medium px-3 py-2">Planned</th>
              <th className="text-right font-medium px-3 py-2">Received</th>
              <th className="text-right font-medium px-3 py-2">Sent early</th>
              <th className="text-right font-medium px-3 py-2">Short</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const isShort = n(r.short_qty) > 0;
              return (
                <tr key={rowKey(r)} className={`border-t border-border ${isShort ? "bg-amber-50 dark:bg-amber-950/20" : ""}`}>
                  <td className="px-3 py-1.5 font-medium">{rowLabel(r)}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{r.colour_name ?? "—"}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{r.size_name ?? "—"}</td>
                  <td className="px-3 py-1.5 text-right">{r.planned_qty || "—"}</td>
                  <td className="px-3 py-1.5 text-right">{pcs(r.received_qty)}</td>
                  <td className="px-3 py-1.5 text-right">{n(r.sent_qty) ? pcs(r.sent_qty) : "—"}</td>
                  <td className={`px-3 py-1.5 text-right ${isShort ? "font-semibold text-amber-700" : "text-muted-foreground"}`}>
                    {isShort ? pcs(r.short_qty) : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted-foreground">
        {short.length === 0 ? "Every planned SKU is received or sent." : `${short.length} SKU${short.length === 1 ? " is" : "s are"} still short.`}
      </p>
    </div>
  );
}
