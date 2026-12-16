"use client";
/**
 * Staged fabric production: style code → fabrics → yarn (warehouse or straight from a PO)
 * → knitting (part by part) → dyeing per colour × dia (with extra rolls on demand)
 * → compacting → GRN into our warehouse, colour by colour. QC only happens at the GRN.
 */
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import api from "@/lib/api";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { useCreateMaster } from "@/lib/use-create-master";
import {
  FP_ACCENT, FabricProduction, StagedDyeingLine, StatusPill, fpInr, fpQty, vendorAddressQuery, vendorLine,
} from "@/components/production/fabric-production";
import { Attachments, Card, Confirm, Done, Fail, Notice, RemoveButton, YarnSection, inputCls, num, s } from "./_parts";

const today = () => new Date().toLocaleDateString("en-CA");
const dia = (v: string | null) => (v == null ? "" : `${Number(v)}" dia`);
const LINE_STATUS: Record<StagedDyeingLine["status"], [string, string]> = {
  at_dyeing: ["At dyeing", "#8174F5"], at_compacting: ["At compacting", "#D97706"], ready: ["Ready for GRN", "#0F78FF"], received: ["Received", "#059669"],
};

function useVendorPicker(current: string) {
  const q = useQuery(vendorAddressQuery);
  const rows = q.data ?? [];
  return {
    // Inactive vendors aren't offered for new entries (the one already chosen stays).
    options: rows.filter((v) => v.is_active !== false || v.id === current).map((v) => ({ value: v.id, label: v.name, meta: vendorLine(v) || undefined })),
    address: (id: string) => { const v = rows.find((x) => x.id === id); return v ? vendorLine(v) : ""; },
  };
}

