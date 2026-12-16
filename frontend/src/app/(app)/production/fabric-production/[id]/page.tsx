"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { useCreateMaster } from "@/lib/use-create-master";
import { FP_ACCENT, FPProcess, FabricProduction, StatusPill, fabricProcessesQuery, fpInr, fpQty, vendorAddressQuery } from "@/components/production/fabric-production";
import { Attachments, Card, Confirm, Done, Fail, Notice, RemoveButton, YarnSection, inputCls, num, s } from "./_parts";
import { StagedProduction } from "./_staged";

export default function FabricProductionDetail() {
  const { id } = useParams() as { id: string };
  const router = useRouter();
  const qc = useQueryClient();
  const { can } = usePermissions();
  const editable = can("production.create");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const { data: p, isLoading, isError, error: loadError, refetch } = useQuery({
    queryKey: ["fabric-production", id],
    queryFn: async () => (await api.get(`/production/fabric-productions/${id}`)).data.data as FabricProduction,
    // A missing or forbidden production won't appear on a retry.
    retry: (n, e) => ![403, 404, 422].includes((e as { response?: { status?: number } })?.response?.status ?? 0) && n < 2,
  });
  const clear = useCallback(() => { setMsg(""); setError(""); }, []);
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

  if (isError) {
    const status = (loadError as { response?: { status?: number } })?.response?.status;
    return (
      <div className="p-8 space-y-3 max-w-xl">
        <h1 className="text-xl font-semibold">{status === 404 ? "Fabric production not found" : status === 403 ? "No access" : "Couldn't load this fabric production"}</h1>
        <p className="text-sm text-muted-foreground">
          {status === 404 ? "It may have been removed, or it belongs to another company." : status === 403 ? "You don't have permission to view fabric productions." : parseApiError(loadError, "Something went wrong.")}
        </p>
        <div className="flex gap-2">
          {status !== 404 && status !== 403 && <button onClick={() => refetch()} className="rounded-xl px-4 py-2 text-sm font-semibold text-white" style={{ background: FP_ACCENT }}>Try again</button>}
          <Link href="/production/fabric-production" className="rounded-xl px-4 py-2 text-sm border">Back to fabric productions</Link>
        </div>
      </div>
    );
  }
  if (isLoading || !p) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;
  if (p.workflow === "staged") return <StagedProduction p={p} editable={editable} msg={msg} error={error} onClear={clear} onDone={apply} onFail={fail} />;
  const open = editable && p.status !== "completed" && p.status !== "cancelled";
  const activeSteps = p.processes.filter((x) => x.status !== "skipped");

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
      <Notice msg={msg} error={error} onClose={clear} />

      <YarnSection p={p} open={open} onDone={apply} onFail={fail} />
      <ProcessSection p={p} open={open} onDone={apply} onFail={fail} />
      <CloseSection p={p} open={open} onDone={apply} onFail={fail} />
      <Attachments productionId={p.id} editable={editable} />
    </div>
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
  const vendorRows = useQuery(vendorAddressQuery).data ?? [];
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
        {open && <RemoveStep id={proc.id} name={proc.process_name} onFail={onFail} />}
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
              {f.mode === "external" && <div className="flex-1 min-w-[9rem]"><SearchableSelect value={f.vendor_id} onChange={(v) => set("vendor_id", v)} accent={FP_ACCENT} placeholder="Job worker" disabled={!open} clearable
                options={vendorRows.filter((v) => v.is_active !== false || v.id === f.vendor_id).map((v) => ({ value: v.id, label: v.name }))} /></div>}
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

function RemoveStep({ id, name, onFail }: { id: string; name: string; onFail: Fail }) {
  const qc = useQueryClient();
  const params = useParams() as { id: string };
  const del = useMutation({
    mutationFn: () => api.delete(`/production/fabric-productions/processes/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["fabric-production", params.id] }),
    onError: onFail,
  });
  return <RemoveButton label={`Remove the ${name} step`} busy={del.isPending} onYes={() => del.mutate()} />;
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
