"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Paperclip, Plus, Trash2 } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useVendorOptions, useWarehouseOptions } from "@/components/reports/filter-sources";
import { useCreateMaster } from "@/lib/use-create-master";
import { FP_ACCENT, FPProcess, FabricProduction, StatusPill, fabricProcessesQuery, fpInr, fpQty } from "@/components/production/fabric-production";

const inputCls = "w-full border rounded-lg px-2.5 py-1.5 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";
const num = (v: string) => (v === "" ? null : Number(v));
const s = (v: string | number | null | undefined) => (v == null ? "" : String(Number(v)));

function Card({ n, title, subtitle, children, right }: { n?: number; title: string; subtitle?: string; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="bg-card border border-border rounded-2xl overflow-hidden">
      <div className="px-6 py-4 border-b border-border flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          {n && <span className="flex-shrink-0 w-6 h-6 rounded-full text-[11px] font-bold flex items-center justify-center" style={{ background: `${FP_ACCENT}18`, color: FP_ACCENT }}>{n}</span>}
          <div><h2 className="text-sm font-semibold">{title}</h2>{subtitle && <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>}</div>
        </div>
        {right}
      </div>
      <div className="p-6">{children}</div>
    </section>
  );
}

/** A stock-moving button that asks once more before acting. */
function Confirm({ label, question, onYes, busy, tone = "primary", disabled }: {
  label: string; question: string; onYes: () => void; busy?: boolean; tone?: "primary" | "danger"; disabled?: boolean;
}) {
  const [ask, setAsk] = useState(false);
  const bg = tone === "danger" ? "hsl(var(--destructive))" : FP_ACCENT;
  if (!ask) {
    return <button type="button" disabled={disabled || busy} onClick={() => setAsk(true)}
      className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: bg }}>{busy ? "Working…" : label}</button>;
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-xs">
      <span className="text-muted-foreground max-w-xs">{question}</span>
      <button type="button" onClick={() => { setAsk(false); onYes(); }} className="rounded-lg px-3 py-1.5 font-semibold text-white" style={{ background: bg }}>Yes, go ahead</button>
      <button type="button" onClick={() => setAsk(false)} className="rounded-lg px-3 py-1.5 border">No</button>
    </span>
  );
}

export default function FabricProductionDetail() {
  const { id } = useParams() as { id: string };
  const router = useRouter();
  const qc = useQueryClient();
  const { can } = usePermissions();
  const editable = can("production.create");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const { data: p, isLoading } = useQuery({
    queryKey: ["fabric-production", id],
    queryFn: async () => (await api.get(`/production/fabric-productions/${id}`)).data.data as FabricProduction,
  });
  const apply = (res: { data: { data: FabricProduction; message?: string } }) => {
    qc.setQueryData(["fabric-production", id], res.data.data);
    qc.invalidateQueries({ queryKey: ["fabric-productions"] });
    qc.invalidateQueries({ queryKey: ["batches"] });
    qc.invalidateQueries({ queryKey: ["stock-by-sku"] });
    setMsg(res.data.message ?? "Saved");
    setError("");
  };
  const fail = (e: unknown) => { setError(parseApiError(e, "That didn't work")); setMsg(""); };
  const cancel = useMutation({ mutationFn: () => api.post(`/production/fabric-productions/${id}/cancel`), onSuccess: apply, onError: fail });

  if (isLoading || !p) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;
  const open = editable && p.status !== "completed" && p.status !== "cancelled";
  const activeSteps = p.processes.filter((x) => x.status !== "skipped");

  return (
    <div className="p-8 space-y-6 max-w-6xl">
      <div className="flex items-start gap-4">
        <button onClick={() => router.push("/production/fabric-production")} className="mt-1 p-2 rounded-lg hover:bg-muted text-muted-foreground"><ArrowLeft className="h-4 w-4" /></button>
        <div className="flex-1 flex items-start justify-between gap-4 flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / YARN TO FABRIC</p>
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="text-2xl font-bold tracking-tight">{p.production_number}</h1>
              <StatusPill status={p.status} />
            </div>
            <p className="text-sm mt-1"><span className="font-medium">{p.product_name}</span>{p.sku && <span className="font-mono text-xs text-muted-foreground"> · {p.sku}</span>}</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              {[p.knit_type, p.gsm && `${Number(p.gsm)} GSM`, p.dia && `${Number(p.dia)}" dia`, p.colour ?? "grey (undyed)",
                p.planned_output_qty && `planned ${fpQty(p.planned_output_qty)}`].filter(Boolean).join(" · ")}
            </p>
            <p className="text-xs text-muted-foreground mt-1">{activeSteps.map((x) => x.process_name).join(" → ")}</p>
            {p.production_lot_id && (
              <p className="text-xs mt-1">For garment lot <Link href={`/production/lots/${p.production_lot_id}`} className="underline font-medium">{p.production_lot_number}</Link></p>
            )}
          </div>
          {open && <Confirm label="Cancel production" tone="danger" busy={cancel.isPending} onYes={() => cancel.mutate()}
            question="Cancel it? Any yarn still issued goes back to the batches it came from, at its original cost." />}
        </div>
      </div>
      {msg && <p className="text-sm rounded-xl px-3 py-2 bg-muted">{msg}</p>}
      {error && <p className="text-sm text-destructive">{error}</p>}

      <YarnSection p={p} open={open} onDone={apply} onFail={fail} />
      <ProcessSection p={p} open={open} onDone={apply} onFail={fail} />
      <CloseSection p={p} open={open} onDone={apply} onFail={fail} />
      <Attachments productionId={p.id} editable={editable} />
    </div>
  );
}