/** Vendor picker that shows the chosen vendor's address underneath. */
function VendorField({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const v = useVendorPicker(value);
  return (
    <div className="text-xs font-medium">{label}
      <div className="mt-1"><SearchableSelect value={value} onChange={onChange} accent={FP_ACCENT} placeholder="Vendor" clearable options={v.options} /></div>
      {value && v.address(value) && <p className="mt-1 text-[11px] font-normal text-muted-foreground">{v.address(value)}</p>}
    </div>
  );
}

function Who({ name, address }: { name: string | null; address: string | null }) {
  if (!name) return <span className="text-muted-foreground">—</span>;
  return <span>{name}{address && <span className="block text-[11px] text-muted-foreground">{address}</span>}</span>;
}

function Field({ label, value, onChange, placeholder, step = "0.001" }: { label: string; value: string; onChange: (v: string) => void; placeholder?: string; step?: string }) {
  return <label className="text-xs font-medium">{label}<input type="number" min="0" step={step} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={`${inputCls} mt-1`} /></label>;
}

function Del({ url, onDone, onFail, title }: { url: string; onDone: Done; onFail: Fail; title: string }) {
  const del = useMutation({ mutationFn: () => api.delete(url), onSuccess: onDone, onError: onFail });
  return <RemoveButton label={title} busy={del.isPending} onYes={() => del.mutate()} />;
}

export function StagedProduction({ p, editable, msg, error, onClear, onDone, onFail }: {
  p: FabricProduction; editable: boolean; msg: string; error: string; onClear: () => void; onDone: Done; onFail: Fail;
}) {
  const router = useRouter();
  const open = editable && p.status !== "completed" && p.status !== "cancelled";
  const cancel = useMutation({ mutationFn: () => api.post(`/production/fabric-productions/${p.id}/cancel`), onSuccess: onDone, onError: onFail });
  const close = useMutation({ mutationFn: () => api.post(`/production/fabric-productions/${p.id}/close`), onSuccess: onDone, onError: onFail });
  const lines = p.dyeing_lines ?? [];
  const pending = lines.filter((l) => l.status !== "received").length;
  const anyReceived = (p.receipts ?? []).length > 0;

  return (
    <div className="p-8 space-y-6 max-w-6xl">
      <div className="flex items-start gap-4">
        <button onClick={() => router.push("/production/fabric-production")} aria-label="Back to fabric productions" title="Back to fabric productions" className="mt-1 p-2 rounded-lg hover:bg-muted text-muted-foreground"><ArrowLeft className="h-4 w-4" /></button>
        <div className="flex-1 flex items-start justify-between gap-4 flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / YARN TO FABRIC</p>
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="text-2xl font-bold tracking-tight">{p.production_number}</h1>
              <StatusPill status={p.status} />
            </div>
            {(p.style_code || p.style_name) && <p className="text-sm mt-1">Style {p.style_code ? <><span className="font-mono font-medium">{p.style_code}</span>{p.style_name && <span className="text-muted-foreground"> · {p.style_name}</span>}</> : <span className="font-medium">{p.style_name}</span>}</p>}
            <p className="text-xs text-muted-foreground mt-1">Yarn → Knitting → Dyeing (per colour &amp; dia) → Compacting → Fabric GRN. Quality is checked only when fabric reaches our store.</p>
            {p.production_lot_id && (
              <p className="text-xs mt-1">For garment lot <Link href={`/production/lots/${p.production_lot_id}`} className="underline font-medium">{p.production_lot_number}</Link></p>
            )}
          </div>
          {open && (
            <div className="flex flex-wrap items-center gap-2">
              {lines.length > 0 && (
                <Confirm label="Close production" busy={close.isPending} disabled={pending > 0}
                  question="Close it? Nothing more can be recorded against it." onYes={() => close.mutate()} />
              )}
              {!anyReceived && (
                <Confirm label="Cancel production" tone="danger" busy={cancel.isPending} onYes={() => cancel.mutate()}
                  question="Cancel it? Yarn and extra rolls still issued go back to the batches they came from, at their original cost." />
              )}
            </div>
          )}
        </div>
      </div>
      {open && lines.length > 0 && pending > 0 && <p className="text-xs text-muted-foreground">{pending} colour line{pending > 1 ? "s" : ""} still to be received before it can be closed.</p>}
      <Notice msg={msg} error={error} onClose={onClear} />

      <FabricsSection p={p} open={open} onDone={onDone} onFail={onFail} />
      <YarnSection p={p} open={open} onDone={onDone} onFail={onFail} n={2} title="Yarn from our warehouse" />
      <PoYarnSection p={p} open={open} onDone={onDone} onFail={onFail} />
      <KnittingSection p={p} open={open} onDone={onDone} onFail={onFail} />
      <DyeingSection p={p} open={open} onDone={onDone} onFail={onFail} />
      <GrnSection p={p} open={open} onDone={onDone} onFail={onFail} />
      <CostSection p={p} />
      <Attachments productionId={p.id} editable={editable} />
    </div>
  );
}

type SectionProps = { p: FabricProduction; open: boolean; onDone: Done; onFail: Fail };

// ── 1. Fabrics from the style ───────────────────────────────────────────────

function FabricsSection({ p, open, onDone, onFail }: SectionProps) {
  const fabrics = p.fabrics ?? [];
  const [productId, setProductId] = useState("");
  const [qty, setQty] = useState("");
  const [editing, setEditing] = useState<{ id: string; qty: string } | null>(null);
  const products = useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 200 } })).data.data as { id: string; name: string; code: string }[],
  });
  const add = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/fabrics`, { product_id: productId, planned_qty: num(qty) }),
    onSuccess: (r) => { setProductId(""); setQty(""); onDone(r); }, onError: onFail,
  });
  const save = useMutation({
    mutationFn: (e: { id: string; qty: string }) => api.patch(`/production/fabric-productions/fabrics/${e.id}`, { planned_qty: num(e.qty) }),
    onSuccess: (r) => { setEditing(null); onDone(r); }, onError: onFail,
  });
  return (
    <Card n={1} title="Fabrics" subtitle="The fabrics this production makes, from the style. Greige balance = knitted − sent to dyeing.">
      <div className="border border-border rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
            <th className="px-3 py-2">Fabric</th><th className="px-3 py-2">GSM / dia</th><th className="px-3 py-2 text-right">Planned</th>
            <th className="px-3 py-2 text-right">Knitted (greige)</th><th className="px-3 py-2 text-right">Sent to dyeing</th><th className="px-3 py-2 text-right">Greige balance</th><th />
          </tr></thead>
          <tbody className="divide-y divide-border">
            {fabrics.map((f) => (
              <tr key={f.id}>
                <td className="px-3 py-2"><span className="font-mono text-xs">{f.product_code}</span> {f.product_name}</td>
                <td className="px-3 py-2 text-xs text-muted-foreground">{[f.gsm && `${Number(f.gsm)} GSM`, f.knit_dia && `knit ${dia(f.knit_dia)}`, f.finish_dia && `finish ${dia(f.finish_dia)}`].filter(Boolean).join(" · ") || "—"}</td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {editing?.id === f.id ? (
                    <span className="inline-flex items-center gap-1">
                      <input type="number" min="0" step="0.001" value={editing.qty} onChange={(e) => setEditing({ id: f.id, qty: e.target.value })} className="w-24 border rounded px-1.5 py-1 text-xs" />
                      <button onClick={() => save.mutate(editing)} className="text-xs font-semibold px-2 py-1 rounded text-white" style={{ background: FP_ACCENT }}>Save</button>
                      <button onClick={() => setEditing(null)} className="text-xs px-2 py-1 rounded border">×</button>
                    </span>
                  ) : (
                    <button disabled={!open} onClick={() => setEditing({ id: f.id, qty: s(f.planned_qty) })} className={open ? "underline decoration-dotted" : ""}>{fpQty(f.planned_qty)}</button>
                  )}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{fpQty(f.greige_kg)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{fpQty(f.sent_to_dyeing_kg)}</td>
                <td className={`px-3 py-2 text-right tabular-nums ${Number(f.greige_balance_kg) < 0 ? "text-destructive" : ""}`}>{fpQty(f.greige_balance_kg)}</td>
                <td className="px-3 py-2 text-right">{open && <Del url={`/production/fabric-productions/fabrics/${f.id}`} title={`Remove ${f.product_name ?? "this fabric"}`} onDone={onDone} onFail={onFail} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && (
        <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_10rem_auto] items-end">
          <div className="text-xs font-medium">Add a fabric<div className="mt-1"><SearchableSelect value={productId} onChange={setProductId} accent={FP_ACCENT} placeholder="Fabric SKU or name"
            options={(products.data ?? []).map((x) => ({ value: x.id, label: `${x.code} — ${x.name}` }))} /></div></div>
          <Field label="Planned kg" value={qty} onChange={setQty} placeholder="Optional" />
          <button disabled={!productId || add.isPending} onClick={() => add.mutate()} className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Add</button>
        </div>
      )}
    </Card>
  );
}

// ── 3. Yarn bought on a PO and sent straight to the knitter ────────────────

function PoYarnSection({ p, open, onDone, onFail }: SectionProps) {
  const rows = p.po_yarns ?? [];
  const [itemId, setItemId] = useState("");
  const [qty, setQty] = useState("");
  const [vendorId, setVendorId] = useState("");
  const [date, setDate] = useState(today());
  const items = useQuery({
    queryKey: ["fabric-stages", "yarn-po-items"],
    queryFn: async () => (await api.get("/production/fabric-stages/yarn-po-items")).data.data as {
      po_item_id: string; purchase_order_id: string; po_number: string; vendor_name: string | null; product_name: string; product_code: string | null;
      ordered_qty: string; received_qty: string | null; unit_price: string; used_in_fabric_qty: string; left_qty: string;
    }[],
    enabled: open,
  });
  const picked = (items.data ?? []).find((x) => x.po_item_id === itemId);
  const add = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/po-yarns`, {
      purchase_order_id: picked!.purchase_order_id, po_item_id: itemId, quantity: Number(qty), delivered_to_vendor_id: vendorId || null, delivery_date: date || null,
    }),
    onSuccess: (r) => { setItemId(""); setQty(""); onDone(r); }, onError: onFail,
  });
  return (
    <Card n={3} title="Yarn sent straight from the supplier" subtitle="Yarn bought on a PO that goes directly to the knitter, never into our warehouse. Costed at the PO rate; no yarn GRN — the GRN is for the finished fabric."
      right={<span className="text-sm font-semibold tabular-nums">{fpQty(p.totals?.po_yarn_kg)} · {fpInr(p.totals?.po_yarn_cost)}</span>}>
      {rows.length > 0 && (
        <div className="border border-border rounded-xl overflow-x-auto mb-4">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-3 py-2">PO</th><th className="px-3 py-2">Yarn</th><th className="px-3 py-2">Delivered to</th><th className="px-3 py-2">Date</th>
              <th className="px-3 py-2 text-right">Kg</th><th className="px-3 py-2 text-right">Rate</th><th className="px-3 py-2 text-right">Value</th><th />
            </tr></thead>
            <tbody className="divide-y divide-border">
              {rows.map((y) => (
                <tr key={y.id}>
                  <td className="px-3 py-2 font-mono text-xs">{y.po_number}</td>
                  <td className="px-3 py-2">{y.product_name}</td>
                  <td className="px-3 py-2 text-xs"><Who name={y.delivered_to_name} address={y.delivered_to_address} /></td>
                  <td className="px-3 py-2 text-xs">{y.delivery_date ? new Date(y.delivery_date).toLocaleDateString("en-IN") : "—"}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpQty(y.quantity)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpInr(y.unit_cost)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpInr(y.total_cost)}</td>
                  <td className="px-3 py-2 text-right">{open && <Del url={`/production/fabric-productions/po-yarns/${y.id}`} title={`Remove ${y.po_number} yarn`} onDone={onDone} onFail={onFail} />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && (
        <div className="rounded-xl border border-dashed border-border p-4 grid gap-3 md:grid-cols-[2fr_8rem_2fr_10rem_auto] items-start">
          <div className="text-xs font-medium">PO yarn line<div className="mt-1"><SearchableSelect value={itemId} onChange={setItemId} accent={FP_ACCENT} placeholder="Choose PO and yarn"
            options={(items.data ?? []).map((x) => ({
              value: x.po_item_id, label: `${x.po_number} · ${x.product_name}`,
              meta: `${x.product_code ? `SKU ${x.product_code} · ` : ""}${x.vendor_name ?? ""} · ordered ${fpQty(x.ordered_qty)} · left ${fpQty(x.left_qty)} · ${fpInr(x.unit_price)}/kg`,
            }))} /></div></div>
          <div><Field label="Kg" value={qty} onChange={setQty} />
            {picked && Number(qty) > Number(picked.left_qty) && <p className="mt-1 text-[11px] text-destructive">Only {fpQty(picked.left_qty)} left on this PO line</p>}</div>
          <VendorField label="Delivered to (knitter)" value={vendorId} onChange={setVendorId} />
          <div className="text-xs font-medium">Date<div className="mt-1"><DatePicker value={date} onChange={setDate} /></div></div>
          <button disabled={!picked || !(Number(qty) > 0) || Number(qty) > Number(picked.left_qty) || add.isPending} onClick={() => add.mutate()} className="mt-5 rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Add</button>
        </div>
      )}
    </Card>
  );
}

// ── 4. Knitting, part by part ───────────────────────────────────────────────

function KnittingSection({ p, open, onDone, onFail }: SectionProps) {
  const rows = p.knitting ?? [];
  const fabrics = p.fabrics ?? [];
  const blank = () => ({ fabric: fabrics.length === 1 ? fabrics[0].id : "", vendor: "", date: today(), texture: "", loop: "", gsm: "", dia: "", yarn: "", greige: "", rate: "", cost: "" });
  const [f, setF] = useState(blank);
  const set = (k: keyof ReturnType<typeof blank>) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const add = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/knitting`, {
      production_fabric_id: f.fabric, vendor_id: f.vendor || null, entry_date: f.date || null, texture: f.texture || null, loop_length: f.loop || null,
      gsm: num(f.gsm), dia: num(f.dia), yarn_kg: num(f.yarn), greige_kg: Number(f.greige), rate: num(f.rate), cost: num(f.cost),
    }),
    onSuccess: (r) => { setF(blank()); onDone(r); }, onError: onFail,
  });
  return (
    <Card n={4} title="Knitting" subtitle="Record each lot as the knitter delivers it — part today, the rest another day. Charge = rate × greige kg unless you type the charge."
      right={<span className="text-sm font-semibold tabular-nums">{fpQty(p.totals?.greige_kg)} greige · {fpInr(p.totals?.knitting_cost)}</span>}>
      {rows.length > 0 && (
        <div className="border border-border rounded-xl overflow-x-auto mb-4">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-3 py-2">Date</th><th className="px-3 py-2">Fabric</th><th className="px-3 py-2">Knitter</th><th className="px-3 py-2">Texture / loop</th><th className="px-3 py-2">GSM / dia</th>
              <th className="px-3 py-2 text-right">Yarn</th><th className="px-3 py-2 text-right">Greige</th><th className="px-3 py-2 text-right">Loss</th><th className="px-3 py-2 text-right">Charge</th><th />
            </tr></thead>
            <tbody className="divide-y divide-border">
              {rows.map((k) => (
                <tr key={k.id}>
                  <td className="px-3 py-2 text-xs">{k.entry_date ? new Date(k.entry_date).toLocaleDateString("en-IN") : "—"}</td>
                  <td className="px-3 py-2">{k.fabric_name}</td>
                  <td className="px-3 py-2 text-xs"><Who name={k.vendor_name} address={k.vendor_address} /></td>
                  <td className="px-3 py-2 text-xs">{[k.texture, k.loop_length && `loop ${k.loop_length}`].filter(Boolean).join(" · ") || "—"}</td>
                  <td className="px-3 py-2 text-xs">{[k.gsm && `${Number(k.gsm)} GSM`, dia(k.dia)].filter(Boolean).join(" · ") || "—"}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpQty(k.yarn_kg)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpQty(k.greige_kg)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpQty(k.knitting_loss_kg)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fpInr(k.cost)}</td>
                  <td className="px-3 py-2 text-right">{open && <Del url={`/production/fabric-productions/knitting/${k.id}`} title="Remove this knitting entry" onDone={onDone} onFail={onFail} />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length === 0 && <p className="text-sm text-muted-foreground mb-4">Nothing knitted yet.</p>}
      {open && (
        <div className="rounded-xl border border-dashed border-border p-4 space-y-3">
          <div className="grid gap-3 md:grid-cols-3">
            <div className="text-xs font-medium">Fabric *<div className="mt-1"><SearchableSelect value={f.fabric} onChange={set("fabric")} accent={FP_ACCENT} placeholder="Fabric"
              options={fabrics.map((x) => ({ value: x.id, label: `${x.product_code ?? ""} — ${x.product_name ?? ""}` }))} /></div></div>
            <VendorField label="Knitter" value={f.vendor} onChange={set("vendor")} />
            <div className="text-xs font-medium">Date<div className="mt-1"><DatePicker value={f.date} onChange={set("date")} /></div></div>
          </div>
          <div className="grid gap-3 grid-cols-2 md:grid-cols-8">
            <label className="text-xs font-medium">Texture<input value={f.texture} onChange={(e) => set("texture")(e.target.value)} placeholder="S/J" className={`${inputCls} mt-1`} /></label>
            <label className="text-xs font-medium">Loop length<input value={f.loop} onChange={(e) => set("loop")(e.target.value)} placeholder="2.85 mm" className={`${inputCls} mt-1`} /></label>
            <Field label="GSM" value={f.gsm} onChange={set("gsm")} step="1" />
            <Field label="Dia" value={f.dia} onChange={set("dia")} step="0.5" />
            <Field label="Yarn used (kg)" value={f.yarn} onChange={set("yarn")} />
            <Field label="Greige (kg) *" value={f.greige} onChange={set("greige")} />
            <Field label="Rate / kg" value={f.rate} onChange={set("rate")} step="0.01" placeholder="Process master" />
            <Field label="Charge (₹)" value={f.cost} onChange={set("cost")} step="0.01" placeholder="rate × kg" />
          </div>
          <button disabled={!f.fabric || !(Number(f.greige) > 0) || add.isPending} onClick={() => add.mutate()} className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Add knitting entry</button>
        </div>
      )}
    </Card>
  );
}

// ── 5. Dyeing per colour × dia, with extra rolls and compacting ────────────

function DyeingSection({ p, open, onDone, onFail }: SectionProps) {
  const fabrics = p.fabrics ?? [];
  const lines = p.dyeing_lines ?? [];
  const createColour = useCreateMaster("colour");
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
  });
  const blank = () => ({ fabric: fabrics.length === 1 ? fabrics[0].id : "", colour: "", dia: "", vendor: "", date: today(), kg: "", rate: "" });
  const [f, setF] = useState(blank);
  const set = (k: keyof ReturnType<typeof blank>) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const add = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/dyeing`, {
      production_fabric_id: f.fabric, colour_id: f.colour, dia: num(f.dia), vendor_id: f.vendor || null, sent_date: f.date || null,
      input_kg: Number(f.kg), rate: num(f.rate),
    }),
    onSuccess: (r) => { setF(blank()); onDone(r); }, onError: onFail,
  });
  const fab = fabrics.find((x) => x.id === f.fabric);
  return (
    <Card n={5} title="Dyeing & compacting" subtitle="One line per colour and dia sent to the dyer. Each colour carries its own dyeing charge; yarn and knitting are shared by the kg sent for each colour."
      right={<span className="text-sm font-semibold tabular-nums">{fpQty(p.totals?.sent_to_dyeing_kg)} sent · {fpInr(p.totals?.dyeing_cost)}</span>}>
      <div className="space-y-3">
        {lines.map((l) => <DyeingLine key={l.id} p={p} line={l} open={open} onDone={onDone} onFail={onFail} />)}
        {lines.length === 0 && <p className="text-sm text-muted-foreground">Nothing sent to dyeing yet.</p>}
      </div>
      {open && fabrics.length > 0 && (
        <div className="mt-4 rounded-xl border border-dashed border-border p-4 space-y-3">
          <p className="text-xs font-semibold">Send greige to dyeing</p>
          <div className="grid gap-3 md:grid-cols-4">
            <div className="text-xs font-medium">Fabric *<div className="mt-1"><SearchableSelect value={f.fabric} onChange={set("fabric")} accent={FP_ACCENT} placeholder="Fabric"
              options={fabrics.map((x) => ({ value: x.id, label: `${x.product_code ?? ""} — ${x.product_name ?? ""}`, meta: `greige balance ${fpQty(x.greige_balance_kg)}` }))} /></div>
              {fab && <p className="mt-1 text-[11px] text-muted-foreground">Greige balance {fpQty(fab.greige_balance_kg)}</p>}</div>
            <div className="text-xs font-medium">Colour *<div className="mt-1"><SearchableSelect value={f.colour} onChange={set("colour")} accent={FP_ACCENT} placeholder="Colour"
              onCreate={createColour} createNoun="colour" options={(colours.data ?? []).map((c) => ({ value: c.id, label: c.name }))} /></div></div>
            <Field label="Dia" value={f.dia} onChange={set("dia")} step="0.5" placeholder={fab?.finish_dia ? s(fab.finish_dia) : fab?.knit_dia ? s(fab.knit_dia) : ""} />
            <Field label="Greige sent (kg) *" value={f.kg} onChange={set("kg")} />
          </div>
          <div className="grid gap-3 md:grid-cols-4">
            <div className="md:col-span-2"><VendorField label="Dyer" value={f.vendor} onChange={set("vendor")} /></div>
            <div className="text-xs font-medium">Sent on<div className="mt-1"><DatePicker value={f.date} onChange={set("date")} /></div></div>
            <Field label="Dyeing rate / kg" value={f.rate} onChange={set("rate")} step="0.01" placeholder="Process master" />
          </div>
          {fab && Number(f.kg) > Number(fab.greige_balance_kg) && <p className="text-xs text-destructive">More than the greige balance of this fabric ({fpQty(fab.greige_balance_kg)}).</p>}
          <button disabled={!f.fabric || !f.colour || !(Number(f.kg) > 0) || add.isPending} onClick={() => add.mutate()} className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Add colour line</button>
        </div>
      )}
    </Card>
  );
}

