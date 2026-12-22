"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, FileDown, IndianRupee, PackageCheck, Pencil, Undo2, X, XCircle } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";
import { COLLECTION_MODES } from "@/components/retail/bill-editor";
import { openPdf } from "@/components/retail/open-pdf";
import {
  RETAIL_ACCENT, newClientRef, orderStatusLabel, packingStatusLabel, rupees,
  type RetailOrder, type RetailOrderAdvance,
} from "@/lib/retail";

const actionCls = "inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50";
const inputCls = "w-full h-10 rounded-lg border border-input bg-background px-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const today = () => new Date().toISOString().slice(0, 10);
const modeLabel = (m: string) => COLLECTION_MODES.find((c) => c.value === m)?.label ?? m;

function Shell({ title, onClose, children, footer, wide }: {
  title: string; onClose: () => void; children: React.ReactNode; footer: React.ReactNode; wide?: boolean;
}) {
  return (
    <ModalShell maxWidth={wide ? "max-w-3xl" : "max-w-sm"} onClose={onClose}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold">{title}</h2>
        <button onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-5 space-y-3 max-h-[70vh] overflow-y-auto">{children}</div>
      <div className="flex justify-end gap-2 px-5 py-4 border-t">{footer}</div>
    </ModalShell>
  );
}

function Primary({ busy, onClick, children }: { busy: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick} disabled={busy} className="px-4 py-2 rounded-xl text-sm font-semibold text-white disabled:opacity-50" style={{ background: RETAIL_ACCENT }}>
      {children}
    </button>
  );
}