type Done = (res: { data: { data: FabricProduction; message?: string } }) => void;
type Fail = (e: unknown) => void;
interface Source { inventory_lot_id: string | null; label: string; supplier_batch_no: string | null; received_date: string | null; unit_cost: string; available: string }

function YarnSection({ p, open, onDone, onFail }: { p: FabricProduction; open: boolean; onDone: Done; onFail: Fail }) {
  const warehouses = useWarehouseOptions();
  const [warehouseId, setWarehouseId] = useState("");
  const [yarnId, setYarnId] = useState("");
  const [batch, setBatch] = useState("");
  const [qty, setQty] = useState("");
  const [returning, setReturning] = useState<{ id: string; qty: string } | null>(null);
  const yarns = useQuery({
    queryKey: ["products", "yarn", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "yarn", page_size: 200 } })).data.data as { id: string; name: string; code: string }[],
  });
  const sources = useQuery({
    queryKey: ["fifo-sources", yarnId, warehouseId],
    queryFn: async () => (await api.get("/inventory/fifo-sources", { params: { product_id: yarnId, warehouse_id: warehouseId } })).data.data as Source[],
    enabled: !!yarnId && !!warehouseId,
  });
  // What FIFO will take, and at what cost, before anything moves.
  const preview = useMemo(() => {
    let left = Number(qty) || 0;
    const layers = (sources.data ?? []).filter((x) => !batch || x.inventory_lot_id === batch);
    const take: { label: string; qty: number; cost: number }[] = [];
    for (const l of layers) {
      if (left <= 0) break;
      const t = Math.min(Number(l.available), left);
      take.push({ label: l.label, qty: t, cost: Number(l.unit_cost) });
      left -= t;
    }
    return { take, short: left > 0 ? left : 0, value: take.reduce((v, t) => v + t.qty * t.cost, 0) };
  }, [sources.data, qty, batch]);
  const issue = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/issue-yarn`, {
      warehouse_id: warehouseId, lines: [{ product_id: yarnId, inventory_lot_id: batch || null, quantity: Number(qty) }],
    }),
    onSuccess: (res) => { setQty(""); setBatch(""); onDone(res); },
    onError: onFail,
  });
  const ret = useMutation({
    mutationFn: (r: { id: string; qty: string }) => api.post(`/production/fabric-productions/inputs/${r.id}/return`, { quantity: Number(r.qty) }),
    onSuccess: (res) => { setReturning(null); onDone(res); },
    onError: onFail,
  });
  const inputs = p.inputs ?? [];
  const plans = p.yarn_plans ?? [];

  return (
    <Card n={1} title="Yarn issued" subtitle="Several yarns and colours can go into one batch. Each is taken oldest batch first, at that batch's own cost."
      right={<span className="text-sm font-semibold tabular-nums">{fpQty(p.yarn_issued_qty)} · {fpInr(p.yarn_cost)}</span>}>
      {inputs.length > 0 && (
        <div className="border border-border rounded-xl overflow-x-auto mb-5">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-3 py-2">Yarn</th><th className="px-3 py-2">Batch</th><th className="px-3 py-2">Issued</th>
              <th className="px-3 py-2 text-right">Qty</th><th className="px-3 py-2 text-right">Returned</th><th className="px-3 py-2 text-right">Cost / kg</th><th className="px-3 py-2 text-right">Value</th><th />
            </tr></thead>
            <tbody className="divide-y divide-border">
              {inputs.map((i) => {
                const left = Number(i.quantity) - Number(i.returned_qty);
                return (
                  <tr key={i.id}>
                    <td className="px-3 py-2">{i.product_name}<p className="text-[11px] text-muted-foreground">{i.warehouse_name}</p></td>
                    <td className="px-3 py-2 font-mono text-xs">{i.lot_number ?? "older stock"}</td>
                    <td className="px-3 py-2 text-xs">{new Date(i.issue_date).toLocaleDateString("en-IN")}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpQty(i.quantity)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{Number(i.returned_qty) ? fpQty(i.returned_qty) : "—"}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(i.unit_cost)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{fpInr(left * Number(i.unit_cost))}</td>
                    <td className="px-3 py-2 text-right whitespace-nowrap">
                      {open && left > 0 && (returning?.id === i.id ? (
                        <span className="inline-flex items-center gap-1">
                          <input type="number" min="0" max={left} step="0.001" value={returning.qty} onChange={(e) => setReturning({ id: i.id, qty: e.target.value })} className="w-20 border rounded px-1.5 py-1 text-xs" />
                          <button onClick={() => ret.mutate(returning)} disabled={!Number(returning.qty) || ret.isPending} className="text-xs font-semibold px-2 py-1 rounded text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>Return</button>
                          <button onClick={() => setReturning(null)} className="text-xs px-2 py-1 rounded border">×</button>
                        </span>
                      ) : <button onClick={() => setReturning({ id: i.id, qty: String(left) })} className="text-xs underline text-muted-foreground">Return unused</button>)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {plans.length > 0 && (
        <div className="rounded-xl border border-border p-3 mb-4">
          <p className="text-xs font-semibold mb-2">Planned yarn <span className="font-normal text-muted-foreground">— the style&rsquo;s yarn blend for {fpQty(p.planned_output_qty)} of fabric</span></p>
          <div className="space-y-1.5">
            {plans.map((y) => {
              const left = y.planned_qty != null ? Number(y.planned_qty) - Number(y.issued_qty ?? 0) : null;
              return (
                <div key={y.id} className="flex flex-wrap items-center gap-3 text-sm">
                  <span className="font-medium flex-1 min-w-[10rem]">{y.yarn_name}{y.consumption_pct && <span className="text-xs text-muted-foreground"> · {Number(y.consumption_pct)}%</span>}</span>
                  <span className="text-xs">Planned {fpQty(y.planned_qty)} · Issued {fpQty(y.issued_qty ?? 0)}</span>
                  {!y.product_id && <span className="text-xs text-destructive">Not in the Yarn master — issue it by picking the yarn below</span>}
                  {open && y.product_id && left != null && left > 0 && (
                    <button onClick={() => { setYarnId(y.product_id!); setBatch(""); setQty(String(+left.toFixed(3))); }}
                      className="text-xs font-semibold" style={{ color: FP_ACCENT }}>Issue the rest ({fpQty(left)})</button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
      {inputs.length === 0 && <p className="text-sm text-muted-foreground mb-4">No yarn issued yet.</p>}
      {open && (
        <div className="rounded-xl border border-dashed border-border p-4 space-y-3">
          <p className="text-xs font-semibold">Issue yarn</p>
          <div className="grid gap-3 sm:grid-cols-[1fr_1fr_1fr_8rem]">
            <SearchableSelect value={warehouseId} onChange={(v) => { setWarehouseId(v); setBatch(""); }} accent={FP_ACCENT} placeholder="From warehouse" options={warehouses} />
            <SearchableSelect value={yarnId} onChange={(v) => { setYarnId(v); setBatch(""); }} accent={FP_ACCENT} placeholder="Yarn"
              options={(yarns.data ?? []).map((y) => ({ value: y.id, label: y.name, meta: y.code }))} />
            <SearchableSelect value={batch} onChange={setBatch} accent={FP_ACCENT} disabled={!sources.data}
              placeholder="Oldest batch first (FIFO)"
              options={[{ value: "", label: "Oldest batch first (FIFO)" }, ...(sources.data ?? []).filter((x) => x.inventory_lot_id).map((x) => ({
                value: x.inventory_lot_id as string, label: x.label, meta: `${fpQty(x.available)} @ ${fpInr(x.unit_cost)}`,
              }))]} />
            <input type="number" min="0" step="0.001" value={qty} onChange={(e) => setQty(e.target.value)} placeholder="kg" className={inputCls} />
          </div>
          {sources.data && (
            <p className="text-xs text-muted-foreground">
              {sources.data.length === 0 ? "None of this yarn in that warehouse." :
                `In stock: ${sources.data.map((x) => `${x.label} ${fpQty(x.available)} @ ${fpInr(x.unit_cost)}`).join(" → ")}`}
            </p>
          )}
          {preview.take.length > 0 && (
            <p className="text-xs">
              Will take {preview.take.map((t) => `${fpQty(t.qty)} @ ${fpInr(t.cost)} (${t.label})`).join(" + ")} = <span className="font-semibold">{fpInr(preview.value)}</span>
              {preview.short > 0 && <span className="text-destructive"> · short by {fpQty(preview.short)}</span>}
            </p>
          )}
          <Confirm label="Issue yarn" busy={issue.isPending} disabled={!warehouseId || !yarnId || !(Number(qty) > 0) || preview.short > 0}
            question={`Issue ${fpQty(qty)} of yarn worth ${fpInr(preview.value)} to ${p.production_number}? It leaves stock now.`}
            onYes={() => issue.mutate()} />
        </div>
      )}
    </Card>
  );
}

function ProcessSection({ p, open, onDone, onFail }: { p: FabricProduction; open: boolean; onDone: Done; onFail: Fail }) {
  const { can } = usePermissions();
  const qc = useQueryClient();
  const masters = useQuery(fabricProcessesQuery);
  const [stepId, setStepId] = useState("");
  const add = useMutation({
    mutationFn: (masterId: string) => api.post(`/production/fabric-productions/${p.id}/processes`, { process_master_id: masterId }),
    onSuccess: (res) => { setStepId(""); onDone(res); },
    onError: onFail,
  });
  // A new step typed here goes into the Process master (as a fabric step).
  const createStep = can("master_data.create") ? async (name: string) => {
    const res = await api.post("/master/processes", { name, used_for: "fabric", default_unit: "kg" });
    await qc.invalidateQueries({ queryKey: ["master-processes"] });
    return res.data.data.id as string;
  } : undefined;
  return (
    <Card n={2} title="Processes" subtitle="Steps from the Process master, each with its own quantities, loss, tolerance and charge. Skip what this fabric doesn't need."
      right={<span className="text-sm font-semibold tabular-nums">Charges {fpInr(p.process_cost)}</span>}>
      <div className="space-y-3">
        {p.processes.map((x) => <ProcessRow key={x.id} proc={x} open={open} onDone={onDone} onFail={onFail} />)}
        {open && (
          <div className="flex items-center gap-2">
            <div className="w-64"><SearchableSelect value={stepId} accent={FP_ACCENT} placeholder="Add a step…"
              onChange={(v) => { setStepId(v); if (v) add.mutate(v); }}
              onCreate={createStep} createNoun="fabric step"
              options={(masters.data ?? []).map((m) => ({ value: m.id, label: m.name,
                meta: [m.default_planned_rate && `₹${Number(m.default_planned_rate)}/kg`, m.default_tolerance_pct && `${Number(m.default_tolerance_pct)}%`].filter(Boolean).join(" · ") || undefined }))} /></div>
            {add.isPending && <span className="text-xs text-muted-foreground">Adding…</span>}
          </div>
        )}
      </div>
    </Card>
  );
}

function ProcessRow({ proc, open, onDone, onFail }: { proc: FPProcess; open: boolean; onDone: Done; onFail: Fail }) {
  const vendors = useVendorOptions();
  const init = () => ({
    mode: proc.mode, vendor_id: proc.vendor_id ?? "", input_qty: s(proc.input_qty), output_qty: s(proc.output_qty),
    wastage_qty: s(proc.wastage_qty), rejected_qty: s(proc.rejected_qty), tolerance_pct: s(proc.tolerance_pct),
    rate: s(proc.rate), cost: s(proc.cost), start_date: proc.start_date ?? "", completed_date: proc.completed_date ?? "",
    status: proc.status, remarks: proc.remarks ?? "",
  });
  const [f, setF] = useState(init);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { setF(init()); setDirty(false); }, [proc]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k: keyof ReturnType<typeof init>, v: string) => { setF((x) => ({ ...x, [k]: v })); setDirty(true); };
  const save = useMutation({
    mutationFn: (extra: Record<string, unknown> = {}) => api.patch(`/production/fabric-productions/processes/${proc.id}`, {
      mode: f.mode, vendor_id: f.mode === "external" ? f.vendor_id || null : null,
      input_qty: num(f.input_qty), input_unit: "kg", output_qty: num(f.output_qty), output_unit: "kg",
      ...(f.wastage_qty !== s(proc.wastage_qty) ? { wastage_qty: num(f.wastage_qty) } : {}),
      rejected_qty: num(f.rejected_qty), tolerance_pct: num(f.tolerance_pct), rate: num(f.rate),
      ...(f.cost !== s(proc.cost) ? { cost: num(f.cost) } : {}),
      start_date: f.start_date || null, completed_date: f.completed_date || null, status: f.status, remarks: f.remarks || null, ...extra,
    }),
    onSuccess: onDone, onError: onFail,
  });
  const skipped = proc.status === "skipped";

  return (
    <div className={`rounded-xl border border-border ${skipped ? "opacity-60" : ""}`}>
      <div className="flex flex-wrap items-center gap-3 px-4 py-2.5 bg-muted/30 border-b border-border">
        <span className="text-xs font-mono text-muted-foreground">{proc.seq}</span>
        <span className="font-semibold text-sm flex-1">{proc.process_name}</span>
        {proc.warning && <span className="text-[11px] font-semibold text-destructive">{proc.warning}</span>}
        {open ? (
          <div className="w-36"><SearchableSelect value={f.status} accent={FP_ACCENT} clearable={false}
            onChange={(v) => set("status", v)}
            options={[{ value: "pending", label: "Not started" }, { value: "in_process", label: "In process" }, { value: "completed", label: "Completed" }, { value: "skipped", label: "Skip (not needed)" }]} /></div>
        ) : <StatusPill status={proc.status} />}
        {open && <RemoveStep id={proc.id} onFail={onFail} />}
      </div>
      {!skipped && (
        <div className="p-4 grid gap-3 grid-cols-2 md:grid-cols-6 text-xs">
          <div className="col-span-2 md:col-span-2 font-medium">Done by
            <div className="mt-1 flex gap-2">
              {(["internal", "external"] as const).map((m) => (
                <button key={m} type="button" disabled={!open} onClick={() => set("mode", m)}
                  className={`px-2.5 py-1.5 rounded-lg border text-xs ${f.mode === m ? "text-white border-transparent" : ""}`} style={f.mode === m ? { background: FP_ACCENT } : undefined}>
                  {m === "internal" ? "In-house" : "Job worker"}
                </button>
              ))}
              {f.mode === "external" && <div className="flex-1 min-w-[9rem]"><SearchableSelect value={f.vendor_id} onChange={(v) => set("vendor_id", v)} accent={FP_ACCENT} placeholder="Job worker" disabled={!open} options={vendors} /></div>}
            </div>
          </div>
          {([["input_qty", "In (kg)"], ["output_qty", "Out (kg)"], ["rejected_qty", "Rejected (kg)"], ["wastage_qty", "Wastage (kg)"]] as const).map(([k, l]) => (
            <label key={k} className="font-medium">{l}<input disabled={!open} type="number" min="0" step="0.001" value={f[k]} onChange={(e) => set(k, e.target.value)} className={`${inputCls} mt-1`} placeholder={k === "wastage_qty" ? "auto" : ""} /></label>
          ))}
          <label className="font-medium">Tolerance %<input disabled={!open} type="number" min="0" step="0.01" value={f.tolerance_pct} onChange={(e) => set("tolerance_pct", e.target.value)} className={`${inputCls} mt-1`} /></label>
          <label className="font-medium">Rate / kg<input disabled={!open} type="number" min="0" step="0.01" value={f.rate} onChange={(e) => set("rate", e.target.value)} className={`${inputCls} mt-1`} /></label>
          <label className="font-medium">Charge (₹)<input disabled={!open} type="number" min="0" step="0.01" value={f.cost} onChange={(e) => set("cost", e.target.value)} className={`${inputCls} mt-1`} placeholder="rate × kg" /></label>
          <div className="font-medium">Started<div className="mt-1"><DatePicker value={f.start_date} onChange={(v) => set("start_date", v)} disabled={!open} /></div></div>
          <div className="font-medium">Completed<div className="mt-1"><DatePicker value={f.completed_date} onChange={(v) => set("completed_date", v)} disabled={!open} /></div></div>
          <label className="font-medium col-span-2 md:col-span-6">Remarks<input disabled={!open} value={f.remarks} onChange={(e) => set("remarks", e.target.value)} className={`${inputCls} mt-1`} /></label>
        </div>
      )}
      {open && dirty && (
        <div className="px-4 pb-3 flex justify-end">
          <button onClick={() => save.mutate({})} disabled={save.isPending} className="rounded-lg px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50" style={{ background: FP_ACCENT }}>
            {save.isPending ? "Saving…" : "Save step"}
          </button>
        </div>
      )}
    </div>
  );
}

function RemoveStep({ id, onFail }: { id: string; onFail: Fail }) {
  const qc = useQueryClient();
  const params = useParams() as { id: string };
  const del = useMutation({
    mutationFn: () => api.delete(`/production/fabric-productions/processes/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["fabric-production", params.id] }),
    onError: onFail,
  });
  return <button onClick={() => del.mutate()} title="Remove this step" className="p-1 rounded hover:bg-muted text-muted-foreground"><Trash2 className="h-3.5 w-3.5" /></button>;
}

