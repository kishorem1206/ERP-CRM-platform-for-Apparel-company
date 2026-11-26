"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";

const ACCENT = "#0049A7";
const q3 = (v: number | string | null | undefined) => (v == null || v === "" ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const inr = (v: number | string | null | undefined) => (v == null || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v)));

interface Material { id: string; product_id: string; product_name: string; product_type: string; unit_abbreviation: string | null; planned_qty: string | null; issued_qty: string }
interface Allocation {
  id: string; lot_material_id: string | null; product_id: string; product_name: string; sku: string | null; inventory_lot_id: string;
  lot_number: string; supplier_batch_no: string | null; source_type: string | null; unit_cost: string | null; warehouse_id: string;
  warehouse_name: string | null; quantity: string; issued_qty: string; status: string; value: string; unit: string | null;
}
interface Option {
  inventory_lot_id: string; warehouse_id: string; warehouse_name: string; unit_cost: string; available: string; lot_number: string;
  supplier_batch_no: string | null; source_type: string | null; colour: string | null; gsm: string | null; dia: string | null;
  sku: string | null; received_date: string | null; age_days: number | null; quality_status: string;
}

/**
 * Fabric for a garment lot: what's needed, which batches are reserved for it
 * and what's been issued. No yarn here — fabric is made from yarn in
 * Inventory › Yarn to Fabric.
 */