function DyeingLine({ p, line, open, onDone, onFail }: { p: FabricProduction; line: StagedDyeingLine; open: boolean; onDone: Done; onFail: Fail }) {
  const [panel, setPanel] = useState<"" | "return" | "roll" | "compact">("");
  const editable = open && line.status !== "received";
  const [label, colour] = LINE_STATUS[line.status];
  return (
    <div className="rounded-xl border border-border">
      <div className="flex flex-wrap items-center gap-3 px-4 py-2.5 bg-muted/30 border-b border-border">
        <span className="font-semibold text-sm">{line.colour}{line.dia && <span className="font-normal text-muted-foreground"> · {dia(line.dia)}</span>}</span>
        <span className="text-xs text-muted-foreground flex-1">{line.fabric_name}</span>
        <span className="text-[11px] font-semibold px-2 py-0.5 rounded" style={{ background: `${colour}18`, color: colour }}>{label}{line.grn_number ? ` · ${line.grn_number}` : ""}</span>
        {editable && <Del url={`/production/fabric-productions/dyeing/${line.id}`} title={`Remove the ${line.colour} line`} onDone={onDone} onFail={onFail} />}
      </div>
      <div className="p-4 grid gap-3 grid-cols-2 md:grid-cols-6 text-xs">
        <div className="col-span-2"><p className="text-muted-foreground">Dyer</p><Who name={line.vendor_name} address={line.vendor_address} /></div>
        <div><p className="text-muted-foreground">Sent</p><p className="font-medium">{fpQty(line.input_kg)}</p><p className="text-muted-foreground">{line.sent_date ? new Date(line.sent_date).toLocaleDateString("en-IN") : ""}</p></div>
        <div><p className="text-muted-foreground">Came back</p><p className="font-medium">{fpQty(line.output_kg)}</p><p className="text-muted-foreground">{line.received_date ? new Date(line.received_date).toLocaleDateString("en-IN") : ""}</p></div>
        <div><p className="text-muted-foreground">Dyeing loss</p><p className="font-medium">{fpQty(line.dyeing_loss_kg)}</p></div>
        <div><p className="text-muted-foreground">Dyeing charge</p><p className="font-medium">{fpInr(line.cost)}{line.rate && <span className="text-muted-foreground"> @ {fpInr(line.rate)}</span>}</p></div>
      </div>
      {line.extra_rolls.length > 0 && (
        <div className="px-4 pb-3 text-xs">
          <p className="font-semibold mb-1">Extra rolls given to the dyer</p>
          {line.extra_rolls.map((x) => (
            <p key={x.id}>{x.product_name} · batch <span className="font-mono">{x.lot_number ?? "—"}</span> · {fpQty(x.quantity)} @ {fpInr(x.unit_cost)} = {fpInr(x.total_cost)} <span className="text-muted-foreground">({x.warehouse_name})</span></p>
          ))}
        </div>
      )}
      {line.compacting.length > 0 && (
        <div className="px-4 pb-3 text-xs space-y-1">
          <p className="font-semibold">Compacting</p>
          {line.compacting.map((c) => <CompactRow key={c.id} c={c} open={editable} onDone={onDone} onFail={onFail} />)}
        </div>
      )}
      {editable && (
        <div className="px-4 pb-3 flex flex-wrap gap-3 text-xs font-semibold" style={{ color: FP_ACCENT }}>
          <button onClick={() => setPanel(panel === "return" ? "" : "return")}>{line.output_kg ? "Edit dyed return" : "Record dyed fabric back"}</button>
          <button onClick={() => setPanel(panel === "roll" ? "" : "roll")}>Give extra rolls</button>
          {line.output_kg != null && Number(line.cost_breakup.compacting_sent_kg ?? 0) < Number(line.output_kg) && (
            <button onClick={() => setPanel(panel === "compact" ? "" : "compact")}>Send to compacting</button>
          )}
        </div>
      )}
      {editable && panel === "return" && <DyeReturn line={line} onDone={(r) => { setPanel(""); onDone(r); }} onFail={onFail} />}
      {editable && panel === "roll" && <ExtraRoll line={line} onDone={(r) => { setPanel(""); onDone(r); }} onFail={onFail} />}
      {editable && panel === "compact" && <CompactAdd p={p} line={line} onDone={(r) => { setPanel(""); onDone(r); }} onFail={onFail} />}
    </div>
  );
}

