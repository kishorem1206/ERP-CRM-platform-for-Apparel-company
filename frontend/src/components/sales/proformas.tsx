"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { localToday } from "@/components/sales/sales-lines";

export interface ProformaAdvance {
  payment_id: string;
  payment_number: string;
  payment_date: string;
  amount: string;
  payment_mode: string;
  reference: string | null;
  bank_account: string | null;
  proforma_id: string | null;
  proforma_number: string | null;
  applied: string;
}
export interface Proforma {
  id: string;
  proforma_number: string;
  sales_order_id: string;
  order_number: string | null;
  customer_po_number: string | null;
  customer_id: string;
  customer_name: string | null;
  proforma_date: string;
  valid_until: string | null;
  subtotal: string;
  discount_amount: string;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  round_off: string;
  total_amount: string;
  total_qty: string;
  advance_requested: string | null;
  notes: string | null;
  status: string;
  cancel_reason: string | null;
  received_here: string;
  received_on_order: string;
  advances: ProformaAdvance[];
}

export const MODE_OPTIONS = [
  { value: "neft", label: "NEFT" }, { value: "rtgs", label: "RTGS" }, { value: "upi", label: "UPI" },
  { value: "cheque", label: "Cheque" }, { value: "cash", label: "Cash" }, { value: "other", label: "Other" },
];
export const MODE_LABEL: Record<string, string> = Object.fromEntries(MODE_OPTIONS.map((o) => [o.value, o.label]));

const ACCENT = "#0049A7";
const input = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

/** The proformas of an order form, and issuing a new one. */
export function OrderProformas({ orderId, orderStatus, orderDate, total }: {
  orderId: string; orderStatus: string; orderDate: string; total: string;
}) {
  const { can } = usePermissions();
  const [creating, setCreating] = useState(false);
  const { data, isError } = useQuery({
    queryKey: ["proformas", "order", orderId],
    queryFn: async () => (await api.get("/sales/proformas", { params: { sales_order_id: orderId, page_size: 200 } })).data.data as Proforma[],
  });
  const open = orderStatus !== "cancelled" && orderStatus !== "completed";
  const received = data?.[0]?.received_on_order;
  return (
    <section aria-label="Proformas" className="rounded-2xl border border-border bg-card px-4 py-3 text-sm">
      <div className="flex items-center justify-between gap-2 mb-1.5">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Proformas</p>
        {open && can("sales.create") && (
          <button type="button" onClick={() => setCreating(true)}
            className="inline-flex items-center gap-1 rounded-lg border border-input px-2.5 py-1 text-xs font-medium hover:bg-muted">
            <Plus className="h-3.5 w-3.5" /> Create proforma
          </button>
        )}
      </div>
      {isError ? <p className="text-xs text-destructive">The proformas could not be loaded.</p>
        : !data?.length ? <p className="text-muted-foreground text-xs">No proforma yet. Create one to send the buyer an estimate and collect an advance.</p>
        : (
          <>
            <ul className="space-y-0.5">
              {data.map((p) => (
                <li key={p.id} className="flex flex-wrap gap-x-3">
                  <Link href={`/sales/proformas/${p.id}`} className="text-primary hover:underline font-medium">{p.proforma_number}</Link>
                  <span className="text-muted-foreground">{formatDate(p.proforma_date)}{p.valid_until ? ` · valid to ${formatDate(p.valid_until)}` : ""}</span>
                  <span>{formatRupees(p.total_amount)}</span>
                  {p.advance_requested && <span className="text-muted-foreground">advance asked {formatRupees(p.advance_requested)}</span>}
                  {Number(p.received_here) > 0 && <span>received {formatRupees(p.received_here)}</span>}
                  {p.status === "cancelled" && <span className="text-destructive">Cancelled</span>}
                </li>
              ))}
            </ul>
            {received !== undefined && Number(received) > 0 && (
              <p className="mt-1 text-xs text-muted-foreground">Received on this order form so far: {formatRupees(received)} of {formatRupees(total)}</p>
            )}
          </>
        )}
      {creating && <CreateProformaDialog orderId={orderId} orderDate={orderDate} total={total} onClose={() => setCreating(false)} />}
    </section>
  );
}

