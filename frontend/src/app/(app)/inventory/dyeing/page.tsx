"use client";
import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Droplets, Pencil, Plus, Search, Trash2, X, XCircle } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can, usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { fmtDate } from "@/components/documents/pdf-document-page";
import { useCreateMaster } from "@/lib/use-create-master";

const ACCENT = "#0F78FF";
const inputCls = "w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";
const PAGE_SIZE = 50;
// Most a dyeing may gain in weight; the server refuses more (same limit).
const MAX_GAIN_PCT = 10;
// Vendor types that are never the dyer.
const NOT_DYERS = ["supplier", "transporter", "agent"];

interface DyeingLine { id: string; colour_id: string; colour_name: string | null; variant_id: string; sku: string | null; quantity: string; unit_cost: string | null }
interface Dyeing {
  id: string; dyeing_number: string; dyeing_date: string; product_id: string; product_name: string | null; product_code: string | null;
  from_variant_id: string | null; from_sku: string | null; warehouse_id: string; warehouse_name: string | null;
  vendor_id: string | null; vendor_name: string | null; input_qty: string; output_qty: string; gain_loss_qty: string;
  grey_cost: string | null; dyeing_charge: string | null; rate_per_kg: string | null; notes: string | null;
  status: "done" | "cancelled"; cancelled_at: string | null; cancel_reason: string | null; lines: DyeingLine[];
}
interface Source { variant_id: string | null; sku: string | null; dia: string | null; colour: string | null; balance: string }

const kg = (v: string | number) => `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 })} kg`;
const inr = (v: string | number | null) => (v == null ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v)));
const today = () => new Date().toLocaleDateString("en-CA");   // local YYYY-MM-DD

function useFabrics() {
  return useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 500 } })).data.data as { id: string; name: string; code: string }[],
  });
}