export function LotFabricAllocation({ lotId, closed }: { lotId: string; closed: boolean }) {
  const qc = useQueryClient();
  const router = useRouter();
  const { can } = usePermissions();
  const canEdit = can("production.edit") && !closed;
  const make = useMutation({
    mutationFn: async (v: { materialId: string; qty: number }) =>
      (await api.post(`/production/lots/${lotId}/make-fabric`, { lot_material_id: v.materialId, quantity: v.qty })).data.data as { id: string },
    onSuccess: (d) => router.push(`/production/fabric-production/${d.id}`),
    onError: (e) => setError(parseApiError(e, "Could not start fabric production")),
  });
  const [picking, setPicking] = useState<Material | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<{ id: string; kind: "issue" | "release"; qty: string } | null>(null);
  const materials = useQuery({
    queryKey: ["lot-materials", lotId],
    queryFn: async () => (await api.get(`/production/lots/${lotId}/materials`)).data.data as Material[],
  });
  const allocations = useQuery({
    queryKey: ["lot-allocations", lotId],
    queryFn: async () => (await api.get(`/production/lots/${lotId}/allocations`)).data.data as Allocation[],
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["lot-allocations", lotId] });
    qc.invalidateQueries({ queryKey: ["lot-materials", lotId] });
    qc.invalidateQueries({ queryKey: ["production-mis", "lot", lotId] });
    qc.invalidateQueries({ queryKey: ["production-lot", lotId, "bom"] });
    qc.invalidateQueries({ queryKey: ["batches"] });
  };
  const act = useMutation({
    mutationFn: (c: { id: string; kind: "issue" | "release"; qty: string }) =>
      c.kind === "issue" ? api.post(`/production/allocations/${c.id}/issue`, { quantity: Number(c.qty) || null })
        : api.post(`/production/allocations/${c.id}/release`),
    onSuccess: () => { setConfirm(null); setError(""); refresh(); },
    onError: (e) => { setConfirm(null); setError(parseApiError(e, "That didn't work")); },
  });

  const fabrics = (materials.data ?? []).filter((m) => m.product_type === "fabric");
  const allocs = allocations.data ?? [];
  const open = (a: Allocation) => (a.status === "reserved" ? Number(a.quantity) - Number(a.issued_qty) : 0);

  return (
    <section className="bg-card border border-border rounded-2xl overflow-hidden">
      {picking && <ReserveModal lotId={lotId} material={picking} need={Math.max(0,
        (Number(picking.planned_qty) || 0) - Number(picking.issued_qty) - allocs.filter((a) => a.product_id === picking.product_id).reduce((t, a) => t + open(a), 0))}
        onClose={() => setPicking(null)} onDone={() => { setPicking(null); refresh(); }} />}
      <div className="px-6 py-4 border-b border-border">
        <h2 className="text-sm font-semibold">Fabric for this lot</h2>
        <p className="text-xs text-muted-foreground mt-0.5">Reserve fabric batches (oldest first, each at its own FIFO cost), then issue them when cutting needs them. Yarn isn&rsquo;t issued to garment lots.</p>
      </div>
      <div className="p-6 space-y-4">
        {error && <p className="text-sm text-destructive">{error}</p>}
        {fabrics.length === 0 && (
          <p className="text-sm text-muted-foreground">No fabric on this lot&rsquo;s material list yet — use Auto-fill or add the fabric in Materials above.</p>
        )}
        {fabrics.map((m) => {
          const mine = allocs.filter((a) => a.product_id === m.product_id);
          const reserved = mine.reduce((t, a) => t + open(a), 0);
          const planned = Number(m.planned_qty) || 0;
          const issued = Number(m.issued_qty) || 0;
          const need = Math.max(0, planned - issued - reserved);
          return (
            <div key={m.id} className="rounded-xl border border-border">
              <div className="flex flex-wrap items-center gap-4 px-4 py-3 bg-muted/30 border-b border-border">
                <p className="font-semibold text-sm flex-1">{m.product_name}</p>
                <p className="text-xs">Planned <b>{q3(planned)}</b> · Reserved <b>{q3(reserved)}</b> · Issued <b>{q3(issued)}</b> {m.unit_abbreviation}</p>
                {need > 0 && <span className="text-xs font-semibold text-destructive">Still needed {q3(need)}</span>}
                {canEdit && need > 0 && (
                  <button onClick={() => setPicking(m)} className="rounded-lg px-3 py-1.5 text-xs font-semibold text-white" style={{ background: ACCENT }}>Reserve batches</button>
                )}
                {canEdit && need > 0 && can("production.create") && (
                  <button onClick={() => make.mutate({ materialId: m.id, qty: +need.toFixed(3) })} disabled={make.isPending}
                    title="Start a Yarn to Fabric production for what's still needed, with the style's yarn blend planned"
                    className="rounded-lg px-3 py-1.5 text-xs font-semibold border border-input hover:bg-muted disabled:opacity-50">
                    {make.isPending ? "Starting…" : "Make from yarn"}
                  </button>
                )}
              </div>
              {mine.length > 0 && (
                <table className="w-full text-sm">
                  <thead><tr className="text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-2">Batch</th><th className="px-4 py-2">Warehouse</th><th className="px-4 py-2 text-right">Reserved</th>
                    <th className="px-4 py-2 text-right">Issued</th><th className="px-4 py-2 text-right">FIFO cost</th><th className="px-4 py-2 text-right">Value</th><th />
                  </tr></thead>
                  <tbody className="divide-y divide-border">
                    {mine.map((a) => (
                      <tr key={a.id}>
                        <td className="px-4 py-2"><span className="font-mono text-xs font-semibold">{a.lot_number}</span>{a.sku && <span className="text-[11px] text-muted-foreground"> · {a.sku}</span>}</td>
                        <td className="px-4 py-2 text-xs">{a.warehouse_name}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{q3(a.quantity)}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{q3(a.issued_qty)}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{inr(a.unit_cost)}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{inr(a.value)}</td>
                        <td className="px-4 py-2 text-right whitespace-nowrap">
                          {a.status !== "reserved" ? <span className="text-xs text-muted-foreground">Issued</span> : !canEdit ? null : confirm?.id === a.id ? (
                            <span className="inline-flex items-center gap-1.5 text-xs">
                              {confirm.kind === "issue" ? (
                                <>Issue <input type="number" min="0" step="0.001" value={confirm.qty} onChange={(e) => setConfirm({ ...confirm, qty: e.target.value })} className="w-20 border rounded px-1.5 py-1" /> now?</>
                              ) : <>Release {q3(open(a))}?</>}
                              <button onClick={() => act.mutate(confirm)} disabled={act.isPending} className="px-2 py-1 rounded font-semibold text-white" style={{ background: confirm.kind === "issue" ? ACCENT : "hsl(var(--destructive))" }}>Yes</button>
                              <button onClick={() => setConfirm(null)} className="px-2 py-1 rounded border">No</button>
                            </span>
                          ) : (
                            <span className="inline-flex gap-2">
                              <button onClick={() => setConfirm({ id: a.id, kind: "issue", qty: String(open(a)) })} className="text-xs font-semibold" style={{ color: ACCENT }}>Issue</button>
                              <button onClick={() => setConfirm({ id: a.id, kind: "release", qty: "" })} className="text-xs text-muted-foreground underline">Release</button>
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function ReserveModal({ lotId, material, need, onClose, onDone }: { lotId: string; material: Material; need: number; onClose: () => void; onDone: () => void }) {
  const [error, setError] = useState("");
  const options = useQuery({
    queryKey: ["allocation-options", lotId, material.product_id],
    queryFn: async () => (await api.get(`/production/lots/${lotId}/allocation-options`, { params: { product_id: material.product_id } })).data.data as Option[],
  });
  const opts = useMemo(() => (options.data ?? []).filter((o) => o.quality_status === "passed" || o.quality_status == null), [options.data]);
  // Pre-fill oldest first until the need is covered.
  const [qty, setQty] = useState<Record<string, string> | null>(null);
  const filled = useMemo(() => {
    if (qty) return qty;
    let left = need;
    const out: Record<string, string> = {};
    for (const o of opts) {
      if (left <= 0) break;
      const t = Math.min(Number(o.available), left);
      out[`${o.inventory_lot_id}|${o.warehouse_id}`] = String(+t.toFixed(3));
      left -= t;
    }
    return out;
  }, [qty, opts, need]);
  const chosen = opts.filter((o) => Number(filled[`${o.inventory_lot_id}|${o.warehouse_id}`]) > 0);
  const total = chosen.reduce((t, o) => t + Number(filled[`${o.inventory_lot_id}|${o.warehouse_id}`]), 0);
  const value = chosen.reduce((t, o) => t + Number(filled[`${o.inventory_lot_id}|${o.warehouse_id}`]) * Number(o.unit_cost), 0);
  const free = opts.reduce((t, o) => t + Number(o.available), 0);
  const save = useMutation({
    mutationFn: async () => {
      for (const o of chosen) {
        await api.post(`/production/lots/${lotId}/allocations`, {
          product_id: material.product_id, inventory_lot_id: o.inventory_lot_id, warehouse_id: o.warehouse_id,
          quantity: Number(filled[`${o.inventory_lot_id}|${o.warehouse_id}`]), lot_material_id: material.id,
        });
      }
    },
    onSuccess: onDone,
    onError: (e) => setError(parseApiError(e, "Could not reserve")),
  });

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-3xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <div><h2 className="text-base font-semibold">Reserve {material.product_name}</h2>
          <p className="text-xs text-muted-foreground">Needed {q3(need)} {material.unit_abbreviation} · oldest batches are filled first</p></div>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-6 space-y-4">
        {options.isLoading ? <p className="text-sm text-muted-foreground">Loading…</p> : opts.length === 0 ? (
          <p className="text-sm text-muted-foreground">No batches of this fabric are free in any warehouse.</p>
        ) : (
          <div className="border border-border rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                <th className="px-3 py-2">Batch</th><th className="px-3 py-2">Warehouse</th><th className="px-3 py-2">Received</th>
                <th className="px-3 py-2 text-right">Free</th><th className="px-3 py-2 text-right">FIFO cost</th><th className="px-3 py-2 text-right">Reserve</th>
              </tr></thead>
              <tbody className="divide-y divide-border">
                {opts.map((o) => {
                  const k = `${o.inventory_lot_id}|${o.warehouse_id}`;
                  return (
                    <tr key={k}>
                      <td className="px-3 py-2"><p className="font-mono text-xs font-semibold">{o.lot_number}</p>
                        <p className="text-[11px] text-muted-foreground">{[o.sku, o.colour, o.gsm && `${Number(o.gsm)} GSM`, o.dia && `${Number(o.dia)}" dia`, o.source_type === "production" ? "made in-house" : o.source_type === "purchase" ? "bought" : null].filter(Boolean).join(" · ")}</p></td>
                      <td className="px-3 py-2 text-xs">{o.warehouse_name}</td>
                      <td className="px-3 py-2 text-xs">{o.received_date ? new Date(o.received_date).toLocaleDateString("en-IN") : "—"}<p className="text-muted-foreground">{o.age_days ?? "—"} days</p></td>
                      <td className="px-3 py-2 text-right tabular-nums">{q3(o.available)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{inr(o.unit_cost)}</td>
                      <td className="px-3 py-2 text-right">
                        <input type="number" min="0" max={Number(o.available)} step="0.001" value={filled[k] ?? ""}
                          onChange={(e) => setQty({ ...filled, [k]: e.target.value })} className="w-24 border rounded-lg px-2 py-1 text-sm text-right bg-background" />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {free < need && (
          <div className="rounded-xl border border-destructive/40 bg-destructive/5 p-3 text-sm">
            <p className="font-semibold text-destructive">Short by {q3(need - free)} {material.unit_abbreviation}</p>
            <p className="text-xs mt-1">Get more fabric: <Link href="/purchase/orders" className="underline font-medium">buy it (purchase order)</Link>, or close this and use <b>Make from yarn</b> to start a fabric production with the style&rsquo;s yarn blend.</p>
          </div>
        )}
        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm">Reserving <b>{q3(total)}</b> · value <b>{inr(value)}</b></p>
          <div className="flex gap-2">
            <button onClick={onClose} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted">Cancel</button>
            <button disabled={total <= 0 || save.isPending} onClick={() => { setError(""); save.mutate(); }}
              className="text-white rounded-xl px-4 py-2 text-sm font-semibold disabled:opacity-50" style={{ background: ACCENT }}>
              {save.isPending ? "Reserving…" : "Reserve"}
            </button>
          </div>
        </div>
      </div>
    </ModalShell>
  );
}
