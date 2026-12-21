"use client";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Truck, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { downloadPdf } from "@/components/sales/packing-slip";

const INDIGO = "#0049A7";

type Mode = "road" | "rail" | "air" | "ship";
type PartB = {
  distance_km: string; trans_mode: Mode; vehicle_no: string; vehicle_type: "regular" | "odc";
  transporter_id: string; transporter_name: string; trans_doc_no: string; trans_doc_date: string;
};
export type EwayBill = {
  id: string; ewb_no: string; ewb_date: string; valid_upto: string | null; status: string; provider: string;
  distance_km: number; trans_mode: Mode; vehicle_no: string | null; vehicle_type: string | null;
  transporter_id: string | null; transporter_name: string | null; trans_doc_no: string | null; trans_doc_date: string | null;
  cancelled_at: string | null; cancel_reason: string | null; cancel_remark: string | null; can_cancel: boolean;
};
type State = {
  active: EwayBill | null; bills: EwayBill[]; provider: string; problems: string[]; notices: string[];
  defaults: { vehicle_no: string | null; transporter_name: string | null; trans_doc_no: string | null; trans_doc_date: string | null };
};

const MODES = [{ value: "road", label: "Road" }, { value: "rail", label: "Rail" }, { value: "air", label: "Air" }, { value: "ship", label: "Ship" }];
const VEHICLE_TYPES = [{ value: "regular", label: "Regular" }, { value: "odc", label: "Over dimensional cargo" }];
const REASONS = [
  { value: "duplicate", label: "Duplicate" }, { value: "order_cancelled", label: "Order cancelled" },
  { value: "data_entry_mistake", label: "Data entry mistake" }, { value: "others", label: "Others" },
];
const REASON_LABEL = Object.fromEntries(REASONS.map((r) => [r.value, r.label]));

const when = (iso: string | null) => iso
  ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" })
  : "—";

function body(d: PartB) {
  const road = d.trans_mode === "road";
  return {
    distance_km: d.distance_km.trim() ? Number(d.distance_km) : null,
    trans_mode: d.trans_mode,
    vehicle_no: road ? d.vehicle_no.trim() || null : null,
    vehicle_type: d.vehicle_type,
    transporter_id: d.transporter_id.trim() || null,
    transporter_name: d.transporter_name.trim() || null,
    trans_doc_no: d.trans_doc_no.trim() || null,
    trans_doc_date: d.trans_doc_date || null,
  };
}

/** The invoice's e-way bill: make one (Part B: distance, mode, vehicle,
 *  transporter, transport document), see it, print it, cancel it within 24 hours. */