function CloseSection({ p, open, onDone, onFail }: { p: FabricProduction; open: boolean; onDone: Done; onFail: Fail }) {
  const warehouses = useWarehouseOptions();
  const createColour = useCreateMaster("colour");
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
  });
  const [output, setOutput] = useState("");
  const [rejected, setRejected] = useState("");
  const [other, setOther] = useState("");
  const [warehouseId, setWarehouseId] = useState(p.output_warehouse_id ?? "");
  const [quality, setQuality] = useState("passed");
  const [colourId, setColourId] = useState("");
  const [date, setDate] = useState(new Date().toLocaleDateString("en-CA"));
  const openSteps = p.processes.filter((x) => x.status === "pending" || x.status === "in_process");
  const yarnCost = Number(p.yarn_cost) || 0;
  const procCost = Number(p.process_cost) || 0;
  const total = yarnCost + procCost + (Number(other) || 0);
  const perKg = Number(output) > 0 ? total / Number(output) : null;
  const wastage = Number(p.yarn_issued_qty) - (Number(output) || 0) - (Number(rejected) || 0);
  const complete = useMutation({
    mutationFn: () => api.post(`/production/fabric-productions/${p.id}/complete`, {
      output_qty: Number(output), rejected_qty: num(rejected), other_cost: num(other), output_warehouse_id: warehouseId || null,
      quality_status: quality, colour_id: colourId || null, completed_date: date || null, close_open_processes: true,
    }),
    onSuccess: onDone, onError: onFail,
  });

  if (p.status === "completed") {
    return (
      <Card n={3} title="Fabric received" subtitle="Quality checked and in stock as its own batch">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
          {[["Fabric out", fpQty(p.output_qty)], ["Rejected", fpQty(p.rejected_qty)], ["Wastage", fpQty(p.wastage_qty)], ["Quality", p.quality_status ?? "—"],
            ["Yarn (FIFO)", fpInr(p.yarn_cost)], ["Processing", fpInr(p.process_cost)], ["Other", fpInr(p.other_cost)], ["Total", fpInr(p.total_cost)]].map(([l, v]) => (
            <div key={l} className="rounded-xl border border-border p-3"><p className="text-[11px] uppercase tracking-wide text-muted-foreground">{l}</p><p className="font-semibold mt-0.5 capitalize">{v}</p></div>
          ))}
        </div>
        <p className="mt-4 text-sm">
          Cost <span className="font-semibold">{fpInr(p.cost_per_unit)} / kg</span> · batch{" "}
          <Link href={`/inventory/fabric-stock?m=fabric&v=batch&p=${p.product_id}`} className="font-mono underline">{p.output_lot_number}</Link>
          {" "}in {p.output_warehouse_name}{p.sku ? ` · SKU ${p.sku}` : ""}
        </p>
      </Card>
    );
  }
  if (p.status === "cancelled") return null;

  return (
    <Card n={3} title="Quality check & receive fabric" subtitle="The usable fabric becomes a batch at (yarn + processing + other costs) ÷ usable kg.">
      {!open ? <p className="text-sm text-muted-foreground">Not finished yet.</p> : (
        <div className="space-y-4">
          <div className="grid gap-3 grid-cols-2 md:grid-cols-4 text-xs">
            <label className="font-medium">Usable fabric (kg) *<input type="number" min="0" step="0.001" value={output} onChange={(e) => setOutput(e.target.value)} className={`${inputCls} mt-1`} /></label>
            <label className="font-medium">Rejected (kg)<input type="number" min="0" step="0.001" value={rejected} onChange={(e) => setRejected(e.target.value)} className={`${inputCls} mt-1`} /></label>
            <label className="font-medium">Other costs (₹)<input type="number" min="0" step="0.01" value={other} onChange={(e) => setOther(e.target.value)} placeholder="Transport, etc." className={`${inputCls} mt-1`} /></label>
            <div className="font-medium">Quality check<div className="mt-1"><SearchableSelect value={quality} onChange={setQuality} accent={FP_ACCENT} clearable={false}
              options={[{ value: "passed", label: "Passed" }, { value: "hold", label: "On hold" }, { value: "failed", label: "Failed" }]} /></div></div>
            <div className="font-medium">Into warehouse *<div className="mt-1"><SearchableSelect value={warehouseId} onChange={setWarehouseId} accent={FP_ACCENT} placeholder="Choose" options={warehouses} /></div></div>
            <div className="font-medium">Final colour<div className="mt-1"><SearchableSelect value={colourId} onChange={setColourId} accent={FP_ACCENT} placeholder={p.colour ?? "As planned"}
              onCreate={createColour} createNoun="colour" options={[{ value: "", label: p.colour ?? "As planned" }, ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name }))]} /></div></div>
            <div className="font-medium">Date<div className="mt-1"><DatePicker value={date} onChange={setDate} /></div></div>
          </div>
          <div className="rounded-xl bg-muted/40 p-3 text-sm grid grid-cols-2 md:grid-cols-5 gap-2">
            <p>Yarn <span className="font-semibold">{fpInr(yarnCost)}</span></p>
            <p>Processing <span className="font-semibold">{fpInr(procCost)}</span></p>
            <p>Total <span className="font-semibold">{fpInr(total)}</span></p>
            <p>Cost / kg <span className="font-semibold">{perKg ? fpInr(perKg) : "—"}</span></p>
            <p>Wastage <span className="font-semibold">{output ? fpQty(wastage) : "—"}</span></p>
          </div>
          {quality !== "passed" && <p className="text-xs text-destructive">A batch on hold or failed can't be reserved for garment lots until it's cleared.</p>}
          {openSteps.length > 0 && <p className="text-xs text-muted-foreground">Still open: {openSteps.map((x) => x.process_name).join(", ")} — they'll be marked completed.</p>}
          <Confirm label="Receive fabric into stock" busy={complete.isPending}
            disabled={!(Number(output) > 0) || !warehouseId || Number(p.yarn_issued_qty) <= 0}
            question={`Receive ${fpQty(output)} at ${perKg ? fpInr(perKg) : "—"}/kg as a new fabric batch? This closes ${p.production_number}.`}
            onYes={() => complete.mutate()} />
          {Number(p.yarn_issued_qty) <= 0 && <p className="text-xs text-muted-foreground">Issue the yarn first.</p>}
        </div>
      )}
    </Card>
  );
}

