"use client";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Droplets, Plus, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useVendorOptions, useWarehouseOptions } from "@/components/reports/filter-sources";
import { useCreateMaster } from "@/lib/use-create-master";

const ACCENT = "#0F78FF";
const inputCls = "w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";

interface DyeingLine { id: string; colour_name: string | null; sku: string | null; quantity: string; unit_cost: string }
interface Dyeing {
  id: string; dyeing_number: string; dyeing_date: string; product_name: string | null; from_sku: string | null;
  warehouse_name: string | null; vendor_name: string | null; input_qty: string; output_qty: string; gain_loss_qty: string;
  grey_cost: string; dyeing_charge: string; rate_per_kg: string | null; notes: string | null; lines: DyeingLine[];
}
interface Source { variant_id: string | null; sku: string | null; dia: string | null; colour: string | null; balance: string }

const kg = (v: string | number) => `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 })} kg`;
const inr = (v: string | number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v));
const today = () => new Date().toLocaleDateString("en-CA");   // local YYYY-MM-DD

export default function FabricDyeingPage() {
  const [open, setOpen] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["dyeings"],
    queryFn: async () => (await api.get("/inventory/dyeings")).data.data as Dyeing[],
  });

  return (
    <div className="p-8 space-y-6">
      {open && <DyeingForm onClose={() => setOpen(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">INVENTORY / FABRIC DYEING</p>
          <h1 className="text-2xl font-bold tracking-tight">Fabric Dyeing</h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">
            Grey fabric goes out and comes back in colours. Each colour gets its own SKU
            (30s-VL-S/J-34dia → 30s-VL-S/J-34dia-Grey), valued at the grey cost plus the dyeing charge.
          </p>
        </div>
        <Can perm="inventory.create">
          <button onClick={() => setOpen(true)}
            className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white hover:opacity-90 active:scale-95" style={{ background: ACCENT }}>
            <Plus className="h-4 w-4" /> Record Dyeing
          </button>
        </Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        {isLoading ? (
          <p className="p-6 text-sm text-muted-foreground">Loading…</p>
        ) : !data?.length ? (
          <div className="p-10 text-center text-sm text-muted-foreground">
            <Droplets className="h-6 w-6 mx-auto mb-2 opacity-60" />
            No dyeing recorded yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                  <th className="px-4 py-3">No. / Date</th>
                  <th className="px-4 py-3">Grey fabric sent</th>
                  <th className="px-4 py-3">Received in colours</th>
                  <th className="px-4 py-3 text-right">Gain / loss</th>
                  <th className="px-4 py-3 text-right">Cost</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.map((d) => {
                  const gain = Number(d.gain_loss_qty);
                  return (
                    <tr key={d.id} className="align-top">
                      <td className="px-4 py-3">
                        <p className="font-medium">{d.dyeing_number}</p>
                        <p className="text-xs text-muted-foreground">{new Date(d.dyeing_date).toLocaleDateString("en-IN")}</p>
                        {d.vendor_name && <p className="text-xs text-muted-foreground">{d.vendor_name}</p>}
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-mono text-xs">{d.from_sku ?? d.product_name}</p>
                        <p className="text-xs text-muted-foreground">{kg(d.input_qty)} · {d.warehouse_name}</p>
                      </td>
                      <td className="px-4 py-3 space-y-0.5">
                        {d.lines.map((l) => (
                          <p key={l.id} className="text-xs"><span className="font-mono">{l.sku}</span> <span className="text-muted-foreground">· {kg(l.quantity)} @ {inr(l.unit_cost)}/kg</span></p>
                        ))}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <span className={gain < 0 ? "text-destructive" : ""}>{gain > 0 ? "+" : ""}{kg(gain)}</span>
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <p>{inr(Number(d.grey_cost) + Number(d.dyeing_charge))}</p>
                        <p className="text-xs text-muted-foreground">grey {inr(d.grey_cost)} + dyeing {inr(d.dyeing_charge)}</p>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function DyeingForm({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const warehouses = useWarehouseOptions();
  const vendors = useVendorOptions();
  const createColour = useCreateMaster("colour");
  const [productId, setProductId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [sourceKey, setSourceKey] = useState("");
  const [inputQty, setInputQty] = useState("");
  const [vendorId, setVendorId] = useState("");
  const [date, setDate] = useState(today());
  const [rate, setRate] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<{ key: string; colour_id: string; quantity: string }[]>([{ key: "1", colour_id: "", quantity: "" }]);
  const [error, setError] = useState("");

  const fabrics = useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 200 } })).data.data as { id: string; name: string; code: string }[],
  });
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
  });
  const sources = useQuery({
    queryKey: ["dyeing-sources", productId, warehouseId],
    queryFn: async () => (await api.get("/inventory/dyeings/sources", { params: { product_id: productId, warehouse_id: warehouseId } })).data.data as Source[],
    enabled: !!productId && !!warehouseId,
  });
  const keyOf = (s: Source) => s.variant_id ?? "none";
  const source = (sources.data ?? []).find((s) => keyOf(s) === sourceKey);
  const output = useMemo(() => lines.reduce((t, l) => t + (Number(l.quantity) || 0), 0), [lines]);

  const save = useMutation({
    mutationFn: () => api.post("/inventory/dyeings", {
      product_id: productId, warehouse_id: warehouseId, from_variant_id: source?.variant_id ?? null,
      input_qty: Number(inputQty), vendor_id: vendorId || null, dyeing_date: date || null,
      rate_per_kg: rate ? Number(rate) : null, notes: notes.trim() || null,
      lines: lines.filter((l) => l.colour_id && Number(l.quantity) > 0).map((l) => ({ colour_id: l.colour_id, quantity: Number(l.quantity) })),
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dyeings"] });
      qc.invalidateQueries({ queryKey: ["products"] });
      qc.invalidateQueries({ queryKey: ["dyeing-sources"] });
      onClose();
    },
    onError: (e) => setError(parseApiError(e, "Could not record the dyeing")),
  });

  const ready = productId && warehouseId && source && Number(inputQty) > 0 && lines.some((l) => l.colour_id && Number(l.quantity) > 0);
  const gain = output - (Number(inputQty) || 0);

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <h2 className="text-base font-semibold">Record Dyeing</h2>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="px-6 py-5 space-y-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="text-xs font-medium">Fabric *
            <div className="mt-1"><SearchableSelect value={productId} onChange={(v) => { setProductId(v); setSourceKey(""); }} accent={ACCENT}
              placeholder="Choose the fabric" options={(fabrics.data ?? []).map((p) => ({ value: p.id, label: p.name, meta: p.code }))} /></div>
          </div>
          <div className="text-xs font-medium">From warehouse *
            <div className="mt-1"><SearchableSelect value={warehouseId} onChange={(v) => { setWarehouseId(v); setSourceKey(""); }} accent={ACCENT}
              placeholder="Where the grey fabric is" options={warehouses} /></div>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-[1fr_9rem] gap-4">
          <div className="text-xs font-medium">Grey fabric to dye *
            <div className="mt-1"><SearchableSelect value={sourceKey} onChange={setSourceKey} accent={ACCENT} disabled={!productId || !warehouseId}
              placeholder={!productId || !warehouseId ? "Choose fabric and warehouse first" : sources.data?.length === 0 ? "None of this fabric in that warehouse" : "Choose the SKU"}
              options={(sources.data ?? []).map((s) => ({
                value: keyOf(s), label: s.sku ?? "General stock (no SKU)",
                meta: `${kg(s.balance)} in stock${s.colour ? " · already dyed" : ""}`,
              }))} /></div>
          </div>
          <label className="text-xs font-medium">Kg sent *
            <input type="number" min="0" step="0.001" value={inputQty} onChange={(e) => setInputQty(e.target.value)} placeholder="0" className={`${inputCls} mt-1`} />
            {source && Number(inputQty) > Number(source.balance) && <span className="text-[11px] text-destructive">Only {kg(source.balance)} in stock</span>}
          </label>
        </div>

        <div>
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Received back</p>
          <div className="space-y-2">
            {lines.map((l) => (
              <div key={l.key} className="flex items-center gap-2">
                <div className="flex-1"><SearchableSelect value={l.colour_id} accent={ACCENT} placeholder="Colour"
                  onChange={(v) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, colour_id: v } : x)))}
                  onCreate={createColour} createNoun="colour"
                  options={(colours.data ?? []).filter((c) => c.id === l.colour_id || !lines.some((x) => x.colour_id === c.id)).map((c) => ({ value: c.id, label: c.name }))} /></div>
                <input type="number" min="0" step="0.001" value={l.quantity} placeholder="kg"
                  onChange={(e) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, quantity: e.target.value } : x)))}
                  className={`${inputCls} w-32`} />
                <button type="button" disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}
                  className="p-2 rounded-lg hover:bg-muted text-muted-foreground disabled:opacity-30" title="Remove colour"><Trash2 className="h-4 w-4" /></button>
              </div>
            ))}
            <button type="button" onClick={() => setLines((ls) => [...ls, { key: String(Date.now()), colour_id: "", quantity: "" }])}
              className="text-xs font-semibold flex items-center gap-1" style={{ color: ACCENT }}><Plus className="h-3.5 w-3.5" /> Add colour</button>
          </div>
          {output > 0 && Number(inputQty) > 0 && (
            <p className="text-xs text-muted-foreground mt-2">
              Received {kg(output)} from {kg(inputQty)} sent — {gain >= 0 ? `gain of ${kg(gain)}` : `loss of ${kg(-gain)}`}.
            </p>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="text-xs font-medium">Dyer
            <div className="mt-1"><SearchableSelect value={vendorId} onChange={setVendorId} accent={ACCENT} placeholder="— optional —"
              options={[{ value: "", label: "— none —" }, ...vendors]} /></div>
          </div>
          <div className="text-xs font-medium">Date
            <div className="mt-1"><DatePicker value={date} onChange={setDate} /></div>
          </div>
          <label className="text-xs font-medium">Dyeing rate / kg
            <input type="number" min="0" step="0.01" value={rate} onChange={(e) => setRate(e.target.value)} placeholder="0.00" className={`${inputCls} mt-1`} />
            {Number(rate) > 0 && output > 0 && <span className="text-[11px] text-muted-foreground">Charge {inr(Number(rate) * output)} on kg received</span>}
          </label>
        </div>
        <label className="block text-xs font-medium">Notes
          <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional" className={`${inputCls} mt-1`} />
        </label>

        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted">Cancel</button>
          <button type="button" disabled={!ready || save.isPending} onClick={() => { setError(""); save.mutate(); }}
            className="text-white rounded-xl px-4 py-2 text-sm font-semibold hover:opacity-90 disabled:opacity-50" style={{ background: ACCENT }}>
            {save.isPending ? "Saving…" : "Record Dyeing"}
          </button>
        </div>
      </div>
    </ModalShell>
  );
}
