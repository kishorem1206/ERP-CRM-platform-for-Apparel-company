"use client";

// A lot stage's sub-processes (operations): copied from the style when the lot was
// made, then the lot's own. Each has a band (min–max) and an actual rate per piece;
// a rate outside the band needs a reason. Once any has a rate, the stage's rate per
// piece is their total (worked out by the server).
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";

export interface StageSubProcess {
  id: string; seq: number; name: string;
  min_rate: number | string | null; max_rate: number | string | null; planned_rate: number | string | null;
  rate_per_pc: number | string | null; rate_reason: string | null;
  from_style: boolean; out_of_band: boolean; amount: number | string | null;
}

const INR = (v: number) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const num = (v: number | string | null | undefined) => (v === null || v === undefined || v === "" ? null : Number(v));
const money = (v: number | string | null) => (num(v) === null ? "—" : INR(num(v)!));
const cell = "w-full border rounded-lg px-2 py-1 text-xs bg-background outline-none focus:ring-2 focus:ring-primary/30";

function outOfBand(rate: number | null, lo: number | null, hi: number | null) {
  return rate !== null && ((lo !== null && rate < lo) || (hi !== null && rate > hi));
}

function Row({ sp, stageId, lotId, editable, acceptedQty }: {
  sp: StageSubProcess; stageId: string; lotId: string; editable: boolean; acceptedQty: number;
}) {
  const qc = useQueryClient();
  const [rate, setRate] = useState(num(sp.rate_per_pc)?.toString() ?? "");
  const [reason, setReason] = useState(sp.rate_reason ?? "");
  const [err, setErr] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const rateNum = rate.trim() === "" ? null : Number(rate);
  const lo = num(sp.min_rate), hi = num(sp.max_rate);
  const needsReason = outOfBand(rateNum, lo, hi);
  const dirty = rateNum !== num(sp.rate_per_pc) || (needsReason && reason.trim() !== (sp.rate_reason ?? ""));
  const done = () => qc.invalidateQueries({ queryKey: ["production-lot", lotId] });

  const save = useMutation({
    mutationFn: () => api.patch(`/production/stages/${stageId}/sub-processes/${sp.id}`, {
      rate_per_pc: rateNum, rate_reason: needsReason ? reason.trim() || null : null,
    }),
    onSuccess: () => { setErr(null); return done(); },
    onError: (e) => setErr(parseApiError(e, "Couldn't save the rate.")),
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/production/stages/${stageId}/sub-processes/${sp.id}`),
    onSuccess: done,
    onError: (e) => { setConfirmDelete(false); setErr(parseApiError(e, "Couldn't remove it.")); },
  });

  const band = lo === null && hi === null ? "—" : `${lo !== null ? INR(lo) : "—"} – ${hi !== null ? INR(hi) : "—"}`;
  const amount = rateNum !== null && !Number.isNaN(rateNum) ? rateNum * acceptedQty : null;

  return (
    <>
      <tr className="border-t border-border/60 align-top" data-testid="sub-process-row">
        <td className="py-1.5 pr-3 font-medium">
          {sp.name}
          {!sp.from_style && <span className="ml-1.5 text-[10px] text-muted-foreground font-normal">added on lot</span>}
        </td>
        <td className="py-1.5 pr-3 text-muted-foreground whitespace-nowrap">{band}</td>
        <td className="py-1.5 pr-3 text-right text-muted-foreground">{money(sp.planned_rate)}</td>
        <td className="py-1.5 pr-3 w-28">
          {editable ? (
            <input
              type="number" min="0" step="0.01" inputMode="decimal" className={`${cell} text-right ${needsReason ? "border-amber-400" : ""}`}
              aria-label={`${sp.name} rate per piece`} value={rate} placeholder="₹ / pc"
              onChange={(e) => setRate(e.target.value)}
            />
          ) : (
            <span className="block text-right">{money(sp.rate_per_pc)}</span>
          )}
        </td>
        <td className="py-1.5 pr-3 text-right whitespace-nowrap">
          {amount !== null ? INR(amount) : "—"}
          {sp.out_of_band && !dirty && (
            <span title={`Outside the band: ${sp.rate_reason ?? ""}`} className="inline-flex ml-1 text-amber-600 align-middle">
              <AlertTriangle className="h-3 w-3" />
            </span>
          )}
        </td>
        <td className="py-1.5 whitespace-nowrap text-right">
          {editable && (
            <Can perm="production.edit">
              {dirty && (
                <button
                  onClick={() => save.mutate()} disabled={save.isPending || (needsReason && reason.trim().length < 3) || Number.isNaN(rateNum)}
                  className="px-2 py-1 rounded text-[11px] font-semibold text-white bg-primary disabled:opacity-40 mr-1"
                >
                  {save.isPending ? "Saving…" : "Save"}
                </button>
              )}
              {confirmDelete ? (
                <>
                  <button onClick={() => remove.mutate()} disabled={remove.isPending}
                    className="px-2 py-1 rounded text-[11px] font-semibold text-white bg-red-600 disabled:opacity-40 mr-1">
                    {remove.isPending ? "Removing…" : "Remove"}
                  </button>
                  <button onClick={() => setConfirmDelete(false)} className="px-2 py-1 rounded text-[11px] border border-border">Keep</button>
                </>
              ) : (
                <button onClick={() => setConfirmDelete(true)} aria-label={`Remove ${sp.name}`}
                  className="p-1 rounded hover:bg-muted text-muted-foreground"><Trash2 className="h-3 w-3" /></button>
              )}
            </Can>
          )}
        </td>
      </tr>
      {(needsReason || (sp.out_of_band && sp.rate_reason)) && (
        <tr>
          <td colSpan={6} className="pb-2 pr-3">
            {editable && needsReason ? (
              <input
                className={`${cell} border-amber-400`} maxLength={500} aria-label={`${sp.name} reason for a rate outside the band`}
                placeholder={`₹${rateNum} is outside ${band}. Reason, e.g. urgent order`} value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            ) : (
              <p className="text-[11px] text-amber-700">Outside the band: {sp.rate_reason}</p>
            )}
          </td>
        </tr>
      )}
      {err && <tr><td colSpan={6} className="pb-2 text-[11px] text-red-600" role="alert">{err}</td></tr>}
    </>
  );
}

function AddRow({ stageId, lotId, onDone }: { stageId: string; lotId: string; onDone: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ name: "", min: "", max: "", planned: "", rate: "", reason: "" });
  const [err, setErr] = useState<string | null>(null);
  const n = (v: string) => (v.trim() === "" ? null : Number(v));
  const needsReason = outOfBand(n(f.rate), n(f.min), n(f.max));
  const add = useMutation({
    mutationFn: () => api.post(`/production/stages/${stageId}/sub-processes`, {
      name: f.name.trim(), min_rate: n(f.min), max_rate: n(f.max), planned_rate: n(f.planned),
      rate_per_pc: n(f.rate), rate_reason: needsReason ? f.reason.trim() || null : null,
    }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["production-lot", lotId] }); onDone(); },
    onError: (e) => setErr(parseApiError(e, "Couldn't add the sub-process.")),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF((p) => ({ ...p, [k]: e.target.value }));
  return (
    <div className="mt-2 space-y-2" data-testid="add-sub-process">
      <div className="grid grid-cols-6 gap-2">
        <input className={`${cell} col-span-2`} placeholder="Sub-process name, e.g. Helper" aria-label="Sub-process name" maxLength={100} value={f.name} onChange={set("name")} autoFocus />
        <input className={cell} type="number" min="0" step="0.01" placeholder="Min ₹" aria-label="Min rate" value={f.min} onChange={set("min")} />
        <input className={cell} type="number" min="0" step="0.01" placeholder="Max ₹" aria-label="Max rate" value={f.max} onChange={set("max")} />
        <input className={cell} type="number" min="0" step="0.01" placeholder="Planned ₹" aria-label="Planned rate" value={f.planned} onChange={set("planned")} />
        <input className={cell} type="number" min="0" step="0.01" placeholder="Rate ₹ / pc" aria-label="Actual rate" value={f.rate} onChange={set("rate")} />
      </div>
      {needsReason && (
        <input className={`${cell} border-amber-400`} maxLength={500} aria-label="Reason for a rate outside the band"
          placeholder="Reason for a rate outside the band" value={f.reason} onChange={set("reason")} />
      )}
      {err && <p className="text-[11px] text-red-600" role="alert">{err}</p>}
      <div className="flex gap-2">
        <button
          onClick={() => add.mutate()}
          disabled={add.isPending || !f.name.trim() || (needsReason && f.reason.trim().length < 3)}
          className="px-3 py-1 rounded text-[11px] font-semibold text-white bg-primary disabled:opacity-40"
        >
          {add.isPending ? "Adding…" : "Add"}
        </button>
        <button onClick={onDone} className="px-3 py-1 rounded text-[11px] border border-border">Cancel</button>
      </div>
    </div>
  );
}

export function StageSubProcesses({ stageId, lotId, subProcesses, editable, acceptedQty, rateFromSubProcesses }: {
  stageId: string; lotId: string; subProcesses: StageSubProcess[]; editable: boolean;
  acceptedQty: number; rateFromSubProcesses: boolean;
}) {
  const [adding, setAdding] = useState(false);
  if (!subProcesses.length && !editable) return null;
  const total = subProcesses.reduce((s, sp) => s + (num(sp.rate_per_pc) ?? 0), 0);
  return (
    <div className="px-4 py-3 border-b border-border" data-testid="stage-sub-processes">
      <div className="flex items-center justify-between mb-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Sub-processes
          <span className="normal-case font-normal ml-1">
            {rateFromSubProcesses
              ? `· the stage's rate is their total, ${INR(total)} / pc`
              : "· give each a rate to cost this stage by sub-process"}
          </span>
        </p>
        {editable && !adding && (
          <Can perm="production.edit">
            <button onClick={() => setAdding(true)} className="inline-flex items-center gap-1 text-[11px] font-semibold text-primary hover:underline">
              <Plus className="h-3 w-3" /> Add sub-process
            </button>
          </Can>
        )}
      </div>
      {subProcesses.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 pr-3">Sub-process</th>
                <th className="py-1 pr-3">Band (min – max)</th>
                <th className="py-1 pr-3 text-right">Planned</th>
                <th className="py-1 pr-3 text-right">Rate / pc</th>
                <th className="py-1 pr-3 text-right">Amount ({acceptedQty} pcs)</th>
                <th className="py-1"></th>
              </tr>
            </thead>
            <tbody>
              {subProcesses.map((sp) => (
                <Row key={`${sp.id}-${sp.rate_per_pc}-${sp.rate_reason}`} sp={sp} stageId={stageId} lotId={lotId} editable={editable} acceptedQty={acceptedQty} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!subProcesses.length && !adding && <p className="text-xs text-muted-foreground">None yet. Add one if this stage is paid by operation.</p>}
      {adding && <AddRow stageId={stageId} lotId={lotId} onDone={() => setAdding(false)} />}
    </div>
  );
}
