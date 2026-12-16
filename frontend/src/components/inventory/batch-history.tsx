"use client";
// A batch (lot) of stock: where it is, where it came from, where it went and
// every movement with its document. Shared by Fabric Stock's batch window and
// the Material Lot page. Costs only with inventory.value (the API blanks them too).
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";

export interface BatchStockRow {
  product_name: string; sku: string | null; source_type: string | null; warehouse_name: string | null; on_hand: string;
}
export interface BatchDetailData {
  batch: { lot_number: string; unit_cost: string | null; source_type: string | null; quality_status: string; rejected_qty: string };
  stock: BatchStockRow[];
  ledger: { id: string; transaction_date: string; transaction_type: string; reference_type: string | null; direction: number;
    quantity: string; unit_cost: string | null; total_cost: string | null; warehouse_name: string | null; reference_number: string | null; reference_link: string | null;
    production_lot_number: string | null; production_lot_id: string | null; notes: string | null }[];
  source: { type: string | null; production?: { id: string; production_number: string } | null;
    yarn_batches?: { inventory_lot_id: string | null; lot_number: string | null; yarn_name: string; quantity: string; unit_cost: string; supplier_name: string | null }[];
    purchase?: { id: string; entry_number: string; entry_date: string; po_id: string | null; po_number: string | null; supplier_name: string | null } | null };
  used_in_lots: { production_lot_id: string; lot_number: string; quantity: string; cost: string | null }[];
  made_into: { id: string; production_number: string; quantity: string; output_lot_number: string | null }[];
  reservations: { id: string; lot_number: string; quantity: string; issued_qty: string; status: string; warehouse_name: string | null }[];
}

