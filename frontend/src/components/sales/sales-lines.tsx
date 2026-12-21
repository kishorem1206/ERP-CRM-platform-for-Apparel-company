"use client";
// The line editor shared by New Quotation and New Sales Order: product,
// variant, unit, qty, price (suggested from the price lists), discount, GST,
// HSN, with product defaults and checks that match the server's limits.
import { useEffect, useMemo, useRef } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import api from "@/lib/api";
import { formatRupees } from "@/lib/format";
import { SearchableSelect } from "@/components/shared/searchable-select";

export interface Variant { id: string; sku: string; size_name?: string | null; colour_name?: string | null; is_active?: boolean }
export interface Product {
  id: string; name: string; code?: string; unit_id?: string | null; hsn_code?: string | null;
  gst_rate?: string | number | null; is_active?: boolean; variants?: Variant[];
}
export interface StockCheck {
  ordered_quantity: string; available_stock: string; committed_quantity: string; remaining_quantity: string; can_fulfill: boolean;
}
export interface SalesLine {
  product_id: string;
  variant_id: string;
  unit_id: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  gst_rate: string;
  hsn_code: string;
  price_source: string;
  stock_check?: StockCheck | null;
  /** Order forms: pieces per box (from the style) and boxes; boxes follow qty unless typed. */
  pieces_per_box?: number | null;
  boxes?: string;
  boxes_typed?: boolean;
  /** Order forms: a complement (free) item — no rate, discount or tax. */
  is_free?: boolean;
}

export const emptyLine = (): SalesLine => ({
  product_id: "", variant_id: "", unit_id: "", quantity: "1", unit_price: "0", discount_pct: "0", gst_rate: "0", hsn_code: "", price_source: "", stock_check: null,
});

export const localToday = () => new Date().toLocaleDateString("en-CA");

/** Every page of a list endpoint, 200 at a time. */
export async function fetchAll<T>(url: string, params: Record<string, string | number> = {}): Promise<T[]> {
  const rows: T[] = [];
  for (let page = 1; page <= 100; page++) {
    const res = await api.get(url, { params: { ...params, page, page_size: 200 } });
    const batch = (res.data.data ?? []) as T[];
    rows.push(...batch);
    const total = res.data.meta?.total ?? rows.length;
    if (rows.length >= total || batch.length === 0) break;
  }
  return rows;
}

/** Same arithmetic as the server (2-decimal rounding at each step). */
export function lineTotals(it: SalesLine, intrastate: boolean) {
  if (it.is_free) return { taxable: 0, tax: 0 };
  const r2 = (n: number) => Math.round(n * 100) / 100;
  const gross = r2((Number(it.unit_price) || 0) * (Number(it.quantity) || 0));
  const taxable = r2(gross - r2(gross * (Number(it.discount_pct) || 0) / 100));
  const rate = Number(it.gst_rate) || 0;
  const tax = intrastate ? 2 * r2(taxable * r2(rate / 2) / 100) : r2(taxable * rate / 100);
  return { taxable, tax };
}

export function lineProblem(it: SalesLine, n: number): string {
  const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
  if (!it.product_id) return `Line ${n}: pick a product`;
  if (!it.unit_id) return `Line ${n}: pick a unit`;
  if (!(num(it.quantity) > 0)) return `Line ${n}: quantity must be more than 0`;
  if (!(num(it.unit_price) >= 0)) return `Line ${n}: price can't be negative`;
  const d = num(it.discount_pct);
  if (!(d >= 0 && d <= 100)) return `Line ${n}: discount must be 0–100%`;
  const g = num(it.gst_rate);
  if (!(g >= 0 && g <= 100)) return `Line ${n}: GST must be 0–100%`;
  return "";
}

/** The body the API takes for a line. */
export const linePayload = (it: SalesLine, i: number) => ({
  product_id: it.product_id,
  variant_id: it.variant_id || null,
  unit_id: it.unit_id,
  quantity: Number(it.quantity),
  unit_price: Number(it.unit_price),
  discount_pct: Number(it.discount_pct) || 0,
  gst_rate: Number(it.gst_rate) || 0,
  hsn_code: it.hsn_code.trim() || null,
  sort_order: i,
  ...(it.pieces_per_box ? { pieces_per_box: it.pieces_per_box } : {}),
  ...(it.boxes_typed && it.boxes?.trim() !== "" && Number(it.boxes) >= 0 ? { boxes: Number(it.boxes) } : {}),
  ...(it.is_free ? { is_free: true, unit_price: 0, discount_pct: 0, gst_rate: 0 } : {}),
});