export function EwayBillPanel({ invoiceId, invoiceNumber, cancelled }: { invoiceId: string; invoiceNumber: string; cancelled: boolean }) {
  const qc = useQueryClient();
  const { can } = usePermissions();
  const canEdit = can("sales.edit");
  const [making, setMaking] = useState<PartB | null>(null);
  const [cancelling, setCancelling] = useState<{ reason: string; remark: string } | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [check, setCheck] = useState<{ problems: string[]; notices: string[] } | null>(null);
  const [checking, setChecking] = useState(false);

  const { data, isLoading, isError } = useQuery<State>({
    queryKey: ["eway-bill", invoiceId],
    queryFn: async () => (await api.get(`/sales/invoices/${invoiceId}/eway-bill`)).data.data,
  });

  // Check what was entered as it is typed, so the reasons show before Generate.
  useEffect(() => {
    if (!making) return;
    let stale = false;
    setChecking(true);
    const t = setTimeout(async () => {
      try {
        const r = await api.post(`/sales/invoices/${invoiceId}/eway-bill/check`, body(making));
        if (!stale) setCheck({ problems: r.data.data.problems, notices: r.data.data.notices });
      } catch (e) {
        if (!stale) setCheck({ problems: [parseApiError(e, "These details could not be checked.")], notices: [] });
      } finally {
        if (!stale) setChecking(false);
      }
    }, 350);
    return () => { stale = true; clearTimeout(t); };
  }, [making, invoiceId]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["eway-bill", invoiceId] });
    qc.invalidateQueries({ queryKey: ["doc-invoice", invoiceId] });
  };
  const generate = useMutation({
    mutationFn: async () => (await api.post(`/sales/invoices/${invoiceId}/eway-bill`, body(making!))).data,
    onSuccess: (res) => { setMaking(null); setError(""); setNotice(res.message ?? "E-way bill made."); refresh(); },
    onError: (e) => setError(parseApiError(e, "The e-way bill could not be made.")),
  });
  const cancel = useMutation({
    mutationFn: async () => (await api.post(`/sales/invoices/${invoiceId}/eway-bill/cancel`, cancelling)).data,
    onSuccess: (res) => { setCancelling(null); setError(""); setNotice(res.message ?? "E-way bill cancelled."); refresh(); },
    onError: (e) => setError(parseApiError(e, "The e-way bill could not be cancelled.")),
  });

  function open() {
    const d = data?.defaults;
    setError(""); setCheck(null);
    setMaking({
      distance_km: "", trans_mode: "road", vehicle_no: d?.vehicle_no ?? "", vehicle_type: "regular",
      transporter_id: "", transporter_name: d?.transporter_name ?? "", trans_doc_no: d?.trans_doc_no ?? "",
      trans_doc_date: d?.trans_doc_date ?? "",
    });
  }
  function set<K extends keyof PartB>(k: K, v: PartB[K]) { setMaking((m) => m && { ...m, [k]: v }); }

  const a = data?.active;
  const input = "w-full border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40";
  const label = "block text-xs font-medium mb-1 text-muted-foreground";

  return (
    <section aria-label="E-way bill" className="basis-full rounded-xl border border-border bg-muted/30 px-4 py-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="inline-flex items-center gap-2 text-sm font-semibold"><Truck className="h-4 w-4 text-muted-foreground" /> E-way bill</p>
        <div className="flex flex-wrap gap-2">
          {a && (
            <button type="button" onClick={() => downloadPdf(`/documents/invoices/${invoiceId}/eway-bill/pdf`, `EwayBill_${a.ewb_no}.pdf`).catch(() => setError("The e-way bill could not be printed."))}
              className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold"><FileText className="h-3.5 w-3.5" /> Print e-way bill</button>
          )}
          {a && canEdit && a.can_cancel && (
            <button type="button" onClick={() => { setError(""); setCancelling({ reason: "", remark: "" }); }}
              className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-semibold text-destructive">Cancel e-way bill</button>
          )}
          {!a && canEdit && !cancelled && data && (
            <button type="button" onClick={open} className="rounded-lg px-3 py-1.5 text-xs font-semibold text-white" style={{ background: INDIGO }}>
              Generate e-way bill
            </button>
          )}
        </div>
      </div>
      {notice && <p role="status" className="text-sm text-blue-700">{notice}</p>}
      {!making && !cancelling && error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {isLoading ? <p className="text-sm text-muted-foreground">Loading…</p>
        : isError ? <p role="alert" className="text-sm text-destructive">The e-way bill could not be loaded.</p>
        : a ? (
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm" aria-label="Live e-way bill">
            <span><span className="text-muted-foreground">No.:</span> <strong className="font-mono">{a.ewb_no}</strong></span>
            {a.provider === "sample" && <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-bold uppercase text-red-700">Sample – not valid for transport</span>}
            <span><span className="text-muted-foreground">Made:</span> {when(a.ewb_date)}</span>
            <span><span className="text-muted-foreground">Valid until:</span> {when(a.valid_upto)}</span>
            <span><span className="text-muted-foreground">By:</span> {MODES.find((m) => m.value === a.trans_mode)?.label} · {a.distance_km} km{a.vehicle_no ? ` · ${a.vehicle_no}` : ""}</span>
            {!a.can_cancel && <span className="text-muted-foreground">More than 24 hours old: it can no longer be cancelled.</span>}
          </div>
        ) : (
          <div className="text-sm space-y-1">
            <p className="text-muted-foreground">No e-way bill yet.{data?.provider === "sample" ? " E-way bills here are samples until the government portal is set up." : ""}</p>
            {!!data?.problems.length && (
              <ul aria-label="Before an e-way bill can be made" className="list-disc pl-5 text-amber-800">
                {data.problems.map((p) => <li key={p}>{p}</li>)}
              </ul>
            )}
          </div>
        )}
      {!!data?.bills.filter((b) => b.status === "cancelled").length && (
        <p className="text-xs text-muted-foreground">
          Cancelled: {data.bills.filter((b) => b.status === "cancelled").map((b) =>
            `${b.ewb_no} (${REASON_LABEL[b.cancel_reason ?? ""] ?? b.cancel_reason}${b.cancel_remark ? `: ${b.cancel_remark}` : ""})`).join(" · ")}
        </p>
      )}

      {making && (
        <ModalShell onClose={() => setMaking(null)} maxWidth="max-w-xl">
          <form aria-label="Generate e-way bill" onSubmit={(e) => { e.preventDefault(); generate.mutate(); }}>
            <div className="flex items-center justify-between px-5 py-4 border-b">
              <div>
                <h2 className="font-semibold text-base">Generate e-way bill</h2>
                <p className="text-xs text-muted-foreground">Invoice {invoiceNumber} · Part B: how the goods travel</p>
              </div>
              <button type="button" onClick={() => setMaking(null)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
            </div>
            <div className="px-5 py-4 grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="ewb-distance" className={label}>Distance (km) *</label>
                <input id="ewb-distance" type="number" min={1} max={4000} step={1} value={making.distance_km}
                  onChange={(e) => set("distance_km", e.target.value)} className={input} placeholder="1 – 4000" />
              </div>
              <div>
                <span className={label}>Mode</span>
                <div aria-label="Transport mode">
                  <SearchableSelect value={making.trans_mode} options={MODES} clearable={false}
                    onChange={(v) => set("trans_mode", (v || "road") as Mode)} />
                </div>
              </div>
              {making.trans_mode === "road" && (
                <>
                  <div>
                    <label htmlFor="ewb-vehicle" className={label}>Vehicle no.</label>
                    <input id="ewb-vehicle" maxLength={20} value={making.vehicle_no} placeholder="TN39AB1234"
                      onChange={(e) => set("vehicle_no", e.target.value.toUpperCase())} className={`${input} font-mono`} />
                  </div>
                  <div>
                    <span className={label}>Vehicle type</span>
                    <div aria-label="Vehicle type">
                      <SearchableSelect value={making.vehicle_type} options={VEHICLE_TYPES} clearable={false}
                        onChange={(v) => set("vehicle_type", (v || "regular") as PartB["vehicle_type"])} />
                    </div>
                  </div>
                </>
              )}
              <div>
                <label htmlFor="ewb-transporter-id" className={label}>Transporter ID (GSTIN / TRANSIN)</label>
                <input id="ewb-transporter-id" maxLength={15} value={making.transporter_id}
                  onChange={(e) => set("transporter_id", e.target.value.toUpperCase().trim())} className={`${input} font-mono`} />
              </div>
              <div>
                <label htmlFor="ewb-transporter-name" className={label}>Transporter name</label>
                <input id="ewb-transporter-name" maxLength={100} value={making.transporter_name}
                  onChange={(e) => set("transporter_name", e.target.value)} className={input} />
              </div>
              <div>
                <label htmlFor="ewb-doc-no" className={label}>{making.trans_mode === "road" ? "LR no." : "Transport doc. no. *"}</label>
                <input id="ewb-doc-no" maxLength={15} value={making.trans_doc_no}
                  onChange={(e) => set("trans_doc_no", e.target.value)} className={input} />
              </div>
              <div>
                <label htmlFor="ewb-doc-date" className={label}>{making.trans_mode === "road" ? "LR date" : "Transport doc. date *"}</label>
                <input id="ewb-doc-date" type="date" value={making.trans_doc_date}
                  onChange={(e) => set("trans_doc_date", e.target.value)} className={input} />
              </div>
              <div className="col-span-2 space-y-1 text-sm" aria-live="polite">
                {checking && <p className="text-xs text-muted-foreground">Checking…</p>}
                {!!check?.problems.length && (
                  <ul aria-label="To fix" className="list-disc pl-5 text-destructive">{check.problems.map((p) => <li key={p}>{p}</li>)}</ul>
                )}
                {!!check?.notices.length && (
                  <ul aria-label="Notes" className="list-disc pl-5 text-muted-foreground">{check.notices.map((p) => <li key={p}>{p}</li>)}</ul>
                )}
                {error && <p role="alert" className="text-destructive">{error}</p>}
              </div>
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t">
              <button type="button" onClick={() => setMaking(null)} className="rounded-xl border px-4 py-2 text-sm">Not now</button>
              <button type="submit" disabled={generate.isPending || checking || !check || check.problems.length > 0}
                className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: INDIGO }}>
                {generate.isPending ? "Generating…" : "Generate"}
              </button>
            </div>
          </form>
        </ModalShell>
      )}

      {cancelling && a && (
        <ModalShell onClose={() => setCancelling(null)}>
          <form aria-label="Cancel e-way bill" onSubmit={(e) => { e.preventDefault(); cancel.mutate(); }}>
            <div className="flex items-center justify-between px-5 py-4 border-b">
              <h2 className="font-semibold text-base">Cancel e-way bill {a.ewb_no}</h2>
              <button type="button" onClick={() => setCancelling(null)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
            </div>
            <div className="px-5 py-4 space-y-3">
              <p className="text-xs text-muted-foreground">An e-way bill can be cancelled within 24 hours of making it. A new one can then be made.</p>
              <div>
                <span className={label}>Reason *</span>
                <div aria-label="Reason">
                  <SearchableSelect value={cancelling.reason} options={REASONS} placeholder="Choose a reason…"
                    onChange={(v) => setCancelling((c) => c && { ...c, reason: v })} />
                </div>
              </div>
              <div>
                <label htmlFor="ewb-remark" className={label}>Remark * <span className="font-normal">({cancelling.remark.length}/50)</span></label>
                <input id="ewb-remark" maxLength={50} value={cancelling.remark}
                  onChange={(e) => setCancelling((c) => c && { ...c, remark: e.target.value })} className={input} />
              </div>
              {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t">
              <button type="button" onClick={() => setCancelling(null)} className="rounded-xl border px-4 py-2 text-sm">Keep it</button>
              <button type="submit" disabled={cancel.isPending || !cancelling.reason || !cancelling.remark.trim()}
                className="rounded-xl px-4 py-2 text-sm font-semibold text-white bg-destructive disabled:opacity-50">
                {cancel.isPending ? "Cancelling…" : "Cancel e-way bill"}
              </button>
            </div>
          </form>
        </ModalShell>
      )}
    </section>
  );
}