export const n = (v: string | number | null | undefined, d = 3) => (v == null || v === "" ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d }));
export const inr = (v: string | number | null | undefined) => (v == null || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v)));
export const day = (v: string | null) => (v ? new Date(`${v.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");
export const SOURCE: Record<string, string> = {
  purchase: "Bought", production: "Made in-house", dyeing: "Dyed", adjustment: "Adjustment", manual: "Added", return: "Returned",
  opening: "Opening stock", "before batches": "Older stock",
};
export const MOVE: Record<string, string> = {
  purchase_entry: "GRN", material_issue: "Issued to lot", fabric_production: "Fabric production", fabric_production_return: "Returned from production",
  fabric_dyeing: "Dyeing", mis_return: "Returned from lot", adjustment: "Adjustment", manual: "Manual", production_output: "Production output",
  delivery: "Delivery", sales_return: "Sales return", batch_split: "Opening split", lot: "Batch entry",
  retail_invoice: "Retail sale", retail_invoice_cancel: "Retail sale cancelled", retail_return: "Retail return",
};

export function useBatchDetail(id: string, enabled = true) {
  return useQuery({
    queryKey: ["batch-detail", id],
    queryFn: async () => (await api.get(`/inventory/batches/${id}`)).data.data as BatchDetailData,
    enabled,
  });
}

/** Where it came from, where it went, and every movement. `showSummary`
 *  adds the cost / quality / on-hand tiles (the lot page has its own). */
export function BatchHistory({ id, showValue, showSummary = true }: { id: string; showValue: boolean; showSummary?: boolean }) {
  const { data, isLoading, isError, error, refetch } = useBatchDetail(id);
  if (isError) {
    return (
      <div className="text-sm" role="alert">
        <p className="text-destructive font-medium">{parseApiError(error, "Couldn't load this batch's movements.")}</p>
        <button onClick={() => refetch()} className="mt-2 text-xs font-semibold underline">Try again</button>
      </div>
    );
  }
  if (isLoading || !data) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const firstIn = data.ledger.find((t) => t.direction > 0 && !t.transaction_type.startsWith("transfer"));
  return (
    <div className="space-y-6">
      {showSummary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
          {([...(showValue ? [["Cost / unit", inr(data.batch.unit_cost)]] : []), ["Quality", data.batch.quality_status], ["Rejected at receipt", n(data.batch.rejected_qty)],
            ["On hand", data.stock.map((r) => `${n(r.on_hand)} @ ${r.warehouse_name}`).join(", ") || "0"]] as string[][]).map(([l, v]) => (
            <div key={l} className="rounded-xl border border-border p-3"><p className="text-[11px] uppercase tracking-wide text-muted-foreground">{l}</p><p className="font-medium mt-0.5 capitalize">{v}</p></div>
          ))}
        </div>
      )}

      <section>
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Where it came from</p>
        {data.source.production ? (
          <div className="text-sm space-y-1">
            <p>Made in <Link className="underline font-medium" href={`/production/fabric-production/${data.source.production.id}`}>{data.source.production.production_number}</Link> from:</p>
            {(data.source.yarn_batches ?? []).map((y, i) => (
              <p key={i} className="text-xs text-muted-foreground">
                {n(y.quantity)} kg {y.yarn_name} · batch <span className="font-mono">{y.lot_number ?? "older stock"}</span>{showValue ? ` @ ${inr(y.unit_cost)}` : ""}{y.supplier_name ? ` · ${y.supplier_name}` : ""}
              </p>
            ))}
          </div>
        ) : data.source.purchase ? (
          <p className="text-sm">Bought from {data.source.purchase.supplier_name ?? "—"} on GRN{" "}
            <Link className="underline font-medium" href={`/purchase/grn/${data.source.purchase.id}`}>{data.source.purchase.entry_number}</Link>
            {data.source.purchase.po_number && data.source.purchase.po_id ? (
              <> (PO <Link className="underline" href={`/purchase/orders/${data.source.purchase.po_id}`}>{data.source.purchase.po_number}</Link>)</>
            ) : null}, {day(data.source.purchase.entry_date)}</p>
        ) : firstIn ? (
          <p className="text-sm">
            {SOURCE[data.source.type ?? ""] ?? "Added to stock"} · {MOVE[firstIn.reference_type ?? ""] ?? firstIn.transaction_type}{" "}
            {firstIn.reference_number && firstIn.reference_link
              ? <Link className="underline font-medium" href={firstIn.reference_link}>{firstIn.reference_number}</Link>
              : firstIn.reference_number ?? ""}
            {firstIn.notes ? <span className="text-muted-foreground"> · {firstIn.notes}</span> : null}, {day(firstIn.transaction_date)}
          </p>
        ) : <p className="text-sm text-muted-foreground">{SOURCE[data.source.type ?? ""] ?? "Added to stock"}</p>}
      </section>

      {(data.used_in_lots.length > 0 || data.made_into.length > 0 || data.reservations.length > 0) && (
        <section className="grid md:grid-cols-2 gap-4">
          {data.used_in_lots.length > 0 && (
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Used in garment lots</p>
              {data.used_in_lots.map((u) => (
                <p key={u.production_lot_id} className="text-sm"><Link className="underline" href={`/production/lots/${u.production_lot_id}`}>{u.lot_number}</Link> · {n(u.quantity)}{showValue ? ` · ${inr(u.cost)}` : ""}</p>
              ))}
            </div>
          )}
          {data.made_into.length > 0 && (
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Made into fabric</p>
              {data.made_into.map((m) => (
                <p key={m.id} className="text-sm"><Link className="underline" href={`/production/fabric-production/${m.id}`}>{m.production_number}</Link> · {n(m.quantity)} kg{m.output_lot_number ? ` → batch ${m.output_lot_number}` : ""}</p>
              ))}
            </div>
          )}
          {data.reservations.length > 0 && (
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Reservations</p>
              {data.reservations.map((r) => (
                <p key={r.id} className="text-sm">{r.lot_number} · {n(r.quantity)} ({r.status}{Number(r.issued_qty) ? `, ${n(r.issued_qty)} issued` : ""})</p>
              ))}
            </div>
          )}
        </section>
      )}

      <section>
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Every movement</p>
        {data.ledger.length === 0 ? <p className="text-sm text-muted-foreground">No stock has moved in or out of this lot.</p> : (
          <div className="border border-border rounded-xl overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr className="border-b border-border text-left text-muted-foreground">
                <th className="px-3 py-2">Date</th><th className="px-3 py-2">Movement</th><th className="px-3 py-2">Reference</th><th className="px-3 py-2">Warehouse</th>
                <th className="px-3 py-2 text-right">In</th><th className="px-3 py-2 text-right">Out</th>
                {showValue && <><th className="px-3 py-2 text-right">Cost</th><th className="px-3 py-2 text-right">Value</th></>}
              </tr></thead>
              <tbody className="divide-y divide-border">
                {data.ledger.map((t) => (
                  <tr key={t.id}>
                    <td className="px-3 py-1.5 whitespace-nowrap">{day(t.transaction_date)}</td>
                    <td className="px-3 py-1.5">{t.transaction_type.startsWith("transfer") ? (t.direction > 0 ? "Transfer in" : "Transfer out") : MOVE[t.reference_type ?? ""] ?? t.transaction_type}</td>
                    <td className="px-3 py-1.5">
                      {t.reference_number && t.reference_link
                        ? <Link className="underline" href={t.reference_link}>{t.reference_number}</Link>
                        : t.reference_number ?? "—"}
                      {t.production_lot_number && t.production_lot_id
                        ? <> · <Link className="underline" href={`/production/lots/${t.production_lot_id}`}>{t.production_lot_number}</Link></>
                        : ""}
                    </td>
                    <td className="px-3 py-1.5">{t.warehouse_name}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{t.direction > 0 ? n(t.quantity) : ""}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{t.direction < 0 ? n(t.quantity) : ""}</td>
                    {showValue && <>
                      <td className="px-3 py-1.5 text-right tabular-nums">{inr(t.unit_cost)}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{inr(t.total_cost)}</td>
                    </>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
