"use client";
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Paperclip, Plus, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { FP_ACCENT, FabricProduction, fpInr, fpQty } from "@/components/production/fabric-production";

/** Pieces shared by the older step view and the staged (style → GRN) view. */

export const inputCls = "w-full border rounded-lg px-2.5 py-1.5 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";
export const num = (v: string) => (v === "" ? null : Number(v));
export const s = (v: string | number | null | undefined) => (v == null ? "" : String(Number(v)));

export type Done = (res: { data: { data: FabricProduction; message?: string } }) => void;
export type Fail = (e: unknown) => void;
interface Source { inventory_lot_id: string | null; label: string; supplier_batch_no: string | null; received_date: string | null; unit_cost: string; available: string }

export function Card({ n, title, subtitle, children, right }: { n?: number; title: string; subtitle?: string; children: React.ReactNode; right?: React.ReactNode }) {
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

/** The last action's result, kept in view at the bottom of the screen: the page is long and
 *  most actions are far below the header. A success fades after a few seconds; an error stays. */
export function Notice({ msg, error, onClose }: { msg: string; error: string; onClose: () => void }) {
  useEffect(() => {
    if (!msg || error) return;
    const t = setTimeout(onClose, 4000);
    return () => clearTimeout(t);
  }, [msg, error, onClose]);
  // In <body>: the page wrapper is transformed (its enter animation), which would pin a fixed child to it.
  if ((!msg && !error) || typeof document === "undefined") return null;
  return createPortal(
    <div role={error ? "alert" : "status"} className={`fixed bottom-4 left-1/2 -translate-x-1/2 z-50 w-[min(36rem,calc(100vw-2rem))] rounded-xl px-4 py-3 text-sm shadow-lg flex items-start gap-3 border ${error ? "bg-destructive/10 border-destructive/30 text-destructive" : "bg-card border-border"}`}>
      <span className="flex-1">{error || msg}</span>
      <button type="button" onClick={onClose} aria-label="Dismiss" className="p-0.5 rounded hover:bg-muted"><X className="h-3.5 w-3.5" /></button>
    </div>,
    document.body,
  );
}

/** A remove (bin) button that asks once before removing. */
export function RemoveButton({ label, onYes, busy }: { label: string; onYes: () => void; busy?: boolean }) {
  const [ask, setAsk] = useState(false);
  if (!ask) {
    return <button type="button" onClick={() => setAsk(true)} disabled={busy} title={label} aria-label={label}
      className="p-1 rounded hover:bg-muted text-muted-foreground disabled:opacity-50"><Trash2 className="h-3.5 w-3.5" /></button>;
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap">
      <span className="text-muted-foreground">Remove?</span>
      <button type="button" onClick={() => { setAsk(false); onYes(); }} className="rounded px-2 py-0.5 font-semibold text-white bg-destructive">Yes</button>
      <button type="button" onClick={() => setAsk(false)} className="rounded px-2 py-0.5 border">No</button>
    </span>
  );
}

/** A stock-moving button that asks once more before acting. */
export function Confirm({ label, question, onYes, busy, tone = "primary", disabled }: {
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

export function YarnSection({ p, open, onDone, onFail, n = 1, title = "Yarn issued" }: { p: FabricProduction; open: boolean; onDone: Done; onFail: Fail; n?: number; title?: string }) {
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
    <Card n={n} title={title} subtitle="Several yarns and colours can go into one batch. Each is taken oldest batch first, at that batch's own cost."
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

export function Attachments({ productionId, editable }: { productionId: string; editable: boolean }) {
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
            {editable && <RemoveButton label={`Remove ${a.file_name}`} busy={remove.isPending} onYes={() => remove.mutate(a.id)} />}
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
