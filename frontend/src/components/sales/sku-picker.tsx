"use client";
// "Select products": pick many SKUs at once for an order form. Filters by
// product (name, code or SKU), brand, category, sub-category, colours and
// sizes; each row shows the rate from the order's price list, free stock
// (in stock less what open orders already hold) and pieces per box. Every
// filter narrows the others' choices. Rates are re-checked for the chosen
// quantities when the rows are added, so quantity price breaks apply.
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";

export interface PickerRow {
  product_id: string; variant_id: string | null; product_name: string; product_code: string | null; sku: string | null;
  colour_id: string | null; colour_name: string | null; size_id: string | null; size_name: string | null;
  unit_id: string | null; hsn_code: string | null; gst_rate: string | null; pieces_per_box: number | null;
  rate: string; rate_source: string; stock: string; committed: string; free: string;
}
interface Facet { id: string; name: string }
interface PickerResult {
  rows: PickerRow[]; total: number; truncated: boolean;
  facets: { brands: Facet[]; categories: Facet[]; sub_categories: Facet[]; colours: Facet[]; sizes: Facet[] };
}
/** A row picked with its quantity and the rate for that quantity. */
export interface PickedRow extends PickerRow { quantity: number }

const key = (r: { product_id: string; variant_id: string | null }) => `${r.product_id}|${r.variant_id ?? ""}`;
const num = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const labelCls = "text-xs font-medium text-muted-foreground";

