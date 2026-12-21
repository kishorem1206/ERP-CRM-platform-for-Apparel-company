"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";

interface Line { id: string; product_id: string; product_name?: string | null; sku?: string | null; quantity: string; is_free?: boolean }
interface CostLine {
  so_item_id: string; unit_cost: string | null; source: string | null; cost_amount: string | null;
  margin: string | null; margin_pct: string | null; below_cost: boolean;
}
interface Costing {
  lines: CostLine[]; cost_amount: string; sale_amount: string; margin: string; margin_pct: string | null;
  unknown_lines: number; below_cost_lines: number;
}
interface Shortage {
  lines: { so_item_id: string; left: string; in_stock: string; held_by_others: string; short: string }[];
  products: { product_id: string; short: string; style_id: string | null; style_name: string | null }[];
}

export const SOURCE_LABEL: Record<string, string> = {
  stock: "Stock (FIFO)", last_production: "Last production lot", last_purchase: "Last purchase",
  last_batch: "Last batch", cost_price: "Cost price",
};
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });
const name = (l?: Line) => l ? (l.sku || l.product_name || "—") : "—";
const card = "rounded-2xl border border-border bg-card overflow-x-auto";
const head = "text-[11px] font-semibold uppercase tracking-wider text-muted-foreground";

/** Cost per SKU and margin of a saved order form (users with inventory.value). */
export function CostMarginPanel({ id, items }: { id: string; items: Line[] }) {
  const { data, error, isLoading } = useQuery({
    queryKey: ["so-costing", id],
    queryFn: () => api.get(`/sales/orders/${id}/costing`).then((r) => r.data.data as Costing),
    retry: false,
  });
  const byId = new Map(items.map((l) => [l.id, l]));
  return (
    <section className={card} aria-label="Cost and margin">
      <div className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3 border-b border-border">
        <p className={head}>Cost &amp; margin</p>
        {data && (
          <p className="text-sm tabular-nums">
            Cost {formatRupees(data.cost_amount)} · Sale {formatRupees(data.sale_amount)} · Margin{" "}
            <span className={`font-semibold ${Number(data.margin) < 0 ? "text-destructive" : ""}`}>
              {formatRupees(data.margin)}{data.margin_pct != null && ` (${Number(data.margin_pct)}%)`}
            </span>
          </p>
        )}
      </div>
      {isLoading ? <p className="px-4 py-3 text-sm text-muted-foreground">Working out costs…</p>
        : error ? <p role="alert" className="px-4 py-3 text-sm text-destructive">{parseApiError(error, "The costs could not be worked out.")}</p>
        : data && (
          <>
            {(data.below_cost_lines > 0 || data.unknown_lines > 0) && (
              <p className="px-4 pt-3 text-xs">
                {data.below_cost_lines > 0 && <span className="text-destructive font-medium">{data.below_cost_lines} line{data.below_cost_lines > 1 ? "s are" : " is"} priced below cost. </span>}
                {data.unknown_lines > 0 && <span className="text-muted-foreground">{data.unknown_lines} line{data.unknown_lines > 1 ? "s have" : " has"} no cost (no stock, batch or cost price), so {data.unknown_lines > 1 ? "they're" : "it's"} left out of the margin.</span>}
              </p>
            )}
            <table className="w-full text-sm">
              <thead className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                <tr>
                  <th className="px-4 py-2">Product / SKU</th>
                  <th className="px-4 py-2 text-right">Qty</th>
                  <th className="px-4 py-2 text-right">Cost / pc</th>
                  <th className="px-4 py-2">From</th>
                  <th className="px-4 py-2 text-right">Cost</th>
                  <th className="px-4 py-2 text-right">Margin</th>
                  <th className="px-4 py-2 text-right">Margin %</th>
                </tr>
              </thead>
              <tbody>
                {data.lines.map((c) => {
                  const l = byId.get(c.so_item_id);
                  return (
                    <tr key={c.so_item_id} className={`border-t border-border ${c.below_cost ? "bg-destructive/5" : ""}`}>
                      <td className="px-4 py-2">{name(l)}{l?.is_free && <span className="ml-1.5 text-[10px] font-semibold text-emerald-700">Free</span>}
                        {c.below_cost && <span className="ml-1.5 text-[10px] font-semibold text-destructive">Below cost</span>}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{l ? qty(l.quantity) : "—"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{c.unit_cost != null ? formatRupees(c.unit_cost) : "—"}</td>
                      <td className="px-4 py-2 text-muted-foreground">{c.source ? SOURCE_LABEL[c.source] ?? c.source : "No cost"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{c.cost_amount != null ? formatRupees(c.cost_amount) : "—"}</td>
                      <td className={`px-4 py-2 text-right tabular-nums ${c.margin != null && Number(c.margin) < 0 ? "text-destructive" : ""}`}>
                        {c.margin != null ? formatRupees(c.margin) : "—"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{c.margin_pct != null ? `${Number(c.margin_pct)}%` : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        )}
    </section>
  );
}

/** What each line still needs against stock not held by other order forms,
 *  with a link to plan a production lot for the short pieces. */
export function ShortagePanel({ id, items, canPlan }: { id: string; items: Line[]; canPlan: boolean }) {
  const { data, error } = useQuery({
    queryKey: ["so-shortage", id],
    queryFn: () => api.get(`/sales/orders/${id}/shortage`).then((r) => r.data.data as Shortage),
    retry: false,
  });
  if (error) return <p role="alert" className="text-sm text-destructive">{parseApiError(error, "The stock position could not be worked out.")}</p>;
  if (!data) return null;
  const short = data.lines.filter((l) => Number(l.short) > 0);
  if (short.length === 0) return null;
  const byId = new Map(items.map((l) => [l.id, l]));
  return (
    <section className={card} aria-label="Short of stock">
      <div className="px-4 py-3 border-b border-border">
        <p className={head}>Short of stock</p>
        <p className="text-xs text-muted-foreground mt-0.5">Stock here is all warehouses less what other open order forms hold.</p>
      </div>
      <table className="w-full text-sm">
        <thead className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
          <tr>
            <th className="px-4 py-2">Product / SKU</th>
            <th className="px-4 py-2 text-right">Left to pack</th>
            <th className="px-4 py-2 text-right">In stock</th>
            <th className="px-4 py-2 text-right">Held by others</th>
            <th className="px-4 py-2 text-right">Short</th>
          </tr>
        </thead>
        <tbody>
          {short.map((s) => (
            <tr key={s.so_item_id} className="border-t border-border">
              <td className="px-4 py-2">{name(byId.get(s.so_item_id))}</td>
              <td className="px-4 py-2 text-right tabular-nums">{qty(s.left)}</td>
              <td className="px-4 py-2 text-right tabular-nums">{qty(s.in_stock)}</td>
              <td className="px-4 py-2 text-right tabular-nums">{qty(s.held_by_others)}</td>
              <td className="px-4 py-2 text-right tabular-nums font-semibold text-destructive">{qty(s.short)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canPlan && (
        <div className="flex flex-wrap gap-2 px-4 py-3 border-t border-border">
          {data.products.map((p) => {
            const product = items.find((l) => l.product_id === p.product_id)?.product_name ?? "this product";
            return (
              <Link key={p.product_id} href={`/production/lots?plan_order=${id}&product=${p.product_id}`}
                className="inline-flex items-center gap-2 rounded-xl px-3 py-1.5 text-sm font-semibold text-white bg-[#0049A7] hover:opacity-90">
                Plan production: {product} · {qty(p.short)} pcs
              </Link>
            );
          })}
        </div>
      )}
    </section>
  );
}
