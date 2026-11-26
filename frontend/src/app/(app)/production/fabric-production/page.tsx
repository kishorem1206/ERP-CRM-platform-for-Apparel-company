"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Factory, Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { useCreateMaster } from "@/lib/use-create-master";
import { FP_ACCENT, FabricProduction, STATUS_LABEL, StatusPill, fabricProcessesQuery, fpInr, fpQty } from "@/components/production/fabric-production";
import { usePermissions } from "@/lib/permissions";

const inputCls = "w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";
const FILTERS = [["", "All"], ["draft", "Planned"], ["in_process", "In process"], ["completed", "Completed"], ["cancelled", "Cancelled"]];

export default function FabricProductionList() {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["fabric-productions", status],
    queryFn: async () => (await api.get("/production/fabric-productions", { params: { status: status || undefined } })).data.data as FabricProduction[],
  });

  return (
    <div className="p-8 space-y-6">
      {open && <NewProduction onClose={() => setOpen(false)} onCreated={(id) => router.push(`/production/fabric-production/${id}`)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / YARN TO FABRIC</p>
          <h1 className="text-2xl font-bold tracking-tight">Yarn to Fabric Production</h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-3xl">
            Yarn issue → knitting → dyeing → compacting / finishing → quality check → fabric stock. Only the steps a fabric needs.
            Yarn is taken oldest batch first, and the fabric batch is costed at yarn + processing over the usable output.
          </p>
        </div>
        <Can perm="production.create">
          <button onClick={() => setOpen(true)} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white hover:opacity-90" style={{ background: FP_ACCENT }}>
            <Plus className="h-4 w-4" /> New Fabric Production
          </button>
        </Can>
      </div>

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit">
        {FILTERS.map(([v, l]) => (
          <button key={v} onClick={() => setStatus(v)} className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${status === v ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>{l}</button>
        ))}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-x-auto">
        {isLoading ? <p className="p-6 text-sm text-muted-foreground">Loading…</p> : !data?.length ? (
          <div className="p-10 text-center text-sm text-muted-foreground"><Factory className="h-6 w-6 mx-auto mb-2 opacity-60" />No fabric production yet.</div>
        ) : (
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-4 py-3">No.</th><th className="px-4 py-3">Fabric</th><th className="px-4 py-3">Steps</th><th className="px-4 py-3">Status</th>
              <th className="px-4 py-3 text-right">Yarn used</th><th className="px-4 py-3 text-right">Fabric out</th><th className="px-4 py-3 text-right">Cost / kg</th>
            </tr></thead>
            <tbody className="divide-y divide-border">
              {data.map((p) => (
                <tr key={p.id} className="hover:bg-muted/30 cursor-pointer" onClick={() => router.push(`/production/fabric-production/${p.id}`)}>
                  <td className="px-4 py-3 font-medium">{p.production_number}</td>
                  <td className="px-4 py-3"><p>{p.product_name}</p><p className="font-mono text-[11px] text-muted-foreground">{p.sku ?? ""}</p></td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    {p.processes.filter((s) => s.status !== "skipped").map((s) => s.process_name).join(" → ") || "—"}
                    <p>{p.processes.filter((s) => s.status === "completed").length} of {p.processes.filter((s) => s.status !== "skipped").length} done</p>
                  </td>
                  <td className="px-4 py-3"><StatusPill status={p.status} /></td>
                  <td className="px-4 py-3 text-right tabular-nums">{fpQty(p.yarn_issued_qty)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{p.output_qty ? fpQty(p.output_qty) : "—"}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{p.cost_per_unit ? fpInr(p.cost_per_unit) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <p className="text-[11px] text-muted-foreground">{Object.values(STATUS_LABEL).join(" · ")}</p>
    </div>
  );
}

function NewProduction({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const warehouses = useWarehouseOptions();
  const createColour = useCreateMaster("colour");
  const [productId, setProductId] = useState("");
  const [dia, setDia] = useState("");
  const [colourId, setColourId] = useState("");
  const [gsm, setGsm] = useState("");
  const [knit, setKnit] = useState("");
  const [planned, setPlanned] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const { can } = usePermissions();
  const masters = useQuery(fabricProcessesQuery);
  // Steps are Process master ids, in order; Knitting → Dyeing → Compacting to start.
  const [stepIds, setStepIds] = useState<string[] | null>(null);
  const defaults = (masters.data ?? []).filter((m) => ["knitting", "dyeing", "compacting"].includes(m.name.toLowerCase()))
    .sort((a, b) => ["knitting", "dyeing", "compacting"].indexOf(a.name.toLowerCase()) - ["knitting", "dyeing", "compacting"].indexOf(b.name.toLowerCase()))
    .map((m) => m.id);
  const steps = stepIds ?? defaults;
  const setSteps = (fn: (c: string[]) => string[]) => setStepIds(fn(steps));
  const [custom, setCustom] = useState("");
  const [adding, setAdding] = useState(false);
  async function addStep() {
    const name = custom.trim();
    if (!name) return;
    const found = (masters.data ?? []).find((m) => m.name.toLowerCase() === name.toLowerCase());
    if (found) { setSteps((c) => (c.includes(found.id) ? c : [...c, found.id])); setCustom(""); return; }
    if (!can("master_data.create")) { setError("Ask an admin to add this step to the Process master"); return; }
    setAdding(true);
    try {
      const res = await api.post("/master/processes", { name, used_for: "fabric", default_unit: "kg" });
      await masters.refetch();
      setSteps((c) => [...c, res.data.data.id]);
      setCustom("");
    } catch (e) { setError(parseApiError(e, "Could not add the step")); }
    finally { setAdding(false); }
  }
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const fabrics = useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 200 } })).data.data as { id: string; name: string; code: string; gsm: string | null; fabric_type: string | null }[],
  });
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
  });
  const create = useMutation({
    mutationFn: async () => (await api.post("/production/fabric-productions", {
      product_id: productId, dia: dia ? Number(dia) : null, colour_id: colourId || null, gsm: gsm ? Number(gsm) : null,
      knit_type: knit || null, planned_output_qty: planned ? Number(planned) : null, output_warehouse_id: warehouseId || null,
      notes: notes || null, processes: steps.map((id) => ({ process_master_id: id })),
    })).data.data as FabricProduction,
    onSuccess: (p) => onCreated(p.id),
    onError: (e) => setError(parseApiError(e, "Could not create the production")),
  });
  const toggle = (s: string) => setSteps((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <h2 className="text-base font-semibold">New Fabric Production</h2>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="px-6 py-5 space-y-5">
        <div className="text-xs font-medium">Fabric to make *
          <div className="mt-1"><SearchableSelect value={productId} accent={FP_ACCENT} placeholder="Choose from the Fabric master"
            onChange={(v) => {
              setProductId(v);
              const f = (fabrics.data ?? []).find((x) => x.id === v);
              if (f?.gsm && !gsm) setGsm(String(Number(f.gsm)));
              if (f?.fabric_type && !knit) setKnit(f.fabric_type);
            }}
            options={(fabrics.data ?? []).map((f) => ({ value: f.id, label: f.name, meta: f.code }))} /></div>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <label className="text-xs font-medium">Dia (inches)<input type="number" min="0" step="0.5" value={dia} onChange={(e) => setDia(e.target.value)} placeholder="30" className={`${inputCls} mt-1`} /></label>
          <div className="text-xs font-medium">Colour<div className="mt-1"><SearchableSelect value={colourId} onChange={setColourId} accent={FP_ACCENT} placeholder="Grey (undyed)"
            onCreate={createColour} createNoun="colour" options={[{ value: "", label: "Grey (undyed)" }, ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name }))]} /></div></div>
          <label className="text-xs font-medium">GSM<input type="number" min="0" value={gsm} onChange={(e) => setGsm(e.target.value)} placeholder="160" className={`${inputCls} mt-1`} /></label>
          <label className="text-xs font-medium">Knit type<input value={knit} onChange={(e) => setKnit(e.target.value)} placeholder="S/J" className={`${inputCls} mt-1`} /></label>
        </div>
        <p className="-mt-2 text-[11px] text-muted-foreground">Dia and colour decide the fabric SKU the output goes into, e.g. 30sVL-S/J-30dia-Pink.</p>
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs font-medium">Planned output (kg)<input type="number" min="0" step="0.001" value={planned} onChange={(e) => setPlanned(e.target.value)} placeholder="Optional" className={`${inputCls} mt-1`} /></label>
          <div className="text-xs font-medium">Fabric goes into<div className="mt-1"><SearchableSelect value={warehouseId} onChange={setWarehouseId} accent={FP_ACCENT} placeholder="Warehouse (can set later)" options={warehouses} /></div></div>
        </div>
        <div>
          <p className="text-xs font-medium mb-2">Steps this fabric goes through <span className="font-normal text-muted-foreground">(in order; you can change them later)</span></p>
          <div className="flex flex-wrap gap-2">
            {(masters.data ?? []).map((m) => {
              const on = steps.includes(m.id);
              return (
                <button key={m.id} type="button" onClick={() => toggle(m.id)}
                  className={`px-3 py-1.5 rounded-full text-xs font-medium border ${on ? "text-white border-transparent" : "text-muted-foreground"}`}
                  style={on ? { background: FP_ACCENT } : undefined}
                  title={[m.default_planned_rate && `₹${Number(m.default_planned_rate)}/kg`, m.default_tolerance_pct && `${Number(m.default_tolerance_pct)}% tolerance`].filter(Boolean).join(" · ") || undefined}>
                  {on ? `${steps.indexOf(m.id) + 1}. ` : ""}{m.name}
                </button>
              );
            })}
            <input value={custom} onChange={(e) => setCustom(e.target.value)} placeholder={adding ? "Adding…" : "New step…"}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addStep(); } }}
              className="border rounded-full px-3 py-1 text-xs bg-background w-32" />
          </div>
          <p className="text-[11px] text-muted-foreground mt-1.5">From the Process master (fabric steps), with their default rate and tolerance. A new step typed here is added to the master.</p>
        </div>
        <label className="block text-xs font-medium">Notes<input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional" className={`${inputCls} mt-1`} /></label>
        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted">Cancel</button>
          <button disabled={!productId || steps.length === 0 || create.isPending} onClick={() => { setError(""); create.mutate(); }}
            className="text-white rounded-xl px-4 py-2 text-sm font-semibold hover:opacity-90 disabled:opacity-50" style={{ background: FP_ACCENT }}>
            {create.isPending ? "Creating…" : "Create"}
          </button>
        </div>
      </div>
    </ModalShell>
  );
}
