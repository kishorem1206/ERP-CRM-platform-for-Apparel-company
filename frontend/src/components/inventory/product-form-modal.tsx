"use client";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useCreateMaster } from "@/lib/use-create-master";
import { usePermissions } from "@/lib/permissions";
import { KIND_LABELS, ProductKind, RAW_KINDS } from "@/lib/product-kinds";
import { useQuickHsn } from "./quick-hsn";

const ACCENT = "#0F78FF";
const inputCls = "w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";

interface MasterItem { id: string; name: string }
interface CategoryItem extends MasterItem { product_type: string | null }
interface HsnItem { id: string; hsn: string; description: string | null; gst_rate: string }
export interface Variant {
  id: string; sku: string; colour_id: string | null; colour_name: string | null; size_id: string | null;
  size_name: string | null; style_part_id: string | null; dia: string | null; is_active: boolean;
}
interface ProductDetail {
  id: string; code: string; name: string; product_type: ProductKind;
  category_id: string | null; brand_id: string | null; unit_id: string | null; hsn_id: string | null;
  mrp: string | null; dealer_price: string | null; cost_price: string | null; wholesale_price: string | null;
  description: string | null; fabric_type: string | null; fabric_composition: string | null;
  gsm: string | null; construction: string | null; fit: string | null; season: string | null;
  gender: string | null; is_active: boolean; variants: Variant[];
}

const EMPTY = {
  code: "", name: "", product_type: "fabric" as ProductKind,
  category_id: "", brand_id: "", unit_id: "", hsn_id: "",
  cost_price: "", mrp: "", dealer_price: "", wholesale_price: "",
  fabric_type: "", fabric_composition: "", gsm: "", construction: "",
  fit: "", season: "", gender: "", description: "",
};
type Form = typeof EMPTY;

const NAME_HINT: Record<ProductKind, string> = {
  fabric: "e.g. 30s-VL-S/J", yarn: "e.g. 30s VL Viscose Lycra", trim: "e.g. Elastic 25mm",
  packing: "e.g. Polybag 12x16", raw_material: "e.g. Fusing roll", finished_good: "e.g. IC-298",
};
const SKU_HINT: Record<ProductKind, string> = {
  fabric: "SKUs add dia and colour to this name: 30s-VL-S/J-34dia-Grey",
  yarn: "SKUs add the colour to this name when you keep colours apart",
  trim: "SKUs add size or colour to this name, e.g. Button-18L-White",
  packing: "SKUs add size or colour to this name when needed",
  raw_material: "SKUs add size or colour to this name when needed",
  finished_good: "SKUs add size and colour: IC-298-XL-White (size only when packed in boxes)",
};

/** Add (raw materials only) or edit a product. Finished goods are made by
 *  saving a Style, so they can be edited here but not added. */
