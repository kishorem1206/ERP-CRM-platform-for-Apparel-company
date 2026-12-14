"use client";
import { Fragment, useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { ModalPortal } from "@/components/shared/modal-portal";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { usePermissions } from "@/lib/permissions";
import { parseApiError } from "@/lib/api-error";
import { fetchLastRate, lastRateNote } from "@/lib/last-rate";
import { rangeText } from "@/lib/po-tolerance";
import { PickBy, ProductWithSkus, productSkuOptions, skuValue, splitSkuValue } from "@/lib/product-sku-options";

const BLUE = "#0049A7";

interface LineItem {
  id?: string;               // an existing line of the PO being edited
  discount_pct?: string;
  notes?: string | null;
  product_id: string;
  variant_id?: string | null;
  unit_id: string;
  ordered_qty: string;
  unit_price: string;
  gst_rate: string;
  tolerance_pct: string;
  rate_note?: string;
}

// How PO line items are shown in the item picker; remembered per browser.
const PICK_BY_KEY = "po-pick-by";
const initialPickBy = (): PickBy =>
  typeof window !== "undefined" && localStorage.getItem(PICK_BY_KEY) === "sku" ? "sku" : "name";

const emptyLine = (): LineItem => ({ product_id: "", unit_id: "", ordered_qty: "1", unit_price: "0", gst_rate: "0", tolerance_pct: "" });

const inr = (v: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(v);
const lineAmount = (it: LineItem) =>
  (parseFloat(it.ordered_qty) || 0) * (parseFloat(it.unit_price) || 0) * (1 + (parseFloat(it.gst_rate) || 0) / 100);

/** A saved PO as GET /purchase/orders/{id} returns it (the fields the form edits). */
export interface EditablePO {
  id: string;
  po_number: string;
  status: string;
  vendor_id: string;
  warehouse_id: string | null;
  order_date: string;
  expected_date: string | null;
  notes: string | null;
  terms: string | null;
  igst_amount: string;
  items: {
    id: string; product_id: string; variant_id: string | null; unit_id: string; ordered_qty: string;
    unit_price: string; gst_rate: string; discount_pct: string; tolerance_pct: string | null; notes: string | null;
  }[];
}

/** Whether a PO may still be edited / deleted: nothing received against it yet. */
export const poEditable = (po: { status: string; items?: { received_qty?: string | number }[] }) =>
  ["draft", "approved"].includes(po.status) && !(po.items ?? []).some((i) => Number(i.received_qty) > 0);
export const poDeletable = (po: { status: string; items?: { received_qty?: string | number }[] }) =>
  ["draft", "approved", "cancelled"].includes(po.status) && !(po.items ?? []).some((i) => Number(i.received_qty) > 0);

const num = (v: string | number | null | undefined) => (v == null || v === "" ? "" : String(Number(v)));

/** New PO, or (with editId) a full edit of a saved one. */
export function POFormModal({ onClose, editId, onSaved }: { onClose: () => void; editId?: string; onSaved?: () => void }) {
  const qc = useQueryClient();
  const isEdit = !!editId;
  const today = new Date().toISOString().slice(0, 10);
  const [vendorId, setVendorId] = useState("");
  const [orderDate, setOrderDate] = useState(today);
  const [expectedDate, setExpectedDate] = useState("");
  const [notes, setNotes] = useState("");
  const [intrastate, setIntrastate] = useState(true);
  const [items, setItems] = useState<LineItem[]>([emptyLine()]);
  const [error, setError] = useState("");
  const [tolFocus, setTolFocus] = useState<number | null>(null);
  const [pickBy, setPickBy] = useState<PickBy>(initialPickBy);
  const choosePickBy = (v: PickBy) => { setPickBy(v); localStorage.setItem(PICK_BY_KEY, v); };
  const { can } = usePermissions();
  const canApprove = can("purchase.approve");
  const [warehouseId, setWarehouseId] = useState<string | null>(null);
  const [terms, setTerms] = useState<string | null>(null);

  const { data: editing, isError: editLoadFailed } = useQuery({
    queryKey: ["po-edit", editId],
    enabled: isEdit,
    staleTime: 0,
    queryFn: async () => (await api.get(`/purchase/orders/${editId}`)).data.data as EditablePO,
  });
  const [filled, setFilled] = useState(false);
  useEffect(() => {
    if (!editing || filled) return;
    setVendorId(editing.vendor_id);
    setOrderDate(editing.order_date);
    setExpectedDate(editing.expected_date ?? "");
    setNotes(editing.notes ?? "");
    setWarehouseId(editing.warehouse_id);
    setTerms(editing.terms);
    setIntrastate(!(Number(editing.igst_amount) > 0));
    setItems(editing.items.map((it) => ({
      id: it.id, product_id: it.product_id, variant_id: it.variant_id, unit_id: it.unit_id,
      ordered_qty: num(it.ordered_qty), unit_price: num(it.unit_price), gst_rate: num(it.gst_rate),
      tolerance_pct: num(it.tolerance_pct), discount_pct: num(it.discount_pct), notes: it.notes,
    })));
    setFilled(true);
  }, [editing, filled]);
  const sendsBackForApproval = isEdit && editing?.status === "approved" && !canApprove;

  const { data: vendors } = useQuery({
    queryKey: ["vendors-list"],
    queryFn: async () => (await api.get("/purchase/vendors?page_size=200")).data.data as { id: string; name: string; supplies_product_types: string[] | null }[],
  });
  const { data: products } = useQuery({
    queryKey: ["products-list"],
    queryFn: async () => (await api.get("/products?page_size=200")).data.data as (ProductWithSkus & { product_type: string; unit_id: string | null; gst_rate?: number | string | null })[],
  });
  const selectedVendor = (vendors ?? []).find((v) => v.id === vendorId);
  const availableProducts = selectedVendor?.supplies_product_types?.length
    ? (products ?? []).filter((p) => selectedVendor.supplies_product_types!.includes(p.product_type))
    : (products ?? []);
  const skuOptions = productSkuOptions(availableProducts, pickBy);
  const { data: units } = useQuery({
    queryKey: ["units-list"],
    queryFn: async () => (await api.get("/master/units")).data.data ?? [],
  });

  // A PO starts as a draft; GRNs can only be booked against an approved one,
  // so "Create & Approve" saves the extra trip to the PO page.
  const lineBody = (it: LineItem) => ({
    ...(it.id ? { id: it.id } : {}),
    product_id: it.product_id,
    variant_id: it.variant_id || null,
    unit_id: it.unit_id,
    ordered_qty: parseFloat(it.ordered_qty),
    unit_price: parseFloat(it.unit_price),
    gst_rate: parseFloat(it.gst_rate),
    discount_pct: it.discount_pct ? parseFloat(it.discount_pct) : 0,
    tolerance_pct: it.tolerance_pct === "" ? null : parseFloat(it.tolerance_pct),
    notes: it.notes ?? null,
  });

  const mut = useMutation({
    mutationFn: async (approve: boolean) => {
      if (isEdit) {
        await api.put(`/purchase/orders/${editId}`, {
          vendor_id: vendorId,
          warehouse_id: warehouseId,
          order_date: orderDate,
          expected_date: expectedDate || null,
          notes: notes || null,
          terms,
          intrastate,
          items: items.map(lineBody),
        });
        return;
      }
      const res = await api.post("/purchase/orders", {
        vendor_id: vendorId,
        order_date: orderDate,
        expected_date: expectedDate || null,
        notes: notes || null,
        intrastate,
        items: items.map((it) => ({
          product_id: it.product_id,
          variant_id: it.variant_id || null,
          unit_id: it.unit_id,
          ordered_qty: parseFloat(it.ordered_qty),
          unit_price: parseFloat(it.unit_price),
          gst_rate: parseFloat(it.gst_rate),
          tolerance_pct: it.tolerance_pct === "" ? null : parseFloat(it.tolerance_pct),
        })),
      });
      if (approve) await api.post(`/purchase/orders/${res.data.data.id}/approve`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
      if (isEdit) {
        qc.invalidateQueries({ queryKey: ["doc-purchase-order", editId] });
        qc.invalidateQueries({ queryKey: ["po-edit", editId] });
      }
      onSaved?.();
      onClose();
    },
    onError: (e: unknown) => {
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
      setError(parseApiError(e, isEdit ? "Could not save the changes to this PO" : "Failed to create purchase order"));
    },
  });
  const orderTotal = items.reduce((sum, it) => sum + lineAmount(it), 0);
  const unitAbbr = (unitId: string) =>
    (units ?? []).find((u: { id: string; abbreviation: string }) => u.id === unitId)?.abbreviation as string | undefined;

  const updateItem = (i: number, k: keyof LineItem, v: string) =>
    setItems((prev) => prev.map((it, idx) => (idx === i ? { ...it, [k]: v } : it)));

  // Picking a SKU (a product, or one colour / size / dia of it) fills its
  // unit, GST and the latest rate paid for the product.
  const pickProduct = async (i: number, value: string) => {
    const { product_id: productId, variant_id } = splitSkuValue(value);
    const product = (products ?? []).find((p) => p.id === productId);
    setItems((prev) => prev.map((it, idx) => (idx === i ? {
      ...it, product_id: productId, variant_id, unit_id: product?.unit_id ?? it.unit_id, rate_note: undefined,
      gst_rate: product?.gst_rate != null ? String(Number(product.gst_rate)) : it.gst_rate,
    } : it)));
    if (!productId) return;
    const rate = await fetchLastRate(productId, vendorId);
    if (!rate) return;
    setItems((prev) => prev.map((it, idx) =>
      idx === i && it.product_id === productId
        ? { ...it, unit_price: String(Number(rate.unit_price)), rate_note: lastRateNote(rate) }
        : it));
  };

  return (
    <ModalPortal>
    <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
      <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">{isEdit ? `Edit ${editing?.po_number ?? "Purchase Order"}` : "New Purchase Order"}</h2>
          <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        {isEdit && !filled ? (
          <p className="p-5 text-sm text-muted-foreground">{editLoadFailed ? "Could not load this PO." : "Loading…"}</p>
        ) : (
        <form
          className="overflow-y-auto p-5 space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            setError("");
            const submitter = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
            mut.mutate(submitter?.value === "approve");
          }}
        >
          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2">
              <label className="text-xs font-medium text-muted-foreground">Vendor *</label>
              <div className="mt-1">
                <SearchableSelect
                  value={vendorId}
                  onChange={setVendorId}
                  placeholder="Select vendor…"
                  accent={BLUE}
                  options={(vendors ?? []).map((v: { id: string; name: string }) => ({
                    value: v.id,
                    label: v.name,
                  }))}
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Order Date *</label>
              <DatePicker value={orderDate} onChange={(v) => setOrderDate(v)} required />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Expected Date</label>
              <DatePicker value={expectedDate} onChange={(v) => setExpectedDate(v)} />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <input type="checkbox" id="intrastate-po" checked={intrastate} onChange={(e) => setIntrastate(e.target.checked)}
              className="rounded border-input" />
            <label htmlFor="intrastate-po" className="text-sm">Intrastate (CGST+SGST)</label>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-3">
                <span className="text-xs font-medium text-muted-foreground">Line Items *</span>
                <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <span>Show items by</span>
                  <div className="inline-flex rounded-md border border-border p-0.5">
                    {([["name", "Style name"], ["sku", "SKU"]] as const).map(([v, label]) => (
                      <button key={v} type="button" onClick={() => choosePickBy(v)}
                        className={`px-2 py-0.5 rounded font-semibold ${pickBy === v ? "text-white" : "hover:bg-muted"}`}
                        style={pickBy === v ? { background: BLUE } : undefined}>
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
              <button type="button" onClick={() => setItems((p) => [...p, emptyLine()])}
                className="text-xs text-primary hover:underline">+ Add item</button>
            </div>
            <div className="border rounded overflow-x-auto">
              <table className="w-full min-w-[840px] text-xs">
                <thead className="bg-muted/50">
                  <tr>
                    <th className="text-left px-2 py-1.5 font-medium">Product</th>
                    <th className="text-left px-2 py-1.5 font-medium">Unit</th>
                    <th className="text-right px-2 py-1.5 font-medium">Qty</th>
                    <th className="text-right px-2 py-1.5 font-medium">Price</th>
                    <th className="text-right px-2 py-1.5 font-medium">GST%</th>
                    <th className="text-right px-2 py-1.5 font-medium" title="How far the received quantity may be from the ordered quantity, either way, before closing the PO needs admin approval. Internal only — not printed on the PO.">Tolerance ±%</th>
                    <th className="text-right px-2 py-1.5 font-medium">Amount</th>
                    <th className="w-6"></th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it, i) => (
                    <Fragment key={i}>
                    <tr className="border-t">
                      <td className="px-2 py-1 min-w-[220px]">
                        <SearchableSelect
                          value={skuValue(it.product_id, it.variant_id)}
                          onChange={(v) => pickProduct(i, v)}
                          placeholder={pickBy === "sku" ? "Search SKU…" : "Search style name…"}
                          accent={BLUE}
                          options={skuOptions}
                        />
                      </td>
                      <td className="px-2 py-1 min-w-[100px]">
                        <SearchableSelect
                          value={it.unit_id}
                          onChange={(v) => updateItem(i, "unit_id", v)}
                          placeholder="Unit…"
                          accent={BLUE}
                          options={(units ?? []).map((u: { id: string; abbreviation: string }) => ({
                            value: u.id,
                            label: u.abbreviation,
                          }))}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0.01" step="0.01" required value={it.ordered_qty}
                          onChange={(e) => updateItem(i, "ordered_qty", e.target.value)}
                          className="w-20 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="0.01" required value={it.unit_price}
                          onChange={(e) => updateItem(i, "unit_price", e.target.value)}
                          className="w-24 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" max="28" step="0.1" value={it.gst_rate}
                          onChange={(e) => updateItem(i, "gst_rate", e.target.value)}
                          className="w-16 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" max="100" step="0.1" value={it.tolerance_pct} placeholder="0"
                          onChange={(e) => updateItem(i, "tolerance_pct", e.target.value)}
                          onFocus={() => setTolFocus(i)} onBlur={() => setTolFocus((f) => (f === i ? null : f))}
                          className="w-16 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1 text-right tabular-nums whitespace-nowrap">{inr(lineAmount(it))}</td>
                      <td className="px-1 py-1">
                        {items.length > 1 && (
                          <button type="button" onClick={() => setItems((p) => p.filter((_, idx) => idx !== i))}
                            className="text-muted-foreground hover:text-destructive">
                            <Trash2 className="h-3 w-3" />
                          </button>
                        )}
                      </td>
                    </tr>
                    {it.rate_note && (
                      <tr>
                        <td colSpan={8} className="px-2 pb-1.5 text-[11px] text-muted-foreground">{it.rate_note}</td>
                      </tr>
                    )}
                    {(tolFocus === i || (parseFloat(it.tolerance_pct) || 0) > 0) && (parseFloat(it.ordered_qty) || 0) > 0 && (
                      <tr>
                        <td colSpan={8} className="px-2 pb-2">
                          <span className="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px]"
                            style={{ borderColor: `${BLUE}40`, background: `${BLUE}0D`, color: BLUE }}>
                            {(parseFloat(it.tolerance_pct) || 0) > 0 ? (
                              <>Allowed on receipt: <b>{rangeText(parseFloat(it.ordered_qty), it.tolerance_pct, unitAbbr(it.unit_id))}</b> (±{it.tolerance_pct}%) — outside this, closing the PO needs admin approval</>
                            ) : (
                              <>No tolerance: only <b>{rangeText(parseFloat(it.ordered_qty), 0, unitAbbr(it.unit_id)).replace("exactly ", "")}</b> closes without admin approval. Enter a % to allow some variation.</>
                            )}
                          </span>
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t bg-muted/30">
                    <td colSpan={6} className="px-2 py-1.5 text-right font-medium">Total (incl. GST)</td>
                    <td className="px-2 py-1.5 text-right font-semibold tabular-nums whitespace-nowrap">{inr(orderTotal)}</td>
                    <td></td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>

          <div>
            <label className="text-xs font-medium text-muted-foreground">Notes</label>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
          </div>
          {sendsBackForApproval && (
            <p className="text-xs text-amber-700 dark:text-amber-400">This PO is approved. Saving changes sends it back to draft for approval again.</p>
          )}
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            {isEdit ? (
              <button type="submit" value="save" disabled={mut.isPending}
                className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
                {mut.isPending ? "Saving…" : "Save changes"}
              </button>
            ) : (<>
            <button type="submit" value="draft" disabled={mut.isPending}
              className={canApprove
                ? "px-4 py-1.5 rounded border border-input text-sm hover:bg-muted disabled:opacity-60"
                : "px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60"}>
              {mut.isPending ? "Saving…" : canApprove ? "Save as Draft" : "Create PO"}
            </button>
            {canApprove && (
              <button type="submit" value="approve" disabled={mut.isPending}
                className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
                {mut.isPending ? "Saving…" : "Create & Approve"}
              </button>
            )}
            </>)}
          </div>
        </form>
        )}
      </div>
    </div>
    </ModalPortal>
  );
}