/** Boxes for a quantity: qty ÷ pieces per box, to 2 decimals. */
export const boxesFor = (quantity: string | number, perBox: number | null | undefined) =>
  perBox && Number(quantity) > 0 ? String(Math.round((Number(quantity) / perBox) * 100) / 100) : "";

/** Customers, products and units, every page of each. */
export function useSalesMasters() {
  const { data: customers } = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<{ id: string; legal_name: string; code?: string }>("/sales/customers"),
  });
  const { data: products } = useQuery({
    queryKey: ["products-list", "all"],
    queryFn: () => fetchAll<Product>("/products"),
  });
  const { data: units } = useQuery({
    queryKey: ["units-list"],
    queryFn: async () => ((await api.get("/master/units")).data.data ?? []) as { id: string; abbreviation: string; name?: string }[],
  });
  const productById = useMemo(() => new Map((products ?? []).map((p) => [p.id, p])), [products]);
  return { customers, products, units, productById };
}

const cell = "rounded border border-input bg-background px-1.5 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-ring";

export function SalesLinesEditor({
  items, setItems, customerId, priceListId, onDate, intrastate, accent, products, units, productById, onLineSettled, qtyExtra,
  showBoxes = false, actions, allowFree = false, hideSummary = false,
}: {
  items: SalesLine[];
  setItems: (fn: (prev: SalesLine[]) => SalesLine[]) => void;
  customerId: string;
  /** The order form's price list; rates come from it instead of the customer's list. */
  priceListId?: string;
  onDate: string;
  intrastate: boolean;
  accent: string;
  products: Product[] | undefined;
  units: { id: string; abbreviation: string; name?: string }[] | undefined;
  productById: Map<string, Product>;
  /** Called when a line's product, variant or quantity settles (e.g. to check stock). */
  onLineSettled?: (i: number, line: SalesLine) => void;
  /** Extra text under a line's quantity, e.g. stock. */
  qtyExtra?: (line: SalesLine) => ReactNode;
  /** Order forms: Boxes and Amount columns. */
  showBoxes?: boolean;
  /** Extra buttons beside "+ Add item". */
  actions?: ReactNode;
  /** Order forms: a line can be marked as a free (complement) item. */
  allowFree?: boolean;
  /** The page shows its own totals. */
  hideSummary?: boolean;
}) {
  const updateItem = (i: number, patch: Partial<SalesLine>) =>
    setItems((prev) => prev.map((it, idx) => (idx === i ? { ...it, ...patch } : it)));

  // Suggest a price from the price lists (customer list → generic list →
  // wholesale price) for the line's product, variant and quantity on the
  // document date. Fills a price still at 0 or one it suggested before, so
  // a typed price stays.
  const suggestPrice = (i: number, productId: string, variantId: string, quantity: string) => {
    if (!productId) return;
    api
      .get("/sales/price-lists/resolve", {
        params: {
          product_id: productId,
          variant_id: variantId || undefined,
          customer_id: customerId || undefined,
          price_list_id: priceListId || undefined,
          quantity: Number(quantity) > 0 ? quantity : 1,
          on_date: onDate || undefined,
        },
      })
      .then((res) => {
        const result = res.data?.data;
        if (!result || result.source === "not_found") return;
        setItems((prev) =>
          prev.map((it, idx) =>
            idx === i && it.product_id === productId && !it.is_free && (it.unit_price === "0" || it.unit_price === "" || it.price_source)
              ? { ...it, unit_price: String(result.unit_price), price_source: result.source }
              : it
          )
        );
      })
      .catch(() => undefined);
  };

  // A different customer or price list re-suggests the rates it suggested
  // before (typed rates stay).
  const pricedFor = useRef(`${customerId}|${priceListId ?? ""}`);
  useEffect(() => {
    const key = `${customerId}|${priceListId ?? ""}`;
    if (pricedFor.current === key) return;
    pricedFor.current = key;
    items.forEach((it, i) => {
      if (it.product_id && (it.price_source || it.unit_price === "0" || it.unit_price === "")) {
        suggestPrice(i, it.product_id, it.variant_id, it.quantity);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customerId, priceListId]);

  const handleProductChange = (i: number, productId: string) => {
    const p = productById.get(productId);
    const next: SalesLine = {
      ...items[i],
      product_id: productId,
      variant_id: "",
      unit_id: p?.unit_id || items[i].unit_id,
      hsn_code: p?.hsn_code ?? "",
      gst_rate: items[i].is_free ? "0" : p?.gst_rate != null ? String(Number(p.gst_rate)) : items[i].gst_rate,
      unit_price: items[i].price_source ? "0" : items[i].unit_price,
      price_source: "",
      stock_check: null,
      pieces_per_box: null,
      boxes: "",
      boxes_typed: false,
    };
    updateItem(i, next);
    suggestPrice(i, productId, "", items[i].quantity);
    if (productId) onLineSettled?.(i, next);
  };

  const sums = items.reduce((acc, it) => {
    const t = lineTotals(it, intrastate);
    return { taxable: acc.taxable + t.taxable, tax: acc.tax + t.tax };
  }, { taxable: 0, tax: 0 });

  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs font-medium text-muted-foreground">Items *</span>
        <span className="flex items-center gap-3">
          {actions}
          <button type="button" onClick={() => setItems((p) => [...p, emptyLine()])}
            className="text-xs text-primary hover:underline">+ Add item</button>
        </span>
      </div>
      <div className="border rounded overflow-auto">
        <table className={`w-full table-fixed text-xs ${showBoxes ? "min-w-[1100px]" : "min-w-[860px]"}`}>
          {showBoxes ? (
            <colgroup>
              <col className="w-[20%]" /><col className="w-[14%]" /><col className="w-[7%]" /><col className="w-[7%]" /><col className="w-[7%]" />
              <col className="w-[9%]" /><col className="w-[6%]" /><col className="w-[6%]" /><col className="w-[8%]" /><col className="w-[10%]" /><col className="w-[3%]" />
            </colgroup>
          ) : (
            <colgroup>
              <col className="w-[25%]" /><col className="w-[17%]" /><col className="w-[10%]" /><col className="w-[8%]" />
              <col className="w-[11%]" /><col className="w-[8%]" /><col className="w-[8%]" /><col className="w-[10%]" /><col className="w-[3%]" />
            </colgroup>
          )}
          <thead className="bg-muted/50">
            <tr>
              <th className="text-left px-2 py-1.5 font-medium">Product</th>
              <th className="text-left px-2 py-1.5 font-medium">Variant</th>
              <th className="text-left px-2 py-1.5 font-medium">Unit</th>
              {showBoxes && <th className="text-right px-2 py-1.5 font-medium">Boxes</th>}
              <th className="text-right px-2 py-1.5 font-medium">Qty</th>
              <th className="text-right px-2 py-1.5 font-medium">Price</th>
              <th className="text-right px-2 py-1.5 font-medium">Disc %</th>
              <th className="text-right px-2 py-1.5 font-medium">GST%</th>
              <th className="text-left px-2 py-1.5 font-medium">HSN</th>
              {showBoxes && <th className="text-right px-2 py-1.5 font-medium">Amount</th>}
              <th></th>
            </tr>
          </thead>
          <tbody>
            {items.map((it, i) => {
              const prod = productById.get(it.product_id);
              const variants = (prod?.variants ?? []).filter((v) => v.is_active !== false || v.id === it.variant_id);
              return (
                <tr key={i} className="border-t align-top">
                  <td className="px-2 py-1">
                    <SearchableSelect
                      value={it.product_id}
                      onChange={(v) => handleProductChange(i, v)}
                      placeholder="Select…"
                      accent={accent}
                      options={[
                        { value: "", label: "Select…" },
                        ...(products ?? [])
                          .filter((p) => p.is_active !== false || p.id === it.product_id)
                          .map((p) => ({ value: p.id, label: p.name, meta: p.code ? `SKU ${p.code}` : undefined })),
                      ]}
                    />
                  </td>
                  <td className="px-2 py-1">
                    <SearchableSelect
                      value={it.variant_id}
                      onChange={(v) => {
                        updateItem(i, { variant_id: v, stock_check: null });
                        suggestPrice(i, it.product_id, v, it.quantity);
                        onLineSettled?.(i, { ...it, variant_id: v });
                      }}
                      placeholder={variants.length ? "Any variant" : "No variants"}
                      disabled={!variants.length}
                      accent={accent}
                      options={[
                        { value: "", label: "Any variant" },
                        ...variants.map((v) => ({
                          value: v.id,
                          label: v.sku,
                          meta: [v.size_name, v.colour_name].filter(Boolean).join(" · ") || undefined,
                        })),
                      ]}
                    />
                  </td>
                  <td className="px-2 py-1">
                    <SearchableSelect
                      value={it.unit_id}
                      onChange={(v) => updateItem(i, { unit_id: v })}
                      placeholder="Unit…"
                      accent={accent}
                      options={[
                        { value: "", label: "Unit…" },
                        ...(units ?? []).map((u) => ({ value: u.id, label: u.abbreviation, meta: u.name })),
                      ]}
                    />
                  </td>
                  {showBoxes && (
                    <td className="px-2 py-1">
                      <input type="number" min="0" step="0.01" aria-label={`Line ${i + 1} boxes`} value={it.boxes ?? ""}
                        placeholder={it.pieces_per_box ? "" : "auto"}
                        onChange={(e) => updateItem(i, { boxes: e.target.value, boxes_typed: e.target.value.trim() !== "" })}
                        className={`w-full text-right ${cell}`} />
                      {it.pieces_per_box ? <p className="text-[10px] text-muted-foreground mt-0.5">{it.pieces_per_box}/box</p> : null}
                    </td>
                  )}
                  <td className="px-2 py-1">
                    <input type="number" min="0" step="any" aria-label={`Line ${i + 1} quantity`} value={it.quantity}
                      onChange={(e) => updateItem(i, {
                        quantity: e.target.value,
                        ...(it.boxes_typed ? {} : { boxes: boxesFor(e.target.value, it.pieces_per_box) }),
                      })}
                      onBlur={() => {
                        if (it.price_source) suggestPrice(i, it.product_id, it.variant_id, it.quantity);
                        if (it.product_id) onLineSettled?.(i, it);
                      }}
                      className={`w-full text-right ${cell}`} />
                    {qtyExtra?.(it)}
                  </td>
                  <td className="px-2 py-1">
                    <input type="number" min="0" step="0.01" aria-label={`Line ${i + 1} price`} value={it.is_free ? "0" : it.unit_price}
                      disabled={it.is_free}
                      onChange={(e) => updateItem(i, { unit_price: e.target.value, price_source: "" })}
                      className={`w-full text-right ${cell} disabled:opacity-50`} />
                    {allowFree && (
                      <label className="mt-0.5 flex items-center justify-end gap-1 text-[10px] text-muted-foreground cursor-pointer">
                        <input type="checkbox" aria-label={`Line ${i + 1} free`} checked={!!it.is_free}
                          onChange={(e) => updateItem(i, e.target.checked
                            ? { is_free: true, unit_price: "0", discount_pct: "0", gst_rate: "0", price_source: "" }
                            : { is_free: false, gst_rate: String(Number(productById.get(it.product_id)?.gst_rate ?? 0)) })}
                          className="h-3 w-3 rounded border-input" />
                        Free
                      </label>
                    )}
                    {!it.is_free && it.price_source && (
                      <p className="text-[10px] text-muted-foreground mt-0.5">
                        Suggested from {it.price_source.replace(/_/g, " ")}
                      </p>
                    )}
                  </td>
                  <td className="px-2 py-1">
                    <input type="number" min="0" max="100" step="0.01" aria-label={`Line ${i + 1} discount %`} value={it.discount_pct}
                      disabled={it.is_free}
                      onChange={(e) => updateItem(i, { discount_pct: e.target.value })}
                      className={`w-full text-right ${cell} disabled:opacity-50`} />
                  </td>
                  <td className="px-2 py-1">
                    <input type="number" min="0" max="100" step="0.01" aria-label={`Line ${i + 1} GST %`} value={it.gst_rate}
                      disabled={it.is_free}
                      onChange={(e) => updateItem(i, { gst_rate: e.target.value })}
                      className={`w-full text-right ${cell} disabled:opacity-50`} />
                  </td>
                  <td className="px-2 py-1">
                    <input value={it.hsn_code} maxLength={8} aria-label={`Line ${i + 1} HSN`} onChange={(e) => updateItem(i, { hsn_code: e.target.value })}
                      className={`w-full ${cell}`} placeholder="6111" />
                  </td>
                  {showBoxes && (
                    <td className="px-2 py-1.5 text-right tabular-nums">
                      {it.is_free ? <span className="text-emerald-700 font-medium">Free</span> : formatRupees(lineTotals(it, intrastate).taxable)}
                    </td>
                  )}
                  <td className="px-1 py-1">
                    {items.length > 1 && (
                      <button type="button" aria-label={`Remove line ${i + 1}`} onClick={() => setItems((p) => p.filter((_, idx) => idx !== i))}
                        className="mt-1.5 text-muted-foreground hover:text-destructive">
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!hideSummary && <p className="mt-2 text-right text-xs text-muted-foreground tabular-nums">
        Taxable {formatRupees(sums.taxable)} · {intrastate ? "CGST + SGST" : "IGST"} {formatRupees(sums.tax)} ·{" "}
        <span className="font-semibold text-foreground">Total {formatRupees(sums.taxable + sums.tax)}</span>
      </p>}
    </div>
  );
}
