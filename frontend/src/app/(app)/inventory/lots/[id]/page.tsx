"use client";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can, usePermissions } from "@/lib/permissions";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { fmtDate } from "@/components/documents/pdf-document-page";
import { BatchHistory } from "@/components/inventory/batch-history";

// ── Palette ───────────────────────────────────────────────────────────────────
const BLUE     = "#0049A7";
const LAVENDER = "#0F78FF";

// ── Type badge (same labels as the lot list) ──────────────────────────────────
const TYPE_HEX: Record<string, string> = {
  yarn: "#A096F7", fabric: BLUE, trim: LAVENDER, packing: "#0E9F8E", finished_good: "#D97706",
};
const TYPE_LABEL: Record<string, string> = {
  yarn: "Yarn", fabric: "Fabric", trim: "Trim", packing: "Packing", finished_good: "Finished good",
};

function TypeDot({ type }: { type: string }) {
  const color = TYPE_HEX[type?.toLowerCase()] ?? "#94A3B8";
  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded text-xs font-bold whitespace-nowrap" style={{ background: `${color}18`, color }}>
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {TYPE_LABEL[type?.toLowerCase()] ?? (type ?? "").replace(/_/g, " ")}
    </span>
  );
}

// ── Types ─────────────────────────────────────────────────────────────────────
interface CompositionItem { id: string; fibre_name: string; percentage: number }
interface FabricVariant { id: string; colour: string | null; dia_inches: number | null; notes: string | null }
interface TrimVariant { id: string; colour: string | null; notes: string | null }

interface Lot {
  id: string;
  lot_number: string;
  material_type: string;
  product_id: string | null;
  product_name: string | null;
  sku: string | null;
  unit: string | null;
  stock_product_ids: string[];
  stock_qty: string | null;
  received_qty: string | null;
  received_date: string | null;
  warehouse_name: string | null;
  supplier_name: string | null;
  brand_name: string | null;
  yarn_count: string | null;
  ply: string | null;
  mill: string | null;
  spinning_type: string | null;
  treatment: string | null;
  fibre_type: string | null;
  blend_composition: string | null;
  construction: string | null;
  gsm: number | null;
  diameter_inches: number | null;
  colour: string | null;
  finish: string | null;
  trim_type: string | null;
  trim_unit: string | null;
  bags: number | null;
  kg_per_bag: number | null;
  unit_cost: string | null;
  split_by_colour: boolean;
  split_by_dia: boolean;
  invoice_number: string | null;
  invoice_date: string | null;
  notes: string | null;
  compositions: CompositionItem[];
  fabric_variants: FabricVariant[];
  trim_variants: TrimVariant[];
}

const num = (v: string | number | null | undefined) =>
  v == null || v === "" ? null : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const withUnit = (v: string | number | null | undefined, unit: string | null) => {
  const s = num(v);
  return s == null ? null : `${s}${unit ? " " + unit : ""}`;
};

function Field({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value == null || value === "") return null;
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium mt-0.5">{String(value)}</dd>
    </div>
  );
}

function SectionCard({ eyebrow, title, children }: { eyebrow: string; title: string; children: React.ReactNode }) {
  return (
    <div className="bg-card border border-border rounded-2xl overflow-hidden">
      <div className="px-6 py-4 border-b border-border">
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{eyebrow}</p>
        <p className="text-sm font-medium mt-0.5">{title}</p>
      </div>
      <div className="p-6">{children}</div>
    </div>
  );
}

function Compositions({ items }: { items: CompositionItem[] }) {
  if (!items.length) return null;
  return (
    <div>
      <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-2">Fibre Composition</p>
      <div className="flex gap-2 flex-wrap">
        {items.map((c) => <span key={c.id} className="bg-muted px-2.5 py-1 rounded text-xs">{c.fibre_name} {c.percentage}%</span>)}
      </div>
    </div>
  );
}