function DyeReturn({ line, onDone, onFail }: { line: StagedDyeingLine; onDone: Done; onFail: Fail }) {
  const [out, setOut] = useState(s(line.output_kg));
  const [date, setDate] = useState(line.received_date ?? today());
  const [rate, setRate] = useState(s(line.rate));
  const [cost, setCost] = useState("");
  const sentWithRolls = Number(line.input_kg) + line.extra_rolls.reduce((t, x) => t + Number(x.quantity), 0);
  const save = useMutation({
    mutationFn: () => api.patch(`/production/fabric-productions/dyeing/${line.id}`, {
      output_kg: num(out), received_date: date || null, rate: num(rate), ...(cost !== "" ? { cost: num(cost) } : {}),
    }),
    onSuccess: onDone, onError: onFail,
  });
  return (
    <div className="mx-4 mb-4 rounded-lg border border-dashed border-border p-3 grid gap-3 grid-cols-2 md:grid-cols-5 items-end">
      <div><Field label="Dyed kg back" value={out} onChange={setOut} />
        {Number(out) > sentWithRolls && <p className="mt-1 text-[11px] text-destructive">More than the {fpQty(sentWithRolls)} sent</p>}</div>
      <div className="text-xs font-medium">Back on<div className="mt-1"><DatePicker value={date} onChange={setDate} /></div></div>
      <Field label="Rate / kg" value={rate} onChange={setRate} step="0.01" />
      <Field label="Charge (₹)" value={cost} onChange={setCost} step="0.01" placeholder="rate × kg" />
      <button disabled={save.isPending || Number(out) > sentWithRolls} onClick={() => save.mutate()} className="rounded-lg px-3 py-2 text-xs font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Save</button>
    </div>
  );
}