export function ProductFormModal({ productId, onClose }: { productId?: string; onClose: () => void }) {
  const isEdit = !!productId;
  const qc = useQueryClient();
  const [form, setForm] = useState<Form | null>(isEdit ? null : EMPTY);
  const [isActive, setIsActive] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const hsnCreate = useQuickHsn();
  const createBrand = useCreateMaster("brand");
  const { can } = usePermissions();
  // Without edit rights an existing product opens read-only.
  const readOnly = isEdit && !can("master_data.edit");

  const { data: product } = useQuery<ProductDetail>({
    queryKey: ["product", productId],
    queryFn: async () => (await api.get(`/products/${productId}`)).data.data,
    enabled: isEdit,
  });
  const { data: categories } = useQuery<CategoryItem[]>({
    queryKey: ["master-categories"],
    queryFn: async () => (await api.get("/master/categories")).data.data,
  });
  const { data: brands } = useQuery<MasterItem[]>({
    queryKey: ["master-brands"],
    queryFn: async () => (await api.get("/master/brands")).data.data,
  });
  const { data: units } = useQuery<MasterItem[]>({
    queryKey: ["master-units"],
    queryFn: async () => (await api.get("/master/units")).data.data,
  });
  const { data: hsnList } = useQuery<HsnItem[]>({
    queryKey: ["master-hsn"],
    queryFn: async () => (await api.get("/master/hsn")).data.data,
  });

  useEffect(() => {
    if (!product || form) return;
    setForm({
      code: product.code, name: product.name, product_type: product.product_type,
      category_id: product.category_id ?? "", brand_id: product.brand_id ?? "", unit_id: product.unit_id ?? "",
      hsn_id: product.hsn_id ?? "", cost_price: product.cost_price ?? "", mrp: product.mrp ?? "",
      dealer_price: product.dealer_price ?? "", wholesale_price: product.wholesale_price ?? "",
      fabric_type: product.fabric_type ?? "", fabric_composition: product.fabric_composition ?? "",
      gsm: product.gsm ?? "", construction: product.construction ?? "",
      fit: product.fit ?? "", season: product.season ?? "", gender: product.gender ?? "",
      description: product.description ?? "",
    });
    setIsActive(product.is_active);
  }, [product, form]);

  const kind = form?.product_type ?? "fabric";
  const isFinished = kind === "finished_good";
  const kindCategories = useMemo(
    () => (categories ?? []).filter((c) => c.product_type === kind || c.product_type == null),
    [categories, kind],
  );
  const createCategory = can("master_data.create")
    ? async (name: string) => {
        const res = await api.post("/master/categories", { name, product_type: kind });
        await qc.invalidateQueries({ queryKey: ["master-categories"] });
        return res.data.data.id as string;
      }
    : undefined;

  const mutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      isEdit ? api.patch(`/products/${productId}`, payload) : api.post("/products", payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["products"] });
      if (isEdit) qc.invalidateQueries({ queryKey: ["product", productId] });
      onClose();
    },
    onError: (err: unknown) => setError(parseApiError(err, isEdit ? "Failed to update product." : "Failed to create product.")),
  });

  function set(k: keyof Form, v: string) {
    setForm((f) => (f ? { ...f, [k]: v } : f));
  }
  function setKind(v: string) {
    setForm((f) => {
      if (!f) return f;
      const cat = (categories ?? []).find((c) => c.id === f.category_id);
      // A category of another kind no longer fits.
      return { ...f, product_type: v as ProductKind, category_id: cat && cat.product_type && cat.product_type !== v ? "" : f.category_id };
    });
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!form) return;
    setError(null);
    if (!isEdit && !form.code.trim()) { setError("SKU is required."); return; }
    if (!form.name.trim()) { setError("Name is required."); return; }
    const num = (v: string) => (v === "" ? null : Number(v));
    const txt = (v: string) => v.trim() || null;
    const payload: Record<string, unknown> = {
      name: form.name.trim(),
      category_id: form.category_id || null, brand_id: form.brand_id || null,
      unit_id: form.unit_id || null, hsn_id: form.hsn_id || null,
      cost_price: num(form.cost_price), mrp: num(form.mrp), dealer_price: num(form.dealer_price),
      wholesale_price: num(form.wholesale_price), description: txt(form.description),
      fabric_type: txt(form.fabric_type), fabric_composition: txt(form.fabric_composition),
      gsm: num(form.gsm), construction: txt(form.construction),
      fit: txt(form.fit), season: txt(form.season), gender: txt(form.gender),
    };
    if (isEdit) {
      payload.is_active = isActive;
      if (!isFinished && product && form.product_type !== product.product_type) payload.product_type = form.product_type;
    } else {
      payload.code = form.code.trim();
      payload.product_type = form.product_type;
      for (const k of Object.keys(payload)) if (payload[k] === null) delete payload[k];
    }
    mutation.mutate(payload);
  }

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      {hsnCreate.modal}
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <h2 className="text-base font-semibold">{readOnly ? "Product Details" : isEdit ? "Edit Product" : "Add Raw Material"}</h2>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground transition-colors"><X className="h-4 w-4" /></button>
      </div>

      {!form ? (
        <div className="px-6 py-10 text-sm text-muted-foreground">Loading…</div>
      ) : (
        <form onSubmit={handleSubmit} className="px-6 py-5 space-y-5">
          <fieldset disabled={readOnly} className="space-y-5 min-w-0">
          {/* What it is */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="space-y-1">
              <label className="text-xs font-medium">Group</label>
              <div className="h-[38px] flex items-center px-3 rounded-xl border bg-muted text-sm text-muted-foreground">
                {isFinished ? "Finished Goods" : "Raw Materials"}
              </div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">Kind <span className="text-[#1D0DB0]">*</span></label>
              {isFinished ? (
                <div className="h-[38px] flex items-center px-3 rounded-xl border bg-muted text-sm text-muted-foreground">{KIND_LABELS.finished_good}</div>
              ) : (
                <SearchableSelect disabled={readOnly} value={kind} onChange={setKind} accent={ACCENT} clearable={false}
                  options={RAW_KINDS.map((k) => ({ value: k.value, label: k.label }))} />
              )}
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">Sub-category</label>
              <SearchableSelect disabled={readOnly}
                value={form.category_id} onChange={(v) => set("category_id", v)}
                placeholder={`— ${KIND_LABELS[kind].toLowerCase()} sub-category —`} accent={ACCENT}
                onCreate={createCategory} createNoun={`${KIND_LABELS[kind].toLowerCase()} sub-category`}
                options={[{ value: "", label: "— none —" }, ...kindCategories.map((c) => ({ value: c.id, label: c.name }))]}
              />
            </div>
          </div>
          {!isEdit && (
            <p className="-mt-2 text-[11px] text-muted-foreground">
              Finished goods aren&rsquo;t added here: saving a Style in Production &rsaquo; Styles creates its product and SKUs.
            </p>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1">
              <label className="text-xs font-medium">SKU {!isEdit && <span className="text-[#1D0DB0]">*</span>}</label>
              {isEdit ? (
                <input value={form.code} disabled className={`${inputCls} bg-muted text-muted-foreground`} />
              ) : (
                <input value={form.code} onChange={(e) => set("code", e.target.value)} placeholder="e.g. FAB-30VL" required className={inputCls} />
              )}
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">Name <span className="text-[#1D0DB0]">*</span></label>
              <input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder={NAME_HINT[kind]} required className={inputCls} />
              <p className="text-[11px] text-muted-foreground">{SKU_HINT[kind]}</p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="space-y-1">
              <label className="text-xs font-medium">Unit</label>
              <SearchableSelect disabled={readOnly} value={form.unit_id} onChange={(v) => set("unit_id", v)} placeholder="— select —" accent={ACCENT}
                options={[{ value: "", label: "— select —" }, ...(units ?? []).map((u) => ({ value: u.id, label: u.name }))]} />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">HSN Code</label>
              <SearchableSelect disabled={readOnly} value={form.hsn_id} onChange={(v) => set("hsn_id", v)} placeholder="— select —" accent={ACCENT}
                onCreate={hsnCreate.onCreate} createNoun="HSN code"
                options={[{ value: "", label: "— select —" }, ...(hsnList ?? []).map((h) => ({
                  value: h.id, label: `${h.hsn} — ${h.description ?? ""}`, meta: `${Number(h.gst_rate)}% GST`,
                }))]} />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">Brand</label>
              <SearchableSelect disabled={readOnly} value={form.brand_id} onChange={(v) => set("brand_id", v)} placeholder="— select —" accent={ACCENT}
                onCreate={createBrand} createNoun="brand"
                options={[{ value: "", label: "— select —" }, ...(brands ?? []).map((b) => ({ value: b.id, label: b.name }))]} />
            </div>
          </div>

          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Pricing</p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              {([["cost_price", "Cost Price"], ["mrp", "MRP"], ["dealer_price", "Dealer Price"], ["wholesale_price", "Wholesale Price"]] as const).map(([key, label]) => (
                <div key={key} className="space-y-1">
                  <label className="text-xs font-medium">{label}</label>
                  <input type="number" min="0" step="0.01" value={form[key]} onChange={(e) => set(key, e.target.value)} placeholder="0.00" className={inputCls} />
                </div>
              ))}
            </div>
            <p className="text-[11px] text-muted-foreground mt-1.5">
              Wholesale Price is the default price used when creating Sales Orders/Quotations, unless a customer-specific or list price applies.
            </p>
          </div>

          {kind === "fabric" && (
            <div>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Fabric Details</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="space-y-1"><label className="text-xs font-medium">Fabric Type</label>
                  <input value={form.fabric_type} onChange={(e) => set("fabric_type", e.target.value)} placeholder="e.g. Single Jersey" className={inputCls} /></div>
                <div className="space-y-1"><label className="text-xs font-medium">Composition</label>
                  <input value={form.fabric_composition} onChange={(e) => set("fabric_composition", e.target.value)} placeholder="e.g. 30s Viscose Lycra" className={inputCls} /></div>
                <div className="space-y-1"><label className="text-xs font-medium">GSM</label>
                  <input type="number" min="0" step="0.01" value={form.gsm} onChange={(e) => set("gsm", e.target.value)} placeholder="160" className={inputCls} /></div>
                <div className="space-y-1"><label className="text-xs font-medium">Construction</label>
                  <input value={form.construction} onChange={(e) => set("construction", e.target.value)} placeholder="e.g. S/J" className={inputCls} /></div>
              </div>
            </div>
          )}

          {isFinished && (
            <div>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Style Details</p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {([["fit", "Fit", "e.g. Regular"], ["season", "Season", "e.g. Summer 2025"], ["gender", "Gender", "e.g. Men / Women / Kids"]] as const).map(([key, label, ph]) => (
                  <div key={key} className="space-y-1">
                    <label className="text-xs font-medium">{label}</label>
                    <input value={form[key]} onChange={(e) => set(key, e.target.value)} placeholder={ph} className={inputCls} />
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-1">
            <label className="text-xs font-medium">Description</label>
            <textarea value={form.description} onChange={(e) => set("description", e.target.value)} rows={2} placeholder="Optional notes..." className={`${inputCls} resize-none`} />
          </div>

          {isEdit && (
            <div className="flex items-center gap-2">
              <button type="button" onClick={() => setIsActive((v) => !v)} className="flex items-center gap-2 text-sm font-medium">
                <span className="w-9 h-5 rounded-full relative transition-colors" style={{ background: isActive ? ACCENT : "hsl(var(--muted))" }}>
                  <span className="absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all" style={{ left: isActive ? "18px" : "2px" }} />
                </span>
                {isActive ? "Active" : "Inactive"}
              </button>
            </div>
          )}

          </fieldset>
          {error && (
            <p className="text-xs rounded-xl px-3 py-2 border" style={{ background: "#1D0DB00D", borderColor: "#1D0DB04D", color: "#1D0DB0" }}>{error}</p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted transition-colors">{readOnly ? "Close" : "Cancel"}</button>
            {!readOnly && <button type="submit" disabled={mutation.isPending}
              className="text-white rounded-xl px-4 py-2 text-sm font-semibold transition-all hover:opacity-90 active:scale-95 disabled:opacity-60" style={{ background: ACCENT }}>
              {mutation.isPending ? "Saving…" : isEdit ? "Save Changes" : "Save Product"}
            </button>}
          </div>
        </form>
      )}

      {isEdit && product && <ProductSkus product={product} kind={kind} />}
    </ModalShell>
  );
}

/** The product's SKUs. Raw materials can add theirs (fabric by dia and
 *  colour, others by size or colour); a finished good's SKUs come from its Style. */
function ProductSkus({ product, kind }: { product: ProductDetail; kind: ProductKind }) {
  const qc = useQueryClient();
  const { can } = usePermissions();
  const createColour = useCreateMaster("colour");
  const [dia, setDia] = useState("");
  const [colourId, setColourId] = useState("");
  const [sizeId, setSizeId] = useState("");
  const [error, setError] = useState("");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const isFabric = kind === "fabric";
  const isFinished = kind === "finished_good";

  const colours = useQuery<MasterItem[]>({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data,
    enabled: !isFinished,
  });
  const sizes = useQuery<MasterItem[]>({
    queryKey: ["master-sizes"],
    queryFn: async () => (await api.get("/master/sizes")).data.data,
    enabled: !isFinished && !isFabric,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["product", product.id] });
    qc.invalidateQueries({ queryKey: ["products"] });
  };
  const add = useMutation({
    mutationFn: () => api.post(`/products/${product.id}/variants`, {
      dia: isFabric && dia ? Number(dia) : null, colour_id: colourId || null, size_id: !isFabric && sizeId ? sizeId : null,
    }),
    onSuccess: () => { setDia(""); setColourId(""); setSizeId(""); setError(""); refresh(); },
    onError: (e) => setError(parseApiError(e, "Could not add this SKU")),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/products/${product.id}/variants/${id}`),
    onSuccess: () => { setConfirmId(null); setError(""); refresh(); },
    onError: (e) => { setConfirmId(null); setError(parseApiError(e, "Could not delete this SKU")); },
  });

  const canAdd = isFabric ? !!dia || !!colourId : !!colourId || !!sizeId;
  const variants = product.variants;

  return (
    <div className="px-6 pb-6">
      <div className="rounded-xl border">
        <div className="px-4 py-3 border-b flex items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold">SKUs <span className="text-muted-foreground font-normal">({variants.length})</span></p>
            <p className="text-[11px] text-muted-foreground">
              {isFinished ? "Made from the Style's sizes and colours when the Style is saved."
                : isFabric ? "One SKU per dia and colour. Grey (undyed) fabric has no colour; dyeing moves it into colour SKUs."
                : "Add a SKU for each size or colour you keep apart."}
            </p>
          </div>
        </div>
        <div className="max-h-56 overflow-y-auto divide-y">
          {variants.length === 0 && <p className="px-4 py-3 text-sm text-muted-foreground">No SKUs yet — stock is kept under the product itself.</p>}
          {variants.map((v) => (
            <div key={v.id} className="px-4 py-2 flex items-center justify-between gap-3 text-sm">
              <span className="font-mono text-xs break-all">{v.sku}</span>
              <span className="flex items-center gap-2 text-xs text-muted-foreground shrink-0">
                {[v.dia && `${Number(v.dia)}" dia`, v.size_name, v.colour_name ?? (isFabric ? "grey" : null)].filter(Boolean).join(" · ")}
                {!isFinished && can("master_data.delete") && (confirmId === v.id ? (
                  <>
                    <button type="button" onClick={() => remove.mutate(v.id)} className="px-2 py-0.5 rounded bg-destructive text-destructive-foreground">Delete</button>
                    <button type="button" onClick={() => setConfirmId(null)} className="px-2 py-0.5 rounded border">Keep</button>
                  </>
                ) : (
                  <button type="button" onClick={() => setConfirmId(v.id)} title="Delete this SKU (only if never used)" className="p-1 rounded hover:bg-muted"><Trash2 className="h-3.5 w-3.5" /></button>
                ))}
              </span>
            </div>
          ))}
        </div>
        {!isFinished && can("master_data.create") && (
          <div className="px-4 py-3 border-t bg-muted/30 flex flex-wrap items-end gap-2">
            {isFabric ? (
              <label className="text-xs font-medium w-24">Dia (inches)
                <input type="number" min="0" step="0.5" value={dia} onChange={(e) => setDia(e.target.value)} placeholder="34" className={`${inputCls} mt-1`} />
              </label>
            ) : (
              <div className="text-xs font-medium w-32">Size
                <div className="mt-1"><SearchableSelect value={sizeId} onChange={setSizeId} placeholder="— none —" accent={ACCENT}
                  options={[{ value: "", label: "— none —" }, ...(sizes.data ?? []).map((s) => ({ value: s.id, label: s.name }))]} /></div>
              </div>
            )}
            <div className="text-xs font-medium flex-1 min-w-[10rem]">Colour {isFabric && <span className="font-normal text-muted-foreground">(blank = grey)</span>}
              <div className="mt-1"><SearchableSelect value={colourId} onChange={setColourId} placeholder="— none —" accent={ACCENT}
                onCreate={createColour} createNoun="colour"
                options={[{ value: "", label: "— none —" }, ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name }))]} /></div>
            </div>
            <button type="button" disabled={!canAdd || add.isPending} onClick={() => add.mutate()}
              className="flex items-center gap-1.5 rounded-xl px-3 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: ACCENT }}>
              <Plus className="h-4 w-4" /> Add SKU
            </button>
          </div>
        )}
        {error && <p className="px-4 pb-3 text-xs text-destructive">{error}</p>}
      </div>
    </div>
  );
}