// ── Linked item (any lot type) ────────────────────────────────────────────────
function LinkedItemCard({ lot }: { lot: Lot }) {
  const qc = useQueryClient();
  const [saved, setSaved] = useState("");
  const typeLabel = (TYPE_LABEL[lot.material_type] ?? "item").toLowerCase();
  const products = useQuery({
    queryKey: ["products", lot.material_type, "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: lot.material_type, page_size: 500 } })).data.data as { id: string; name: string; code: string | null }[],
  });
  const link = useMutation({
    mutationFn: (productId: string) => api.patch(`/materials/lots/${lot.id}/product`, { product_id: productId || null }),
    onSuccess: (res) => {
      const name = res.data?.data?.product_name as string | null;
      setSaved(name ? `Linked to ${name}.` : "Unlinked.");
      qc.invalidateQueries({ queryKey: ["material-lot", lot.id] });
      qc.invalidateQueries({ queryKey: ["material-lots"] });
    },
    onMutate: () => setSaved(""),
  });
  // Stock records stay under their own item, so a lot that has any can only
  // link to that item; the server enforces the same rule.
  const hasStock = lot.stock_product_ids.length > 0;
  const options = hasStock
    ? (products.data ?? []).filter((f) => lot.stock_product_ids.includes(f.id))
    : (products.data ?? []);

  return (
    <SectionCard eyebrow="CATALOG LINK" title={`Linked ${typeLabel}`}>
      <div className="space-y-2">
        <SearchableSelect
          value={lot.product_id ?? ""}
          onChange={(v) => { if (v !== (lot.product_id ?? "")) link.mutate(v); }}
          placeholder={`Search by name or code`}
          clearable={!hasStock}
          disabled={link.isPending || options.length === 0}
          options={options.map((f) => ({ value: f.id, label: f.name, meta: f.code ?? undefined }))}
        />
        <p className="text-xs text-muted-foreground">
          {hasStock
            ? "This lot already has stock records, so it can only be linked to the item they are under."
            : `Link this lot to the ${typeLabel} it is, so its stock is offered and valued under that item.`}
        </p>
        {saved && <p className="text-xs text-emerald-700" role="status">{saved}</p>}
        {link.isError && <p className="text-xs text-destructive" role="alert">{parseApiError(link.error, "Could not save the link.")}</p>}
      </div>
    </SectionCard>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function LotDetailPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { can } = usePermissions();
  const showValue = can("inventory.value");

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["material-lot", id],
    queryFn: async () => (await api.get(`/materials/lots/${id}`)).data.data as Lot,
    retry: (n, e) => ![403, 404, 422].includes((e as { response?: { status?: number } })?.response?.status ?? 0) && n < 2,
  });

  const back = (
    <Link href="/inventory/lots" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
      <ArrowLeft className="h-4 w-4" /> Back to lots
    </Link>
  );

  if (isLoading) {
    return <div className="p-8 flex items-center justify-center min-h-[200px] text-muted-foreground text-sm">Loading lot…</div>;
  }

  if (error || !data) {
    const status = (error as { response?: { status?: number } } | null)?.response?.status;
    return (
      <div className="p-8 space-y-4">
        {back}
        {status === 404 || status === 422 ? (
          <p className="text-sm text-destructive">Lot not found.</p>
        ) : status === 403 ? (
          <p className="text-sm text-destructive">You don&apos;t have access to material lots.</p>
        ) : (
          <div className="rounded-2xl border border-destructive/30 bg-destructive/5 p-4 text-sm" role="alert">
            <p className="text-destructive">{parseApiError(error, "Couldn't load this lot.")}</p>
            <button onClick={() => refetch()} className="mt-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold hover:bg-muted">Try again</button>
          </div>
        )}
      </div>
    );
  }

  const lot = data;
  const unit = lot.unit ?? (lot.material_type === "yarn" || lot.material_type === "fabric" ? "kg" : null);
  const totalKg = lot.bags && lot.kg_per_bag ? Number(lot.bags) * Number(lot.kg_per_bag) : null;
  const rate = lot.unit_cost != null && Number(lot.unit_cost) > 0 ? `₹${Number(lot.unit_cost).toFixed(2)}` : null;
  const left = lot.stock_qty == null ? null : Number(lot.stock_qty) <= 0 ? "Used up" : withUnit(lot.stock_qty, unit);

  return (
    <div className="p-8 space-y-8 max-w-4xl">
      {back}

      <div className="flex items-start gap-4 flex-wrap">
        <div className="flex-1 min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">INVENTORY / MATERIALS</p>
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl font-bold tracking-tight font-mono">{lot.lot_number}</h1>
            <TypeDot type={lot.material_type} />
            {lot.product_name ? (
              <span className="text-xs font-medium px-2 py-0.5 rounded bg-muted text-foreground">
                {lot.product_name}{lot.sku ? <span className="font-mono text-muted-foreground"> · {lot.sku}</span> : null}
              </span>
            ) : (
              <span className="text-xs text-muted-foreground italic">Not linked to a catalog item</span>
            )}
          </div>
          {lot.blend_composition && <p className="text-sm text-muted-foreground mt-1">{lot.blend_composition}</p>}
        </div>
      </div>

      {/* Stock and where it is */}
      <SectionCard eyebrow="STOCK" title="This lot">
        <dl className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <Field label="Received" value={withUnit(lot.received_qty, unit) ?? "—"} />
          <Field label="In stock" value={left ?? "—"} />
          <Field label="Warehouse" value={lot.warehouse_name ?? "—"} />
          <Field label="Received on" value={lot.received_date ? fmtDate(lot.received_date) : "—"} />
          <Field label="Supplier" value={lot.supplier_name} />
          <Field label="Brand" value={lot.brand_name} />
          <Field label="Invoice No." value={lot.invoice_number} />
          <Field label="Invoice date" value={lot.invoice_date ? fmtDate(lot.invoice_date) : null} />
          {showValue && <Field label={`Rate / ${unit ?? "unit"}`} value={rate ?? "—"} />}
        </dl>
      </SectionCard>

      <Can perm="materials.update"><LinkedItemCard lot={lot} /></Can>

      {lot.material_type === "yarn" && (
        <SectionCard eyebrow="SPECIFICATION" title="Yarn Specification">
          <div className="space-y-4">
            <dl className="grid grid-cols-2 sm:grid-cols-3 gap-4">
              <Field label="Yarn Count" value={lot.yarn_count} />
              <Field label="Ply" value={lot.ply} />
              <Field label="Mill" value={lot.mill} />
              <Field label="Spinning" value={lot.spinning_type} />
              <Field label="Treatment" value={lot.treatment} />
              <Field label="Colour / State" value={lot.colour} />
            </dl>
            <Compositions items={lot.compositions} />
            <dl className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-4 border-t border-border">
              <Field label="Bags" value={num(lot.bags)} />
              <Field label="Kg / Bag" value={num(lot.kg_per_bag)} />
              <Field label="Total kg (bags)" value={num(totalKg)} />
              {showValue && totalKg && rate ? <Field label="Value of bags" value={`₹${(totalKg * Number(lot.unit_cost)).toFixed(2)}`} /> : null}
            </dl>
          </div>
        </SectionCard>
      )}

      {lot.material_type === "fabric" && (
        <SectionCard eyebrow="SPECIFICATION" title="Fabric Specification">
          <div className="space-y-4">
            <dl className="grid grid-cols-2 sm:grid-cols-3 gap-4">
              <Field label="Construction" value={lot.construction} />
              <Field label="GSM" value={num(lot.gsm)} />
              <Field label="Dia (inches)" value={num(lot.diameter_inches)} />
              <Field label="Colour" value={lot.colour} />
              <Field label="Finish" value={lot.finish} />
            </dl>
            <Compositions items={lot.compositions} />
            {(lot.split_by_colour || lot.split_by_dia) && (
              <div className="flex gap-2">
                {lot.split_by_colour && <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: `${BLUE}18`, color: BLUE }}>Split by Colour</span>}
                {lot.split_by_dia && <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: `${BLUE}18`, color: BLUE }}>Split by Dia</span>}
              </div>
            )}
            {lot.fabric_variants.length > 0 && (
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-3">Fabric Variants</p>
                <div className="rounded-xl border border-border overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/50"><tr>
                      <th className="px-4 py-2.5 text-left font-semibold text-muted-foreground">Colour</th>
                      <th className="px-4 py-2.5 text-left font-semibold text-muted-foreground">Dia (in)</th>
                      <th className="px-4 py-2.5 text-left font-semibold text-muted-foreground">Notes</th>
                    </tr></thead>
                    <tbody>
                      {lot.fabric_variants.map((fv) => (
                        <tr key={fv.id} className="border-t border-border">
                          <td className="px-4 py-2.5">{fv.colour || "—"}</td>
                          <td className="px-4 py-2.5">{fv.dia_inches ?? "—"}</td>
                          <td className="px-4 py-2.5 text-muted-foreground">{fv.notes || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </SectionCard>
      )}

      {lot.material_type === "trim" && (lot.trim_type || lot.colour || lot.trim_variants.length > 0 || lot.split_by_colour) && (
        <SectionCard eyebrow="SPECIFICATION" title="Trim Specification">
          <div className="space-y-4">
            <dl className="grid grid-cols-2 sm:grid-cols-3 gap-4">
              <Field label="Trim Type" value={lot.trim_type} />
              <Field label="Unit" value={lot.trim_unit} />
              <Field label="Colour" value={lot.colour} />
            </dl>
            {lot.split_by_colour && <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: `${LAVENDER}18`, color: LAVENDER }}>Split by Colour</span>}
            {lot.trim_variants.length > 0 && (
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-3">Trim Variants</p>
                <div className="rounded-xl border border-border overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/50"><tr>
                      <th className="px-4 py-2.5 text-left font-semibold text-muted-foreground">Colour</th>
                      <th className="px-4 py-2.5 text-left font-semibold text-muted-foreground">Notes</th>
                    </tr></thead>
                    <tbody>
                      {lot.trim_variants.map((tv) => (
                        <tr key={tv.id} className="border-t border-border">
                          <td className="px-4 py-2.5">{tv.colour || "—"}</td>
                          <td className="px-4 py-2.5 text-muted-foreground">{tv.notes || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </SectionCard>
      )}

      {/* Where it came from, where it went, every movement */}
      <Can perm="inventory.view">
        <SectionCard eyebrow="HISTORY" title="Source and movements">
          <BatchHistory id={lot.id} showValue={showValue} showSummary={false} />
        </SectionCard>
      </Can>

      {lot.notes && (
        <SectionCard eyebrow="NOTES" title="Additional Notes">
          <p className="text-sm text-muted-foreground whitespace-pre-line">{lot.notes}</p>
        </SectionCard>
      )}
    </div>
  );
}