function ExtraRoll({ line, onDone, onFail }: { line: StagedDyeingLine; onDone: Done; onFail: Fail }) {
  const warehouses = useWarehouseOptions();
  const [wh, setWh] = useState("");
  const [product, setProduct] = useState("");
  const [batch, setBatch] = useState("");
  const [qty, setQty] = useState("");
  const products = useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 200 } })).data.data as { id: string; name: string; code: string }[],
  });
  const sources = useQuery({
    queryKey: ["fifo-sources", product, wh],
    queryFn: async () => (await api.get("/inventory/fifo-sources", { params: { product_id: product, warehouse_id: wh } })).data.data as { inventory_lot_id: string | null; label: string; unit_cost: string; available: string }[],
    enabled: !!product && !!wh,
  });
  const issue = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/dyeing/${line.id}/extra-rolls`, { warehouse_id: wh, product_id: product, inventory_lot_id: batch || null, quantity: Number(qty) }),
    onSuccess: onDone, onError: onFail,
  });
  return (
    <div className="mx-4 mb-4 rounded-lg border border-dashed border-border p-3 space-y-2">
      <p className="text-xs text-muted-foreground">Rolls the dyer asked for, taken from our stock. Their cost goes to {line.colour}.</p>
      <div className="grid gap-3 md:grid-cols-[1fr_1fr_1fr_7rem_auto] items-end">
        <SearchableSelect value={wh} onChange={(v) => { setWh(v); setBatch(""); }} accent={FP_ACCENT} placeholder="From warehouse" options={warehouses} />
        <SearchableSelect value={product} onChange={(v) => { setProduct(v); setBatch(""); }} accent={FP_ACCENT} placeholder="Fabric"
          options={(products.data ?? []).map((x) => ({ value: x.id, label: `${x.code} — ${x.name}` }))} />
        <SearchableSelect value={batch} onChange={setBatch} accent={FP_ACCENT} placeholder="Oldest batch first (FIFO)" disabled={!sources.data}
          options={[{ value: "", label: "Oldest batch first (FIFO)" }, ...(sources.data ?? []).filter((x) => x.inventory_lot_id).map((x) => ({
            value: x.inventory_lot_id as string, label: x.label, meta: `${fpQty(x.available)} @ ${fpInr(x.unit_cost)}`,
          }))]} />
        <input type="number" min="0" step="0.001" value={qty} onChange={(e) => setQty(e.target.value)} placeholder="kg" className={inputCls} />
        <Confirm label="Issue" busy={issue.isPending} disabled={!wh || !product || !(Number(qty) > 0)}
          question={`Issue ${fpQty(qty)} of fabric to the dyer for ${line.colour}? It leaves stock now.`} onYes={() => issue.mutate()} />
      </div>
    </div>
  );
}

function CompactAdd({ p, line, onDone, onFail }: { p: FabricProduction; line: StagedDyeingLine; onDone: Done; onFail: Fail }) {
  const [vendor, setVendor] = useState("");
  const left = Number(line.output_kg ?? 0) - Number(line.cost_breakup.compacting_sent_kg ?? 0);
  const [kg, setKg] = useState(s(+left.toFixed(3)));
  const [date, setDate] = useState(today());
  const [rate, setRate] = useState("");
  const add = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/compacting`, {
      dyeing_line_id: line.id, vendor_id: vendor || null, sent_date: date || null, sent_kg: Number(kg), rate: num(rate),
    }),
    onSuccess: onDone, onError: onFail,
  });
  return (
    <div className="mx-4 mb-4 rounded-lg border border-dashed border-border p-3 grid gap-3 md:grid-cols-[2fr_8rem_10rem_8rem_auto] items-start">
      <VendorField label="Compacting vendor" value={vendor} onChange={setVendor} />
      <div><Field label="Sent (kg)" value={kg} onChange={setKg} />
        {Number(kg) > left && <p className="mt-1 text-[11px] text-destructive">Only {fpQty(left)} left to send</p>}</div>
      <div className="text-xs font-medium">Sent on<div className="mt-1"><DatePicker value={date} onChange={setDate} /></div></div>
      <Field label="Rate / kg" value={rate} onChange={setRate} step="0.01" placeholder="Process master" />
      <button disabled={!(Number(kg) > 0) || Number(kg) > left || add.isPending} onClick={() => add.mutate()} className="mt-5 rounded-lg px-3 py-2 text-xs font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Send</button>
    </div>
  );
}