/** Pack against the order: part packing is allowed, never more than is still to pack. */
function PackModal({ order, onClose }: { order: RetailOrder; onClose: () => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const ref = useRef(newClientRef());
  const open = order.items.filter((i) => Number(i.pending_qty) > 0);
  const [rows, setRows] = useState<Record<string, { qty: string; boxes: string }>>(
    Object.fromEntries(open.map((i) => [i.id, { qty: String(Number(i.pending_qty)), boxes: "" }])));
  const [date, setDate] = useState(today());
  const [boxCount, setBoxCount] = useState("");
  const [transporter, setTransporter] = useState(order.transport_name ?? "");
  const [lr, setLr] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [destination, setDestination] = useState(order.destination ?? "");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const pack = useMutation({
    mutationFn: async () => (await api.post("/retail/packing-lists", {
      client_ref: ref.current, order_id: order.id, packing_date: date || null,
      items: open.filter((i) => Number(rows[i.id]?.qty) > 0).map((i) => ({
        order_item_id: i.id, quantity: Number(rows[i.id].qty), boxes: rows[i.id].boxes ? Number(rows[i.id].boxes) : null,
      })),
      box_count: boxCount ? Number(boxCount) : null, transporter: transporter || null, lr_number: lr || null,
      vehicle_number: vehicle || null, destination: destination || null, notes: notes || null,
    })).data.data as { id: string },
    onSuccess: (pl) => {
      qc.invalidateQueries({ queryKey: ["retail-order", order.id] });
      qc.invalidateQueries({ queryKey: ["retail-orders"] });
      qc.invalidateQueries({ queryKey: ["retail-packing-lists"] });
      router.push(`/sales/retail/packing-lists/${pl.id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "Could not pack this order.")),
  });
  function submit() {
    setError("");
    const chosen = open.filter((i) => Number(rows[i.id]?.qty) > 0);
    if (!chosen.length) return setError("Enter a quantity for at least one item.");
    const over = open.find((i) => Number(rows[i.id]?.qty) > Number(i.pending_qty));
    if (over) return setError(`${over.description}: only ${qty(over.pending_qty)} left to pack.`);
    const neg = open.find((i) => rows[i.id]?.qty !== "" && Number(rows[i.id]?.qty) < 0);
    if (neg) return setError(`${neg.description}: quantity can't be negative.`);
    pack.mutate();
  }
  const set = (id: string, patch: Partial<{ qty: string; boxes: string }>) => setRows((r) => ({ ...r, [id]: { ...r[id], ...patch } }));
  return (
    <Shell wide title={`Pack ${order.order_number}`} onClose={onClose}
      footer={<><button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Cancel</button>
        <Primary busy={pack.isPending} onClick={submit}>{pack.isPending ? "Packing…" : "Save packing list"}</Primary></>}>
      <p className="text-xs text-muted-foreground">Stock leaves the retail warehouse now (oldest stock first). Leave a quantity at 0 to pack it later.</p>
      <div className="overflow-x-auto rounded-xl border border-border">
        <table className="w-full min-w-[560px] text-sm">
          <thead><tr className="border-b text-left text-xs text-muted-foreground">
            <th className="px-3 py-2 font-medium">Item</th><th className="px-3 py-2 font-medium text-right">Ordered</th>
            <th className="px-3 py-2 font-medium text-right">To pack</th><th className="px-3 py-2 font-medium text-right">Pack now</th>
            <th className="px-3 py-2 font-medium text-right">Boxes</th>
          </tr></thead>
          <tbody>
            {open.map((i) => (
              <tr key={i.id} className="border-b last:border-0">
                <td className="px-3 py-2">{i.description}</td>
                <td className="px-3 py-2 text-right tabular-nums">{qty(i.quantity)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{qty(i.pending_qty)}</td>
                <td className="px-3 py-2 text-right">
                  <input type="number" min="0" step="1" aria-label={`Pack now ${i.description}`} value={rows[i.id]?.qty ?? ""}
                    onChange={(e) => set(i.id, { qty: e.target.value })} className={`${inputCls} w-24 text-right`} />
                </td>
                <td className="px-3 py-2 text-right">
                  <input type="number" min="0" step="1" aria-label={`Boxes ${i.description}`} value={rows[i.id]?.boxes ?? ""} placeholder="—"
                    onChange={(e) => set(i.id, { boxes: e.target.value })} className={`${inputCls} w-20 text-right`} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="text-xs text-muted-foreground">Packing date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} className={`${inputCls} mt-1`} /></label>
        <label className="text-xs text-muted-foreground">Total boxes<input type="number" min="0" value={boxCount} onChange={(e) => setBoxCount(e.target.value)} className={`${inputCls} mt-1`} /></label>
        <label className="text-xs text-muted-foreground">Transporter<input value={transporter} onChange={(e) => setTransporter(e.target.value)} className={`${inputCls} mt-1`} /></label>
        <label className="text-xs text-muted-foreground">LR number<input value={lr} onChange={(e) => setLr(e.target.value)} className={`${inputCls} mt-1`} /></label>
        <label className="text-xs text-muted-foreground">Vehicle number<input value={vehicle} onChange={(e) => setVehicle(e.target.value.toUpperCase())} className={`${inputCls} mt-1`} /></label>
        <label className="text-xs text-muted-foreground">Destination<input value={destination} onChange={(e) => setDestination(e.target.value)} className={`${inputCls} mt-1`} /></label>
      </div>
      <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notes (optional)" aria-label="Packing notes" className={inputCls} />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </Shell>
  );
}

function AdvanceModal({ order, onClose }: { order: RetailOrder; onClose: () => void }) {
  const qc = useQueryClient();
  const ref = useRef(newClientRef());
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState("cash");
  const [reference, setReference] = useState("");
  const [date, setDate] = useState(today());
  const [error, setError] = useState("");
  const add = useMutation({
    mutationFn: () => api.post(`/retail/orders/${order.id}/advances`, {
      client_ref: ref.current, amount: Number(amount), mode, reference: reference || null, advance_date: date || null,
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["retail-order", order.id] }); qc.invalidateQueries({ queryKey: ["retail-orders"] }); onClose(); },
    onError: (e: unknown) => setError(parseApiError(e, "Could not record the advance.")),
  });
  return (
    <Shell title={`Advance for ${order.order_number}`} onClose={onClose}
      footer={<><button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Cancel</button>
        <Primary busy={add.isPending} onClick={() => { setError(""); if (!(Number(amount) > 0)) return setError("Enter the amount received."); add.mutate(); }}>
          {add.isPending ? "Saving…" : "Record advance"}</Primary></>}>
      <p className="text-sm">Order total <b>{rupees(order.total_amount, 0)}</b>; advance held <b>{rupees(order.advance_available, 0)}</b>.</p>
      <label className="block text-xs text-muted-foreground">Amount (₹)<input type="number" min="0" value={amount} onChange={(e) => setAmount(e.target.value)} className={`${inputCls} mt-1`} /></label>
      <div><label className="text-xs text-muted-foreground">Received by</label>
        <SearchableSelect value={mode} onChange={(v) => setMode(v || "cash")} accent={RETAIL_ACCENT} options={COLLECTION_MODES} /></div>
      <label className="block text-xs text-muted-foreground">Reference<input value={reference} onChange={(e) => setReference(e.target.value)} placeholder="UPI / cheque no." className={`${inputCls} mt-1`} /></label>
      <label className="block text-xs text-muted-foreground">Date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} className={`${inputCls} mt-1`} /></label>
      {error && <p className="text-xs text-destructive">{error}</p>}
    </Shell>
  );
}

function RefundModal({ orderId, advance, onClose }: { orderId: string; advance: RetailOrderAdvance; onClose: () => void }) {
  const qc = useQueryClient();
  const [amount, setAmount] = useState(String(Number(advance.available)));
  const [mode, setMode] = useState(advance.mode);
  const [error, setError] = useState("");
  const refund = useMutation({
    mutationFn: () => api.post(`/retail/order-advances/${advance.id}/refund`, { amount: Number(amount), mode }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["retail-order", orderId] }); qc.invalidateQueries({ queryKey: ["retail-orders"] }); onClose(); },
    onError: (e: unknown) => setError(parseApiError(e, "Could not refund.")),
  });
  return (
    <Shell title={`Refund ${advance.receipt_number}`} onClose={onClose}
      footer={<><button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Cancel</button>
        <Primary busy={refund.isPending} onClick={() => {
          setError("");
          if (!(Number(amount) > 0)) return setError("Enter the amount to refund.");
          if (Number(amount) > Number(advance.available)) return setError(`Only ${rupees(advance.available)} is left on this advance.`);
          refund.mutate();
        }}>{refund.isPending ? "Saving…" : "Refund"}</Primary></>}>
      <p className="text-sm">Unused on this advance: <b>{rupees(advance.available)}</b></p>
      <label className="block text-xs text-muted-foreground">Amount (₹)<input type="number" min="0" value={amount} onChange={(e) => setAmount(e.target.value)} className={`${inputCls} mt-1`} /></label>
      <div><label className="text-xs text-muted-foreground">Paid back by</label>
        <SearchableSelect value={mode} onChange={(v) => setMode(v || "cash")} accent={RETAIL_ACCENT} options={COLLECTION_MODES} /></div>
      {error && <p className="text-xs text-destructive">{error}</p>}
    </Shell>
  );
}

/** Cancel the order, close it short, or cancel an advance: each needs a reason. */
function ReasonModal({ title, note, confirm, needsRefundMode, onSubmit, onClose }: {
  title: string; note: string; confirm: string; needsRefundMode?: boolean;
  onSubmit: (reason: string, refundMode: string | null) => Promise<unknown>; onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [refundMode, setRefundMode] = useState("cash");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function go() {
    setError("");
    if (reason.trim().length < 3) return setError("Give a reason (at least 3 letters).");
    setBusy(true);
    try { await onSubmit(reason.trim(), needsRefundMode ? refundMode : null); onClose(); }
    catch (e) { setError(parseApiError(e, "Could not save.")); }
    finally { setBusy(false); }
  }
  return (
    <Shell title={title} onClose={onClose}
      footer={<><button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Back</button>
        <button onClick={go} disabled={busy} className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-destructive disabled:opacity-50">{busy ? "Saving…" : confirm}</button></>}>
      <p className="text-sm text-muted-foreground">{note}</p>
      <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason" aria-label="Reason"
        className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
      {needsRefundMode && (
        <div><label className="text-xs text-muted-foreground">Give the advance back by</label>
          <SearchableSelect value={refundMode} onChange={(v) => setRefundMode(v || "cash")} accent={RETAIL_ACCENT} options={COLLECTION_MODES} /></div>
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </Shell>
  );
}

type Dialog = null | "pack" | "advance" | "cancel" | "close" | { refund: RetailOrderAdvance } | { cancelAdvance: RetailOrderAdvance };

export default function RetailOrderPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [pdfError, setPdfError] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["retail-order", id],
    queryFn: async () => (await api.get(`/retail/orders/${id}`)).data.data as RetailOrder,
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["retail-order", id] });
    qc.invalidateQueries({ queryKey: ["retail-orders"] });
  };
  const status = data?.status;
  const live = status === "open" || status === "partial";
  const packed = Number(data?.packed_qty ?? 0);
  const held = Number(data?.advance_available ?? 0);
  const version = data ? `${data.status}-${data.packed_qty}-${data.advance_available}` : "";

  return (
    <>
      {data && dialog === "pack" && <PackModal order={data} onClose={() => setDialog(null)} />}
      {data && dialog === "advance" && <AdvanceModal order={data} onClose={() => setDialog(null)} />}
      {data && dialog && typeof dialog === "object" && "refund" in dialog && <RefundModal orderId={id} advance={dialog.refund} onClose={() => setDialog(null)} />}
      {data && dialog && typeof dialog === "object" && "cancelAdvance" in dialog && (
        <ReasonModal title={`Cancel ${dialog.cancelAdvance.receipt_number}`} confirm="Cancel advance"
          note="Use this for an advance entered by mistake. Money given back to the customer is a refund instead."
          onSubmit={async (reason) => { await api.post(`/retail/order-advances/${dialog.cancelAdvance.id}/cancel`, { reason }); refresh(); }}
          onClose={() => setDialog(null)} />
      )}
      {data && dialog === "cancel" && (
        <ReasonModal title={`Cancel ${data.order_number}`} confirm="Cancel order" needsRefundMode={held > 0}
          note={held > 0 ? `The unused advance of ${rupees(held)} is given back to the customer.` : "Stock held for this order is released."}
          onSubmit={async (reason, refund_mode) => { await api.post(`/retail/orders/${id}/cancel`, { reason, refund_mode }); refresh(); }}
          onClose={() => setDialog(null)} />
      )}
      {data && dialog === "close" && (
        <ReasonModal title={`Close ${data.order_number} short`} confirm="Close short"
          note="What hasn't been packed won't be packed; the order becomes completed and its held stock is released."
          onSubmit={async (reason) => { await api.post(`/retail/orders/${id}/close-short`, { reason }); refresh(); }}
          onClose={() => setDialog(null)} />
      )}
      <PdfDocumentPage
        title="Retail order"
        number={data?.order_number}
        status={status ? (data?.closed_short_at ? "Closed short" : orderStatusLabel(status)) : undefined}
        backHref="/sales/retail/orders"
        backLabel="Back to retail orders"
        pdfPath={`/documents/retail-orders/${id}/pdf${version ? `?v=${encodeURIComponent(version)}` : ""}`}
        downloadName={`RetailOrder_${data?.order_number ?? id}.pdf`}
        loading={isLoading}
        error={isError}
        errorStatus={(error as { response?: { status?: number } } | null)?.response?.status}
        onRetry={() => refetch()}
        facts={[
          { label: "Customer", value: data ? `${data.customer_name ?? ""} · ${data.customer_mobile ?? ""}` : null },
          { label: "Date", value: fmtDate(data?.order_date) },
          { label: "Due", value: data?.due_date ? fmtDate(data.due_date) : "—" },
          { label: "Total", value: data ? rupees(data.total_amount, 0) : null },
          { label: "Packed", value: data ? `${qty(data.packed_qty)} of ${qty(data.total_qty)}` : null },
          { label: "Advance held", value: data ? rupees(data.advance_available, 0) : null },
        ]}
        actions={
          <>
            <Can perm="retail.create">
              {live && data?.items.some((i) => Number(i.pending_qty) > 0) && (
                <button className={actionCls} style={{ color: RETAIL_ACCENT }} onClick={() => setDialog("pack")}><PackageCheck className="h-4 w-4" /> Pack</button>
              )}
              {status === "open" && packed === 0 && (
                <Link href={`/sales/retail/orders/create?edit=${id}`} className={actionCls}><Pencil className="h-4 w-4" /> Change</Link>
              )}
            </Can>
            <Can perm="retail.collect">
              {live && <button className={actionCls} onClick={() => setDialog("advance")}><IndianRupee className="h-4 w-4" /> Add advance</button>}
            </Can>
            <Can perm="retail.create">
              {status === "partial" && <button className={actionCls} onClick={() => setDialog("close")}><Ban className="h-4 w-4" /> Close short</button>}
              {live && packed === 0 && <button className={`${actionCls} text-destructive`} onClick={() => setDialog("cancel")}><XCircle className="h-4 w-4" /> Cancel order</button>}
            </Can>
          </>
        }
        extra={data && (
          <div className="space-y-4">
            {data.cancel_reason && <p className="rounded-xl border border-border bg-muted/40 px-4 py-3 text-sm">Cancelled: {data.cancel_reason}</p>}
            {data.closed_short_reason && <p className="rounded-xl border border-border bg-muted/40 px-4 py-3 text-sm">Closed short: {data.closed_short_reason}</p>}
            <section className="rounded-2xl border border-border bg-card overflow-x-auto">
              <table className="w-full min-w-[560px] text-sm">
                <thead><tr className="border-b text-left text-xs text-muted-foreground">
                  <th className="px-4 py-2 font-medium">Item</th><th className="px-4 py-2 font-medium text-right">Ordered</th>
                  <th className="px-4 py-2 font-medium text-right">Packed</th><th className="px-4 py-2 font-medium text-right">To pack</th>
                  <th className="px-4 py-2 font-medium text-right">Amount</th>
                </tr></thead>
                <tbody>
                  {data.items.map((i) => (
                    <tr key={i.id} className="border-b last:border-0">
                      <td className="px-4 py-2">{i.description}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{qty(i.quantity)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{qty(i.packed_qty)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{Number(i.pending_qty) > 0 ? qty(i.pending_qty) : "—"}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{rupees(i.net_amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            <div className="grid gap-4 lg:grid-cols-2">
              <section className="rounded-2xl border border-border bg-card p-4 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Packing lists</h3>
                {data.packing_lists.length === 0 && <p className="text-sm text-muted-foreground">Nothing packed yet.</p>}
                {data.packing_lists.map((p) => (
                  <div key={p.id} className="flex items-center justify-between gap-3 text-sm">
                    <Link className="font-semibold underline" href={`/sales/retail/packing-lists/${p.id}`}>{p.packing_number}</Link>
                    <span className="text-muted-foreground">{fmtDate(p.packing_date)}</span>
                    <span>{packingStatusLabel(p.status)}{p.invoice_id && <> · <Link className="underline" href={`/sales/retail/invoices/${p.invoice_id}`}>{p.invoice_number}</Link></>}</span>
                  </div>
                ))}
              </section>
              <section className="rounded-2xl border border-border bg-card p-4 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Advances</h3>
                {data.advances.length === 0 && <p className="text-sm text-muted-foreground">No advance taken.</p>}
                {data.advances.map((a) => (
                  <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 text-sm border-b border-border last:border-0 pb-2">
                    <span>
                      <b>{a.receipt_number}</b> · {fmtDate(a.advance_date)} · {modeLabel(a.mode)}
                      <span className="block text-[11px] text-muted-foreground">
                        {rupees(a.amount)}{Number(a.applied_amount) > 0 && ` · used ${rupees(a.applied_amount)}`}
                        {Number(a.refunded_amount) > 0 && ` · refunded ${rupees(a.refunded_amount)}`}
                        {a.status === "cancelled" ? ` · cancelled (${a.cancel_reason})` : ` · unused ${rupees(a.available)}`}
                      </span>
                    </span>
                    <span className="flex items-center gap-1">
                      <button className="p-1.5 rounded-lg hover:bg-muted" title="Receipt PDF" aria-label={`Receipt PDF ${a.receipt_number}`}
                        onClick={() => { setPdfError(""); openPdf(`/documents/retail-order-advances/${a.id}/pdf`, `AdvanceReceipt_${a.receipt_number}.pdf`).catch(() => setPdfError("Could not download the receipt.")); }}>
                        <FileDown className="h-4 w-4" />
                      </button>
                      {a.status === "active" && Number(a.available) > 0 && (
                        <Can perm="retail.collect">
                          <button className="p-1.5 rounded-lg hover:bg-muted" title="Refund" aria-label={`Refund ${a.receipt_number}`} onClick={() => setDialog({ refund: a })}>
                            <Undo2 className="h-4 w-4" />
                          </button>
                        </Can>
                      )}
                      {a.status === "active" && Number(a.applied_amount) === 0 && Number(a.refunded_amount) === 0 && (
                        <Can perm="retail.manage">
                          <button className="p-1.5 rounded-lg hover:bg-muted text-destructive" title="Cancel advance" aria-label={`Cancel ${a.receipt_number}`} onClick={() => setDialog({ cancelAdvance: a })}>
                            <XCircle className="h-4 w-4" />
                          </button>
                        </Can>
                      )}
                    </span>
                  </div>
                ))}
                {pdfError && <p className="text-xs text-destructive">{pdfError}</p>}
              </section>
            </div>
          </div>
        )}
      />
    </>
  );
}