export default function FabricDyeingPage() {
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  const [form, setForm] = useState<{ edit?: Dyeing } | null>(null);
  const [viewId, setViewId] = useState<string | null>(null);
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  const [productId, setProductId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const fabrics = useFabrics();

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchText.trim()), 300);
    return () => clearTimeout(t);
  }, [searchText]);
  useEffect(() => setPage(1), [search, productId, fromDate, toDate, status]);

  const list = useQuery({
    queryKey: ["dyeings", search, productId, fromDate, toDate, status, page],
    queryFn: async () => {
      const res = await api.get("/inventory/dyeings", {
        params: {
          q: search || undefined, product_id: productId || undefined, from_date: fromDate || undefined,
          to_date: toDate || undefined, status: status || undefined, page, page_size: PAGE_SIZE,
        },
      });
      return { rows: res.data.data as Dyeing[], total: (res.data.meta?.total ?? 0) as number };
    },
    placeholderData: keepPreviousData,
  });
  const rows = list.data?.rows ?? [];
  const total = list.data?.total ?? 0;
  const filtered = !!(search || productId || fromDate || toDate || status);
  const clear = () => { setSearchText(""); setSearch(""); setProductId(""); setFromDate(""); setToDate(""); setStatus(""); };

  return (
    <div className="p-8 space-y-6">
      {form && <DyeingForm edit={form.edit} onClose={() => setForm(null)} />}
      {viewId && !form && (
        <DyeingDetail id={viewId} showValue={showValue} onClose={() => setViewId(null)}
          onCorrect={(d) => { setForm({ edit: d }); setViewId(null); }} />
      )}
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
          <button onClick={() => setForm({})}
            className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white hover:opacity-90 active:scale-95" style={{ background: ACCENT }}>
            <Plus className="h-4 w-4" /> Record Dyeing
          </button>
        </Can>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 border rounded-xl px-3 py-1.5 bg-background w-64">
          <Search className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          <input value={searchText} onChange={(e) => setSearchText(e.target.value)} placeholder="No., fabric, SKU, dyer or notes"
            aria-label="Search dyeings" className="text-sm bg-transparent outline-none w-full" />
        </div>
        <div className="w-56"><SearchableSelect clearable value={productId} onChange={setProductId} placeholder="All fabrics" accent={ACCENT}
          options={(fabrics.data ?? []).map((p) => ({ value: p.id, label: p.name, meta: p.code }))} /></div>
        <div className="w-40"><SearchableSelect clearable value={status} onChange={setStatus} placeholder="Any status" accent={ACCENT}
          options={[{ value: "done", label: "Done" }, { value: "cancelled", label: "Cancelled" }]} /></div>
        <div className="w-40"><DatePicker value={fromDate} onChange={setFromDate} placeholder="From" max={toDate || undefined} /></div>
        <div className="w-40"><DatePicker value={toDate} onChange={setToDate} placeholder="To" min={fromDate || undefined} /></div>
        {filtered && <button onClick={clear} className="text-xs underline text-muted-foreground">Clear filters</button>}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        {list.isLoading ? (
          <p className="p-6 text-sm text-muted-foreground">Loading…</p>
        ) : list.isError ? (
          <div className="p-10 text-center text-sm" role="alert">
            <p className="text-destructive font-medium">Couldn&apos;t load the dyeings.</p>
            <button onClick={() => list.refetch()} className="mt-2 text-xs font-semibold underline">Try again</button>
          </div>
        ) : rows.length === 0 ? (
          <div className="p-10 text-center text-sm text-muted-foreground">
            <Droplets className="h-6 w-6 mx-auto mb-2 opacity-60" />
            {filtered ? "No dyeing matches these filters." : "No dyeing recorded yet."}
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
                  {showValue && <th className="px-4 py-3 text-right">Cost</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((d) => {
                  const gain = Number(d.gain_loss_qty);
                  const cancelled = d.status === "cancelled";
                  return (
                    <tr key={d.id} onClick={() => setViewId(d.id)} className={`align-top cursor-pointer hover:bg-muted/30 ${cancelled ? "opacity-60" : ""}`}>
                      <td className="px-4 py-3">
                        <p className="font-medium">{d.dyeing_number}
                          {cancelled && <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-destructive/10 text-destructive font-semibold uppercase">Cancelled</span>}
                        </p>
                        <p className="text-xs text-muted-foreground">{fmtDate(d.dyeing_date)}</p>
                        {d.vendor_name && <p className="text-xs text-muted-foreground">{d.vendor_name}</p>}
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-mono text-xs">{d.from_sku ?? d.product_name}</p>
                        <p className="text-xs text-muted-foreground">{kg(d.input_qty)} · {d.warehouse_name}</p>
                      </td>
                      <td className="px-4 py-3 space-y-0.5">
                        {cancelled && d.lines.length === 0 ? <p className="text-xs text-muted-foreground">Stock taken back</p> : d.lines.map((l) => (
                          <p key={l.id} className="text-xs"><span className="font-mono">{l.sku}</span>{" "}
                            <span className="text-muted-foreground">· {kg(l.quantity)}{showValue ? ` @ ${inr(l.unit_cost)}/kg` : ""}</span></p>
                        ))}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <span className={gain < 0 ? "text-destructive" : ""}>{gain > 0 ? "+" : ""}{kg(gain)}</span>
                      </td>
                      {showValue && (
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <p>{inr(Number(d.grey_cost) + Number(d.dyeing_charge))}</p>
                          <p className="text-xs text-muted-foreground">grey {inr(d.grey_cost)} + dyeing {inr(d.dyeing_charge)}</p>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {total > 0 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-border text-xs text-muted-foreground">
            <span>Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}</span>
            <span className="flex gap-2">
              <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="px-3 py-1 rounded-lg border disabled:opacity-40">Previous</button>
              <button disabled={page * PAGE_SIZE >= total} onClick={() => setPage((p) => p + 1)} className="px-3 py-1 rounded-lg border disabled:opacity-40">Next</button>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function DyeingDetail({ id, showValue, onClose, onCorrect }: {
  id: string; showValue: boolean; onClose: () => void; onCorrect: (d: Dyeing) => void;
}) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const { data: d, isLoading, isError, refetch } = useQuery({
    queryKey: ["dyeing", id],
    queryFn: async () => (await api.get(`/inventory/dyeings/${id}`)).data.data as Dyeing,
  });
  const cancel = useMutation({
    mutationFn: () => api.post(`/inventory/dyeings/${id}/cancel`, { reason: reason.trim() || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dyeings"] });
      qc.invalidateQueries({ queryKey: ["dyeing", id] });
      qc.invalidateQueries({ queryKey: ["dyeing-sources"] });
      setConfirming(false);
    },
    onError: (e) => setError(parseApiError(e, "Could not cancel the dyeing")),
  });

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <h2 className="text-base font-semibold">Dyeing {d?.dyeing_number ?? ""}
          {d?.status === "cancelled" && <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-destructive/10 text-destructive font-semibold uppercase align-middle">Cancelled</span>}
        </h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      {isError ? (
        <div className="p-6 text-sm" role="alert">
          <p className="text-destructive font-medium">Couldn&apos;t load this dyeing.</p>
          <button onClick={() => refetch()} className="mt-2 text-xs font-semibold underline">Try again</button>
        </div>
      ) : isLoading || !d ? <p className="p-6 text-sm text-muted-foreground">Loading…</p> : (
        <div className="px-6 py-5 space-y-5 text-sm">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {([
              ["Date", fmtDate(d.dyeing_date) ?? "—"], ["Dyer", d.vendor_name ?? "—"], ["Warehouse", d.warehouse_name ?? "—"],
              ["Grey fabric sent", `${d.from_sku ?? d.product_name ?? "—"} · ${kg(d.input_qty)}`],
              ["Received", kg(d.output_qty)], ["Gain / loss", `${Number(d.gain_loss_qty) > 0 ? "+" : ""}${kg(d.gain_loss_qty)}`],
              ...(showValue ? [["Grey cost", inr(d.grey_cost)], ["Dyeing charge", `${inr(d.dyeing_charge)}${d.rate_per_kg ? ` (${inr(d.rate_per_kg)}/kg)` : ""}`]] : []),
            ] as string[][]).map(([l, v]) => (
              <div key={l} className="rounded-xl border border-border p-3"><p className="text-[11px] uppercase tracking-wide text-muted-foreground">{l}</p><p className="font-medium mt-0.5">{v}</p></div>
            ))}
          </div>
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Received back</p>
            {d.lines.length === 0 ? <p className="text-muted-foreground">Stock taken back when the dyeing was cancelled.</p> : d.lines.map((l) => (
              <p key={l.id}><span className="font-mono">{l.sku}</span> · {l.colour_name} · {kg(l.quantity)}{showValue ? ` @ ${inr(l.unit_cost)}/kg` : ""}</p>
            ))}
          </div>
          {d.notes && <p className="text-muted-foreground">Notes: {d.notes}</p>}
          {d.status === "cancelled" && (
            <p className="text-muted-foreground">Cancelled {d.cancelled_at ? fmtDate(d.cancelled_at) : ""}{d.cancel_reason ? `: ${d.cancel_reason}` : ""}.</p>
          )}
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
          {d.status !== "cancelled" && (
            <Can perm="inventory.create">
              {confirming ? (
                <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-3 space-y-2">
                  <p className="text-sm">Cancel {d.dyeing_number}? The {kg(d.input_qty)} of grey fabric goes back into stock and the dyed batches are removed. The record stays, marked cancelled.</p>
                  <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)" className={inputCls} aria-label="Reason for cancelling" />
                  <div className="flex justify-end gap-2">
                    <button onClick={() => setConfirming(false)} className="border rounded-xl px-3 py-1.5 text-xs font-medium hover:bg-muted">Keep it</button>
                    <button onClick={() => { setError(""); cancel.mutate(); }} disabled={cancel.isPending}
                      className="rounded-xl px-3 py-1.5 text-xs font-semibold text-white bg-destructive hover:opacity-90 disabled:opacity-50">
                      {cancel.isPending ? "Cancelling…" : "Cancel dyeing"}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex justify-end gap-2">
                  <button onClick={() => { setError(""); setConfirming(true); }} className="flex items-center gap-1.5 border rounded-xl px-3 py-1.5 text-xs font-semibold text-destructive hover:bg-destructive/5">
                    <XCircle className="h-3.5 w-3.5" /> Cancel dyeing
                  </button>
                  <button onClick={() => onCorrect(d)} className="flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90" style={{ background: ACCENT }}>
                    <Pencil className="h-3.5 w-3.5" /> Correct
                  </button>
                </div>
              )}
              <p className="text-[11px] text-muted-foreground">Correct or cancel only while none of the dyed fabric has been used, moved or reserved.</p>
            </Can>
          )}
        </div>
      )}
    </ModalShell>
  );
}

function DyeingForm({ edit, onClose }: { edit?: Dyeing; onClose: () => void }) {
  const qc = useQueryClient();
  const warehouses = useWarehouseOptions();
  const createColour = useCreateMaster("colour");
  const [productId, setProductId] = useState(edit?.product_id ?? "");
  const [warehouseId, setWarehouseId] = useState(edit?.warehouse_id ?? "");
  const [sourceKey, setSourceKey] = useState(edit ? edit.from_variant_id ?? "none" : "");
  const [inputQty, setInputQty] = useState(edit ? String(Number(edit.input_qty)) : "");
  const [vendorId, setVendorId] = useState(edit?.vendor_id ?? "");
  const [date, setDate] = useState(edit?.dyeing_date?.slice(0, 10) ?? today());
  const [rate, setRate] = useState(edit?.rate_per_kg != null ? String(Number(edit.rate_per_kg)) : "");
  const [notes, setNotes] = useState(edit?.notes ?? "");
  const [lines, setLines] = useState<{ key: string; colour_id: string; quantity: string }[]>(
    edit?.lines.length ? edit.lines.map((l) => ({ key: l.id, colour_id: l.colour_id, quantity: String(Number(l.quantity)) })) : [{ key: "1", colour_id: "", quantity: "" }],
  );
  const [error, setError] = useState("");

  const fabrics = useFabrics();
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
  });
  // Dyers: job workers and the company's own vendor types, not suppliers,
  // transporters or agents.
  const vendors = useQuery({
    queryKey: ["dyer-vendors"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 500 } })).data.data as { id: string; name: string; vendor_type: string }[],
  });
  const dyerOptions = (vendors.data ?? [])
    .filter((v) => !NOT_DYERS.includes(v.vendor_type) || v.id === vendorId)
    .map((v) => ({ value: v.id, label: v.name, meta: v.vendor_type.replace(/_/g, " ") }));
  const sources = useQuery({
    queryKey: ["dyeing-sources", productId, warehouseId],
    queryFn: async () => (await api.get("/inventory/dyeings/sources", { params: { product_id: productId, warehouse_id: warehouseId } })).data.data as Source[],
    enabled: !!productId && !!warehouseId,
  });
  const keyOf = (s: Source) => s.variant_id ?? "none";
  // When correcting, the kg this dyeing took is given back first, so it counts as available.
  const editKey = edit ? edit.from_variant_id ?? "none" : null;
  const sameOrigin = !!edit && productId === edit.product_id && warehouseId === edit.warehouse_id;
  const sourceList: Source[] = useMemo(() => {
    const list = [...(sources.data ?? [])];
    if (sameOrigin && editKey) {
      const i = list.findIndex((s) => keyOf(s) === editKey);
      const back = Number(edit!.input_qty);
      if (i >= 0) list[i] = { ...list[i], balance: String(Number(list[i].balance) + back) };
      else list.unshift({ variant_id: edit!.from_variant_id, sku: edit!.from_sku, dia: null, colour: null, balance: String(back) });
    }
    return list;
  }, [sources.data, sameOrigin, editKey, edit]);
  const source = sourceList.find((s) => keyOf(s) === sourceKey);
  const output = useMemo(() => lines.reduce((t, l) => t + (Number(l.quantity) || 0), 0), [lines]);
  const sent = Number(inputQty) || 0;
  const tooMuchGain = sent > 0 && output > sent * (1 + MAX_GAIN_PCT / 100) + 1e-9;
  const futureDate = !!date && date > today();

  const save = useMutation({
    mutationFn: () => {
      const body = {
        product_id: productId, warehouse_id: warehouseId, from_variant_id: source?.variant_id ?? null,
        input_qty: sent, vendor_id: vendorId || null, dyeing_date: date || null,
        rate_per_kg: rate ? Number(rate) : null, notes: notes.trim() || null,
        lines: lines.filter((l) => l.colour_id && Number(l.quantity) > 0).map((l) => ({ colour_id: l.colour_id, quantity: Number(l.quantity) })),
      };
      return edit ? api.put(`/inventory/dyeings/${edit.id}`, body) : api.post("/inventory/dyeings", body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dyeings"] });
      if (edit) qc.invalidateQueries({ queryKey: ["dyeing", edit.id] });
      qc.invalidateQueries({ queryKey: ["products"] });
      qc.invalidateQueries({ queryKey: ["dyeing-sources"] });
      onClose();
    },
    onError: (e) => setError(parseApiError(e, edit ? "Could not correct the dyeing" : "Could not record the dyeing")),
  });

  const ready = productId && warehouseId && source && sent > 0 && lines.some((l) => l.colour_id && Number(l.quantity) > 0) && !tooMuchGain && !futureDate;
  const gain = output - sent;

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <h2 className="text-base font-semibold">{edit ? `Correct Dyeing ${edit.dyeing_number}` : "Record Dyeing"}</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="px-6 py-5 space-y-5">
        {edit && (
          <p className="text-xs rounded-xl bg-muted/50 px-3 py-2 text-muted-foreground">
            Saving takes back this dyeing&apos;s stock and books it again from these figures, under the same number.
          </p>
        )}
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
              placeholder={!productId || !warehouseId ? "Choose fabric and warehouse first" : sourceList.length === 0 ? "None of this fabric in that warehouse" : "Choose the SKU"}
              options={sourceList.map((s) => ({
                value: keyOf(s), label: s.sku ?? "General stock (no SKU)",
                meta: `${kg(s.balance)} in stock${s.colour ? " · already dyed" : ""}`,
              }))} /></div>
          </div>
          <label className="text-xs font-medium">Kg sent *
            <input type="number" min="0" step="0.001" value={inputQty} onChange={(e) => setInputQty(e.target.value)} placeholder="0" className={`${inputCls} mt-1`} />
            {source && sent > Number(source.balance) && <span className="text-[11px] text-destructive">Only {kg(source.balance)} in stock</span>}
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
                <input type="number" min="0" step="0.001" value={l.quantity} placeholder="kg" aria-label="Kg received"
                  onChange={(e) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, quantity: e.target.value } : x)))}
                  className={`${inputCls} w-32`} />
                <button type="button" disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}
                  className="p-2 rounded-lg hover:bg-muted text-muted-foreground disabled:opacity-30" title="Remove colour"><Trash2 className="h-4 w-4" /></button>
              </div>
            ))}
            <button type="button" onClick={() => setLines((ls) => [...ls, { key: String(Date.now()), colour_id: "", quantity: "" }])}
              className="text-xs font-semibold flex items-center gap-1" style={{ color: ACCENT }}><Plus className="h-3.5 w-3.5" /> Add colour</button>
          </div>
          {output > 0 && sent > 0 && (
            <p className={`text-xs mt-2 ${tooMuchGain ? "text-destructive" : "text-muted-foreground"}`}>
              Received {kg(output)} from {kg(sent)} sent — {gain >= 0 ? `gain of ${kg(gain)}` : `loss of ${kg(-gain)}`}.
              {tooMuchGain && ` That's more than a ${MAX_GAIN_PCT}% gain (at most ${kg(sent * (1 + MAX_GAIN_PCT / 100))}). Check the kg sent and received.`}
            </p>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="text-xs font-medium">Dyer
            <div className="mt-1"><SearchableSelect clearable value={vendorId} onChange={setVendorId} accent={ACCENT} placeholder="— optional —"
              options={dyerOptions} /></div>
          </div>
          <div className="text-xs font-medium">Date
            <div className="mt-1"><DatePicker value={date} onChange={setDate} max={today()} /></div>
            {futureDate && <span className="text-[11px] text-destructive">The date can&apos;t be in the future.</span>}
          </div>
          <label className="text-xs font-medium">Dyeing rate / kg
            <input type="number" min="0" step="0.01" value={rate} onChange={(e) => setRate(e.target.value)} placeholder="0.00" className={`${inputCls} mt-1`} />
            {Number(rate) > 0 && output > 0 && <span className="text-[11px] text-muted-foreground">Charge {inr(Number(rate) * output)} on kg received</span>}
          </label>
        </div>
        <label className="block text-xs font-medium">Notes
          <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional" className={`${inputCls} mt-1`} />
        </label>

        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted">Close</button>
          <button type="button" disabled={!ready || save.isPending} onClick={() => { setError(""); save.mutate(); }}
            className="text-white rounded-xl px-4 py-2 text-sm font-semibold hover:opacity-90 disabled:opacity-50" style={{ background: ACCENT }}>
            {save.isPending ? "Saving…" : edit ? "Save correction" : "Record Dyeing"}
          </button>
        </div>
      </div>
    </ModalShell>
  );
}