function CreateProformaDialog({ orderId, orderDate, total, onClose }: { orderId: string; orderDate: string; total: string; onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [date, setDate] = useState(localToday());
  const [validUntil, setValidUntil] = useState("");
  const [advance, setAdvance] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const problem = (() => {
    if (!date) return "Enter the proforma date.";
    if (date < orderDate) return `The proforma date can't be before the order form's date (${formatDate(orderDate)}).`;
    if (date > localToday()) return "The proforma date can't be in the future.";
    if (validUntil && validUntil < date) return "Valid until can't be before the proforma date.";
    if (advance !== "" && !(Number(advance) > 0)) return "Enter the advance asked as an amount above 0, or leave it blank.";
    if (advance !== "" && Number(advance) > Number(total)) return `The advance asked can't be more than the order form's total (${formatRupees(total)}).`;
    return "";
  })();
  const mut = useMutation({
    mutationFn: () => api.post(`/sales/orders/${orderId}/proformas`, {
      proforma_date: date, valid_until: validUntil || null,
      advance_requested: advance === "" ? null : Number(advance), notes: notes.trim() || null,
    }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["proformas"] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/proformas/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The proforma could not be made.")),
  });
  const pct = (p: number) => (Math.round(Number(total) * p) / 100).toFixed(2);
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-lg">
      <form aria-label="Create proforma" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">Create proforma</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-3">
          <p className="text-xs text-muted-foreground">At the order form&apos;s total of {formatRupees(total)}. It prints with your bank details and &quot;not a tax invoice&quot;.</p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Proforma date *</label>
              <DatePicker value={date} onChange={setDate} required />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Valid until</label>
              <DatePicker value={validUntil} onChange={setValidUntil} />
            </div>
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pf-adv">Advance asked (₹)</label>
            <input id="pf-adv" type="number" min="0" step="0.01" value={advance} onChange={(e) => setAdvance(e.target.value)} className={input} />
            <div className="mt-1 flex gap-1.5" aria-label="Advance shortcuts">
              {[25, 50, 100].map((p) => (
                <button key={p} type="button" onClick={() => setAdvance(pct(p))}
                  className="rounded border border-input px-2 py-0.5 text-[11px] hover:bg-muted">{p}%</button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pf-notes">Notes</label>
            <textarea id="pf-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000} className={`${input} resize-none`} />
          </div>
          {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded text-white text-sm disabled:opacity-60" style={{ background: ACCENT }}>
            {mut.isPending ? "Making…" : "Create proforma"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

interface Account { id: string; name: string; kind: string; is_default: boolean; is_active: boolean; bank_name: string | null }

/** Money received against a proforma: a receipt on its order form. */
export function RecordAdvanceDialog({ pf, onClose }: { pf: Proforma; onClose: () => void }) {
  const qc = useQueryClient();
  const room = Math.max(Number(pf.total_amount) - Number(pf.received_on_order), 0);
  const suggested = pf.advance_requested ? Math.min(Math.max(Number(pf.advance_requested) - Number(pf.received_here), 0), room) : 0;
  const [date, setDate] = useState(localToday());
  const [amount, setAmount] = useState(suggested > 0 ? suggested.toFixed(2) : "");
  const [mode, setMode] = useState("neft");
  const [accountId, setAccountId] = useState("");
  const [reference, setReference] = useState("");
  const [error, setError] = useState("");
  const { data: accounts } = useQuery({
    queryKey: ["bank-accounts"],
    queryFn: async () => (await api.get("/admin/bank-accounts")).data.data as Account[],
  });
  const fits = useMemo(() => (accounts ?? []).filter((a) => a.is_active && (a.kind === "cash") === (mode === "cash")), [accounts, mode]);
  const chosen = fits.some((a) => a.id === accountId) ? accountId : (fits.find((a) => a.is_default) ?? fits[0])?.id ?? "";
  const problem = (() => {
    if (!date) return "Enter the date the money came in.";
    if (date < pf.proforma_date) return `The date can't be before the proforma (${formatDate(pf.proforma_date)}).`;
    if (date > localToday()) return "The date can't be in the future.";
    if (!(Number(amount) > 0)) return "Enter the amount received.";
    if (Number(amount) > room + 0.001) return `At most ${formatRupees(room)} more can be taken on this order form.`;
    return "";
  })();
  const mut = useMutation({
    mutationFn: () => api.post(`/sales/proformas/${pf.id}/advance`, {
      payment_date: date, amount: Number(amount), payment_mode: mode,
      reference: reference.trim() || null, bank_account_id: chosen || null,
    }),
    onSuccess: () => {
      for (const k of ["proforma", "proformas", "invoices", "invoice", "payments"]) qc.invalidateQueries({ queryKey: [k] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "The receipt could not be saved.")),
  });
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-lg">
      <form aria-label="Record advance" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">Record advance · {pf.proforma_number}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-3">
          <p className="text-xs text-muted-foreground">
            Received on the order form so far {formatRupees(pf.received_on_order)} of {formatRupees(pf.total_amount)}.
            It settles the order form&apos;s open invoices first; the rest is taken by its next invoice.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Date *</label>
              <DatePicker value={date} onChange={setDate} required />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground" htmlFor="adv-amt">Amount (₹) *</label>
              <input id="adv-amt" type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} className={input} />
            </div>
            <div aria-label="Mode">
              <label className="text-xs font-medium text-muted-foreground">Mode *</label>
              <SearchableSelect value={mode} onChange={(v) => setMode(v || "neft")} options={MODE_OPTIONS} accent={ACCENT} clearable={false} />
            </div>
            <div aria-label="Account">
              <label className="text-xs font-medium text-muted-foreground">{mode === "cash" ? "Cash account" : "Bank account"}</label>
              <SearchableSelect value={chosen} onChange={setAccountId} accent={ACCENT} clearable={false}
                placeholder={fits.length ? "Choose…" : "None set up"}
                options={fits.map((a) => ({ value: a.id, label: a.name, meta: a.bank_name ?? (a.kind === "cash" ? "cash" : "") }))} />
            </div>
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="adv-ref">{mode === "cheque" ? "Cheque no." : "Reference (UTR / txn id)"}</label>
            <input id="adv-ref" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={100} className={input} />
          </div>
          {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded text-white text-sm disabled:opacity-60" style={{ background: ACCENT }}>
            {mut.isPending ? "Saving…" : "Save receipt"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export function CancelProformaDialog({ pf, onClose }: { pf: Proforma; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: () => api.post(`/sales/proformas/${pf.id}/cancel`, { reason: reason.trim() }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["proforma"] }); qc.invalidateQueries({ queryKey: ["proformas"] }); onClose(); },
    onError: (e: unknown) => setError(parseApiError(e, "The proforma could not be cancelled.")),
  });
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-md">
      <form aria-label="Cancel proforma" onSubmit={(e) => { e.preventDefault(); setError(""); if (reason.trim()) mut.mutate(); }}>
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">Cancel {pf.proforma_number}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-3">
          {Number(pf.received_here) > 0 && (
            <p className="text-xs text-muted-foreground">{formatRupees(pf.received_here)} received against it stays on the order form.</p>
          )}
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pf-why">Reason *</label>
            <input id="pf-why" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} className={input}
              placeholder="e.g. Prices changed, re-issued" />
          </div>
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Keep it</button>
          <button type="submit" disabled={mut.isPending || !reason.trim()}
            className="px-4 py-1.5 rounded bg-destructive text-white text-sm disabled:opacity-60">
            {mut.isPending ? "Cancelling…" : "Cancel proforma"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}