function CompactRow({ c, open, onDone, onFail }: { c: StagedDyeingLine["compacting"][number]; open: boolean; onDone: Done; onFail: Fail }) {
  const [editing, setEditing] = useState(false);
  const [kg, setKg] = useState(s(c.received_kg));
  const [date, setDate] = useState(c.received_date ?? today());
  const save = useMutation({
    mutationFn: () => api.patch(`/production/fabric-productions/compacting/${c.id}`, { received_kg: num(kg), received_date: date || null }),
    onSuccess: (r) => { setEditing(false); onDone(r); }, onError: onFail,
  });
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className="min-w-[10rem]"><Who name={c.vendor_name} address={c.vendor_address} /></span>
      <span>Sent {fpQty(c.sent_kg)}</span>
      <span>Back {fpQty(c.received_kg)}</span>
      <span>Wastage {fpQty(c.wastage_kg)}</span>
      <span>Charge {fpInr(c.cost)}</span>
      {c.status === "at_compacting" && <span className="text-[11px] font-semibold" style={{ color: "#D97706" }}>at compacting</span>}
      {open && !editing && <button onClick={() => setEditing(true)} className="font-semibold" style={{ color: FP_ACCENT }}>{c.received_kg ? "Edit" : "Record what came back"}</button>}
      {open && <Del url={`/production/fabric-productions/compacting/${c.id}`} title="Remove this compacting entry" onDone={onDone} onFail={onFail} />}
      {editing && (
        <span className="inline-flex flex-wrap items-center gap-2">
          <input type="number" min="0" step="0.001" value={kg} onChange={(e) => setKg(e.target.value)} placeholder="kg back" className="w-24 border rounded px-1.5 py-1" />
          <span className="w-36"><DatePicker value={date} onChange={setDate} /></span>
          <button onClick={() => save.mutate()} disabled={save.isPending} className="px-2 py-1 rounded text-white font-semibold" style={{ background: FP_ACCENT }}>Save</button>
          <button onClick={() => setEditing(false)} className="px-2 py-1 rounded border">×</button>
        </span>
      )}
    </div>
  );
}