/** Pick several values with a SearchableSelect; chosen ones show as removable chips. */
function MultiPick({ label, accent, options, value, onChange }: {
  label: string; accent: string; options: Facet[]; value: string[]; onChange: (v: string[]) => void;
}) {
  const names = new Map(options.map((o) => [o.id, o.name]));
  return (
    <div>
      <label className={labelCls}>{label}</label>
      <SearchableSelect
        value=""
        onChange={(v) => { if (v && !value.includes(v)) onChange([...value, v]); }}
        placeholder={value.length ? `Add another ${label.toLowerCase()}…` : `Any ${label.toLowerCase()}`}
        accent={accent}
        clearable={false}
        options={options.filter((o) => !value.includes(o.id)).map((o) => ({ value: o.id, label: o.name }))}
      />
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-1">
          {value.map((v) => (
            <span key={v} className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[11px]">
              {names.get(v) ?? "…"}
              <button type="button" aria-label={`Remove ${label.toLowerCase()} ${names.get(v) ?? ""}`}
                onClick={() => onChange(value.filter((x) => x !== v))} className="text-muted-foreground hover:text-foreground">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function SkuPicker({ customerId, priceListId, onDate, accent, onAdd, onClose }: {
  customerId: string; priceListId: string; onDate: string; accent: string;
  onAdd: (rows: PickedRow[]) => void; onClose: () => void;
}) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [brand, setBrand] = useState("");
  const [category, setCategory] = useState("");
  const [subCategory, setSubCategory] = useState("");
  const [colours, setColours] = useState<string[]>([]);
  const [sizes, setSizes] = useState<string[]>([]);
  const [qty, setQty] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<Record<string, PickerRow>>({});
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => { const t = setTimeout(() => setDebounced(search.trim()), 300); return () => clearTimeout(t); }, [search]);

  const filters = {
    search: debounced || null, brand_id: brand || null, category_id: category || null, sub_category_id: subCategory || null,
    colour_ids: colours, size_ids: sizes, customer_id: customerId || null, price_list_id: priceListId || null, on_date: onDate || null,
  };
  const { data, isFetching, isError, error, refetch } = useQuery({
    queryKey: ["sku-picker", filters],
    queryFn: () => api.post("/sales/sku-picker", filters).then((r) => r.data.data as PickerResult),
    placeholderData: (prev) => prev,
  });
  const rows = data?.rows ?? [];

  // Rows keep their quantity when a filter hides them; picked rows are added too.
  useEffect(() => {
    if (!data) return;
    setPicked((prev) => {
      const next = { ...prev };
      for (const r of data.rows) if (next[key(r)]) next[key(r)] = r;
      return next;
    });
  }, [data]);

  const setRowQty = (r: PickerRow, v: string) => {
    setQty((q) => ({ ...q, [key(r)]: v }));
    setPicked((p) => {
      const next = { ...p };
      if (Number(v) > 0) next[key(r)] = r; else delete next[key(r)];
      return next;
    });
  };

  const groups = useMemo(() => {
    const m = new Map<string, PickerRow[]>();
    for (const r of rows) m.set(r.product_id, [...(m.get(r.product_id) ?? []), r]);
    return [...m.values()];
  }, [rows]);

  const chosen = Object.values(picked).map((r) => ({ ...r, quantity: Number(qty[key(r)]) || 0 })).filter((r) => r.quantity > 0);
  const totalQty = chosen.reduce((s, r) => s + r.quantity, 0);
  const totalBoxes = chosen.reduce((s, r) => s + (r.pieces_per_box ? r.quantity / r.pieces_per_box : 0), 0);
  const badQty = Object.entries(qty).some(([, v]) => v.trim() !== "" && !(Number(v) >= 0));

  const add = async () => {
    if (!chosen.length) return;
    setAdding(true); setErr("");
    try {
      // The rate for each chosen quantity (price breaks), in one call.
      const res = await api.post("/sales/sku-picker/rates", {
        customer_id: customerId || null, price_list_id: priceListId || null, on_date: onDate || null,
        lines: chosen.map((r) => ({ product_id: r.product_id, variant_id: r.variant_id, quantity: r.quantity })),
      });
      const rates = (res.data.data ?? []) as { unit_price: string; source: string }[];
      onAdd(chosen.map((r, i) => ({ ...r, rate: rates[i]?.unit_price ?? r.rate, rate_source: rates[i]?.source ?? r.rate_source })));
    } catch (e) {
      setErr(parseApiError(e, "The rates could not be worked out. Try again."));
    } finally {
      setAdding(false);
    }
  };

  const f = data?.facets;
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-6xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Select products</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-5 space-y-4">
        <div className="grid grid-cols-3 lg:grid-cols-6 gap-3">
          <label className="block col-span-3 lg:col-span-2">
            <span className={labelCls}>Product</span>
            <input type="search" value={search} maxLength={100} onChange={(e) => setSearch(e.target.value)}
              placeholder="Name, code or SKU"
              className="mt-1 w-full rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </label>
          <div>
            <label className={labelCls}>Brand</label>
            <SearchableSelect value={brand} onChange={setBrand} placeholder="Any brand" accent={accent}
              options={[{ value: "", label: "Any brand" }, ...(f?.brands ?? []).map((o) => ({ value: o.id, label: o.name }))]} />
          </div>
          <div>
            <label className={labelCls}>Category</label>
            <SearchableSelect value={category} onChange={(v) => { setCategory(v); setSubCategory(""); }} placeholder="Any category" accent={accent}
              options={[{ value: "", label: "Any category" }, ...(f?.categories ?? []).map((o) => ({ value: o.id, label: o.name }))]} />
          </div>
          <div>
            <label className={labelCls}>Sub Category</label>
            <SearchableSelect value={subCategory} onChange={setSubCategory} placeholder="Any sub category" accent={accent}
              options={[{ value: "", label: "Any sub category" }, ...(f?.sub_categories ?? []).map((o) => ({ value: o.id, label: o.name }))]} />
          </div>
          <div className="hidden lg:block" />
          <div className="col-span-3 lg:col-span-3">
            <MultiPick label="Colour" accent={accent} options={f?.colours ?? []} value={colours} onChange={setColours} />
          </div>
          <div className="col-span-3 lg:col-span-3">
            <MultiPick label="Size" accent={accent} options={f?.sizes ?? []} value={sizes} onChange={setSizes} />
          </div>
        </div>

        <div className="border rounded overflow-auto max-h-[50vh]">
          <table className="w-full text-xs">
            <thead className="bg-muted/50 sticky top-0">
              <tr>
                <th className="text-left px-2 py-1.5 font-medium">Product / SKU</th>
                <th className="text-left px-2 py-1.5 font-medium">Colour</th>
                <th className="text-left px-2 py-1.5 font-medium">Size</th>
                <th className="text-right px-2 py-1.5 font-medium w-24">Qty</th>
                <th className="text-right px-2 py-1.5 font-medium">Rate</th>
                <th className="text-right px-2 py-1.5 font-medium">Stock</th>
                <th className="text-right px-2 py-1.5 font-medium">Pcs / box</th>
                <th className="text-right px-2 py-1.5 font-medium">Boxes</th>
              </tr>
            </thead>
            <tbody>
              {isError ? (
                <tr><td colSpan={8} className="px-3 py-6 text-center">
                  <span role="alert" className="text-destructive">{parseApiError(error, "The products could not be loaded.")}</span>{" "}
                  <button type="button" onClick={() => refetch()} className="underline">Try again</button>
                </td></tr>
              ) : !data ? (
                <tr><td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">Loading…</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">No products match these filters.</td></tr>
              ) : groups.map((g) => (
                g.map((r, i) => {
                  const q = qty[key(r)] ?? "";
                  const free = Number(r.free);
                  return (
                    <tr key={key(r)} className={`border-t ${i === 0 ? "border-t-2" : ""}`}>
                      <td className="px-2 py-1">
                        {i === 0 && <div className="font-medium">{r.product_name}</div>}
                        <div className="text-[11px] text-muted-foreground">{r.sku ?? r.product_code}</div>
                      </td>
                      <td className="px-2 py-1">{r.colour_name ?? "—"}</td>
                      <td className="px-2 py-1">{r.size_name ?? "—"}</td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="any" value={q} aria-label={`Qty for ${r.sku ?? r.product_name}`}
                          onChange={(e) => setRowQty(r, e.target.value)}
                          className="w-full text-right rounded border border-input bg-background px-1.5 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1 text-right tabular-nums">
                        {r.rate_source === "not_found" ? <span className="text-amber-600">No rate</span> : formatRupees(r.rate)}
                      </td>
                      <td className={`px-2 py-1 text-right tabular-nums ${Number(q) > free ? "text-amber-600" : ""}`}
                        title={`${num(r.stock)} in stock, ${num(r.committed)} held by open orders`}>
                        {num(free)}
                      </td>
                      <td className="px-2 py-1 text-right tabular-nums">{r.pieces_per_box ?? "—"}</td>
                      <td className="px-2 py-1 text-right tabular-nums">
                        {r.pieces_per_box && Number(q) > 0 ? num(Number(q) / r.pieces_per_box) : "—"}
                      </td>
                    </tr>
                  );
                })
              ))}
            </tbody>
          </table>
        </div>
        {data?.truncated && (
          <p className="text-[11px] text-amber-600">Showing the first {data.rows.length} of {data.total} SKUs. Narrow the filters to see the rest.</p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
          <p className="text-xs text-muted-foreground tabular-nums">
            {isFetching && data ? "Updating… · " : ""}
            Selected <span className="font-semibold text-foreground">{chosen.length}</span> SKUs · Total selected qty{" "}
            <span className="font-semibold text-foreground">{num(totalQty)}</span>
            {totalBoxes > 0 && <> · Boxes <span className="font-semibold text-foreground">{num(totalBoxes)}</span></>}
          </p>
          <div className="flex items-center gap-3">
            {err ? <p role="alert" className="text-xs text-destructive">{err}</p>
              : badQty && <p className="text-xs text-destructive">Quantities can&apos;t be negative.</p>}
            <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button type="button" onClick={add} disabled={!chosen.length || badQty || adding}
              className="px-4 py-1.5 rounded text-white text-sm disabled:opacity-60" style={{ background: accent }}>
              {adding ? "Adding…" : `Add ${chosen.length || ""} to order`}
            </button>
          </div>
        </div>
      </div>
    </ModalShell>
  );
}