function Attachments({ productionId, editable }: { productionId: string; editable: boolean }) {
  const qc = useQueryClient();
  const key = ["attachments", "fabric_production", productionId];
  const [error, setError] = useState("");
  const list = useQuery({
    queryKey: key,
    queryFn: async () => (await api.get("/attachments", { params: { entity_type: "fabric_production", entity_id: productionId } })).data.data as { id: string; file_name: string; file_size: number | null }[],
  });
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData();
      fd.append("file", file); fd.append("entity_type", "fabric_production"); fd.append("entity_id", productionId);
      return api.post("/attachments/upload", fd, { headers: { "Content-Type": "multipart/form-data" } });
    },
    onSuccess: () => { setError(""); qc.invalidateQueries({ queryKey: key }); },
    onError: (e) => setError(parseApiError(e, "Could not attach the file")),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/attachments/${id}`),
    onSuccess: () => { setError(""); qc.invalidateQueries({ queryKey: key }); },
    onError: (e) => setError(parseApiError(e, "Could not remove the file")),
  });
  async function openFile(id: string) {
    // Open the tab now (a later window.open after awaiting is blocked as a pop-up).
    const tab = window.open("", "_blank");
    try {
      const url = (await api.get(`/attachments/${id}/url`)).data.data.url as string;
      if (url.startsWith("/api/v1/")) {
        // Kept in the database: fetch it with the signed-in session, then show it.
        const blob = (await api.get(url.slice("/api/v1".length), { responseType: "blob" })).data as Blob;
        const objectUrl = URL.createObjectURL(blob);
        if (tab) tab.location.href = objectUrl; else window.open(objectUrl, "_blank");
        setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
      } else if (tab) tab.location.href = url;
      else window.open(url, "_blank");
    } catch (e) {
      tab?.close();
      setError(parseApiError(e, "Could not open the file"));
    }
  }
  return (
    <Card title="Attachments" subtitle="Job work challans, test reports, photos (PDF, images, Excel, CSV; up to 20 MB each)">
      <div className="space-y-2">
        {(list.data ?? []).map((a) => (
          <div key={a.id} className="flex items-center gap-3 text-sm">
            <button onClick={() => openFile(a.id)} className="flex items-center gap-2 underline"><Paperclip className="h-3.5 w-3.5" />{a.file_name}</button>
            {a.file_size != null && <span className="text-xs text-muted-foreground">{a.file_size < 1024 ? "<1" : (a.file_size / 1024).toFixed(0)} KB</span>}
            {editable && <button onClick={() => remove.mutate(a.id)} title="Remove" className="p-1 rounded hover:bg-muted text-muted-foreground"><Trash2 className="h-3.5 w-3.5" /></button>}
          </div>
        ))}
        {(list.data ?? []).length === 0 && <p className="text-sm text-muted-foreground">Nothing attached.</p>}
        {editable && (
          <label className="inline-flex items-center gap-2 text-sm font-semibold cursor-pointer" style={{ color: FP_ACCENT }}>
            <Plus className="h-4 w-4" /> {upload.isPending ? "Uploading…" : "Attach a file"}
            <input type="file" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
          </label>
        )}
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
    </Card>
  );
}