// ── 6. Fabric GRN into our warehouse ────────────────────────────────────────

function GrnSection({ p, open, onDone, onFail }: SectionProps) {
  const warehouses = useWarehouseOptions();
  const ready = (p.dyeing_lines ?? []).filter((l) => l.status === "ready");
  const [wh, setWh] = useState(p.output_warehouse_id ?? "");
  const [date, setDate] = useState(today());
  const [kg, setKg] = useState<Record<string, string>>({});
  const [on, setOn] = useState<Record<string, boolean>>({});
  const picked = ready.filter((l) => on[l.id]);
  const kgOf = (l: StagedDyeingLine) => kg[l.id] ?? s(l.cost_breakup.ready_kg);
  const receive = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/receive`, {
      warehouse_id: wh, receipt_date: date || null, lines: picked.map((l) => ({ dyeing_line_id: l.id, received_kg: Number(kgOf(l)) })),
    }),
    onSuccess: (r) => { setOn({}); setKg({}); onDone(r); }, onError: onFail,
  });
  const receipts = p.receipts ?? [];
  return (
    <Card n={6} title="Fabric GRN" subtitle="Receive finished fabric into our warehouse, colour by colour. Each colour/dia becomes its own batch and SKU, costed at its own build-up ÷ kg received. Quality is checked here.">
      {receipts.map((rc) => (
        <div key={rc.id} className="mb-4 rounded-xl border border-border p-3 text-sm">
          <p className="font-semibold">{rc.grn_number} <span className="font-normal text-muted-foreground">· {new Date(rc.receipt_date).toLocaleDateString("en-IN")} · {rc.warehouse_name}</span></p>
          {rc.lines.map((ln) => (
            <p key={ln.id} className="text-xs mt-1">
              <span className="font-mono">{ln.sku ?? ln.product_name}</span> · {fpQty(ln.received_kg)} @ {fpInr(ln.unit_cost)}/kg = {fpInr(ln.total_cost)} · batch{" "}
              <Link href={`/inventory/fabric-stock?m=fabric&v=batch`} className="font-mono underline">{ln.lot_number}</Link>
            </p>
          ))}
        </div>
      ))}
      {open && ready.length === 0 && <p className="text-sm text-muted-foreground">Nothing ready yet — a colour is ready once the dyed fabric is back and any compacting has come back.</p>}
      {open && ready.length > 0 && (
        <div className="space-y-3">
          {ready.map((l) => (
            <label key={l.id} className="flex flex-wrap items-center gap-3 text-sm">
              <input type="checkbox" checked={!!on[l.id]} onChange={(e) => setOn((x) => ({ ...x, [l.id]: e.target.checked }))} />
              <span className="font-medium min-w-[12rem]">{l.colour} {dia(l.dia)} <span className="text-xs text-muted-foreground">{l.fabric_name}</span></span>
              <span className="text-xs text-muted-foreground">ready {fpQty(l.cost_breakup.ready_kg)} · cost {fpInr(l.cost_breakup.total_cost)}</span>
              <input type="number" min="0" step="0.001" value={kgOf(l)} onChange={(e) => setKg((x) => ({ ...x, [l.id]: e.target.value }))} className="w-28 border rounded-lg px-2 py-1 text-sm" />
              <span className="text-xs">kg received{Number(kgOf(l)) > 0 && Number(kgOf(l)) <= Number(l.cost_breakup.ready_kg) && ` → ${fpInr(Number(l.cost_breakup.total_cost) / Number(kgOf(l)))}/kg`}</span>
              {Number(kgOf(l)) > Number(l.cost_breakup.ready_kg) && <span className="text-xs text-destructive">More than the {fpQty(l.cost_breakup.ready_kg)} ready</span>}
            </label>
          ))}
          <div className="grid gap-3 md:grid-cols-[1fr_12rem_auto] items-end">
            <div className="text-xs font-medium">Into warehouse *<div className="mt-1"><SearchableSelect value={wh} onChange={setWh} accent={FP_ACCENT} placeholder="Choose" options={warehouses} /></div></div>
            <div className="text-xs font-medium">GRN date<div className="mt-1"><DatePicker value={date} onChange={setDate} /></div></div>
            <Confirm label="Save GRN" busy={receive.isPending} disabled={!wh || picked.length === 0 || picked.some((l) => !(Number(kgOf(l)) > 0) || Number(kgOf(l)) > Number(l.cost_breakup.ready_kg))}
              question={`Receive ${picked.length} colour line${picked.length > 1 ? "s" : ""} into stock as new fabric batches?`} onYes={() => receive.mutate()} />
          </div>
        </div>
      )}
    </Card>
  );
}

// ── 7. Cost summary ─────────────────────────────────────────────────────────

function CostSection({ p }: { p: FabricProduction }) {
  const t = p.totals;
  const lines = p.dyeing_lines ?? [];
  if (!t) return null;
  return (
    <Card n={7} title="Cost summary" subtitle="Yarn and knitting are shared across colours by kg sent to dyeing; dyeing, extra rolls and compacting stay with their own colour.">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm mb-4">
        {[["Yarn (warehouse + PO)", fpInr(t.yarn_cost)], ["Knitting", fpInr(t.knitting_cost)], ["Dyeing", fpInr(t.dyeing_cost)], ["Extra rolls", `${fpInr(t.extra_roll_cost)} · ${fpQty(t.extra_roll_kg)}`],
          ["Compacting", fpInr(t.compacting_cost)], ["Compacting wastage", fpQty(t.compacting_wastage_kg)], ["Received", `${fpQty(t.received_kg)} · ${fpInr(t.received_cost)}`],
          ["Yarn + knitting not yet received", fpInr(t.yarn_knitting_not_received)]].map(([l, v]) => (
          <div key={l} className="rounded-xl border border-border p-3"><p className="text-[11px] uppercase tracking-wide text-muted-foreground">{l}</p><p className="font-semibold mt-0.5">{v}</p></div>
        ))}
      </div>
      {lines.length > 0 && (
        <div className="border border-border rounded-xl overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-3 py-2">Colour / dia</th><th className="px-3 py-2 text-right">Share</th><th className="px-3 py-2 text-right">Yarn</th><th className="px-3 py-2 text-right">Knitting</th>
              <th className="px-3 py-2 text-right">Dyeing</th><th className="px-3 py-2 text-right">Extra rolls</th><th className="px-3 py-2 text-right">Compacting</th><th className="px-3 py-2 text-right">Total</th><th className="px-3 py-2 text-right">Per kg</th>
            </tr></thead>
            <tbody className="divide-y divide-border">
              {lines.map((l) => {
                const c = l.cost_breakup;
                const kg = l.received_kg ?? c.ready_kg;
                return (
                  <tr key={l.id}>
                    <td className="px-3 py-2">{l.colour} {dia(l.dia)}<span className="block text-[11px] text-muted-foreground">{l.fabric_name}</span></td>
                    <td className="px-3 py-2 text-right tabular-nums">{Number(c.share_pct)}%</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(c.yarn_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(c.knitting_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(c.dyeing_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(c.extra_roll_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(c.compacting_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums font-semibold">{fpInr(c.total_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{l.unit_cost ? fpInr(l.unit_cost) : kg && Number(kg) > 0 ? `≈ ${fpInr(Number(c.total_cost) / Number(kg))}` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
