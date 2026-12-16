"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { fetchAll, localToday } from "@/components/sales/sales-lines";

export const PAYMENT_MODES = [
  { value: "neft", label: "NEFT" },
  { value: "rtgs", label: "RTGS" },
  { value: "upi", label: "UPI" },
  { value: "cheque", label: "Cheque" },
  { value: "cash", label: "Cash" },
  { value: "other", label: "Other" },
];
export const MODE_LABEL: Record<string, string> = Object.fromEntries(PAYMENT_MODES.map((m) => [m.value, m.label]));

/** An open document a payment can settle: a sales invoice or a GRN. */
interface OpenDoc {
  id: string; number: string; partyId: string; partyName: string | null;
  date: string; extra: string | null; total: number; balance: number;
}

type Kind = "receipt" | "vendor";

const CONFIG = {
  receipt: {
    title: "New Receipt", party: "Customer", partyPlaceholder: "Select customer…", docs: "open invoices", doc: "Invoice",
    extraHeader: "Due", amountLabel: "Amount received", dateLabel: "Received on", bankLabel: "Received into (bank account)",
    save: "Save Receipt", partyMissing: "Choose the customer who paid.", noDocs: "This customer has no open invoices. The whole amount is kept as an advance.",
    accent: "#8174F5", endpoint: "/finance/payments", openPath: "/finance/open-invoices", detail: "/finance/payments/",
    listKey: "finance-payments", openKey: "finance-open-invoices",
  },
  vendor: {
    title: "New Vendor Payment", party: "Vendor", partyPlaceholder: "Select vendor…", docs: "unpaid GRNs", doc: "GRN",
    extraHeader: "Vendor bill", amountLabel: "Amount paid", dateLabel: "Paid on", bankLabel: "Paid from (bank account)",
    save: "Save Payment", partyMissing: "Choose the vendor you paid.", noDocs: "Nothing is owed to this vendor. The whole amount is kept as an advance.",
    accent: "#0F78FF", endpoint: "/finance/vendor-payments", openPath: "/finance/open-bills", detail: "/finance/vendor-payments/",
    listKey: "finance-vendor-payments", openKey: "finance-open-bills",
  },
} as const;

const n = (v: unknown) => Number(v ?? 0) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;

/** Spread an amount over open documents, oldest first. */
function autoApply(amount: number, docs: OpenDoc[]): Record<string, string> {
  let left = amount;
  const out: Record<string, string> = {};
  for (const d of docs) {
    if (left <= 0) break;
    const take = r2(Math.min(left, d.balance));
    if (take > 0) { out[d.id] = String(take); left = r2(left - take); }
  }
  return out;
}

/** Record money received from a customer (receipt) or paid to a vendor, and
 *  apply it to their open invoices / GRNs oldest first; the rest is an advance. */
export function SettlePaymentModal({ kind, onClose }: { kind: Kind; onClose: () => void }) {
  const cfg = CONFIG[kind];
  const qc = useQueryClient();
  const router = useRouter();
  const [partyId, setPartyId] = useState("");
  const [paymentDate, setPaymentDate] = useState(localToday());
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState("neft");
  const [reference, setReference] = useState("");
  const [bank, setBank] = useState("");
  const [notes, setNotes] = useState("");
  const [applied, setApplied] = useState<Record<string, string>>({});
  const [manual, setManual] = useState(false);
  const [error, setError] = useState("");

  // Parties: everyone the user may list, plus anyone with money open.
  const { data: parties } = useQuery({
    queryKey: kind === "receipt" ? ["customers-list", "all"] : ["vendors-list", "all"],
    queryFn: async () => kind === "receipt"
      ? (await fetchAll<{ id: string; legal_name: string }>("/sales/customers")).map((c) => ({ id: c.id, name: c.legal_name }))
      : (await fetchAll<{ id: string; name: string }>("/purchase/vendors")).map((v) => ({ id: v.id, name: v.name })),
    retry: false,
  });
  const { data: allOpen } = useQuery({
    queryKey: [cfg.openKey],
    queryFn: async (): Promise<OpenDoc[]> => {
      const rows = (await api.get(cfg.openPath)).data.data as Record<string, string | null>[];
      return rows.map((r) => kind === "receipt"
        ? { id: r.id!, number: r.invoice_number!, partyId: r.customer_id!, partyName: r.customer_name, date: r.invoice_date!, extra: r.due_date ? formatDate(r.due_date) : null, total: n(r.total_amount), balance: n(r.balance_amount) }
        : { id: r.id!, number: r.entry_number!, partyId: r.vendor_id!, partyName: r.vendor_name, date: r.entry_date!, extra: r.invoice_number, total: n(r.total_amount), balance: n(r.balance_amount) });
    },
  });

  const partyOptions = useMemo(() => {
    const owed = new Map<string, number>();
    for (const d of allOpen ?? []) owed.set(d.partyId, (owed.get(d.partyId) ?? 0) + d.balance);
    const names = new Map<string, string>();
    for (const p of parties ?? []) names.set(p.id, p.name);
    for (const d of allOpen ?? []) if (!names.has(d.partyId)) names.set(d.partyId, d.partyName ?? "—");
    return Array.from(names, ([value, label]) => ({
      value, label, meta: owed.get(value) ? `${formatRupees(owed.get(value))} ${kind === "receipt" ? "due" : "owed"}` : undefined,
    })).sort((a, b) => a.label.localeCompare(b.label));
  }, [parties, allOpen, kind]);

  const open = useMemo(() => (allOpen ?? []).filter((d) => d.partyId === partyId), [allOpen, partyId]);
  const amt = n(amount);

  // Until a line is edited by hand, the amount is applied oldest first.
  useEffect(() => { if (!manual) setApplied(autoApply(amt, open)); }, [amt, open, manual]);

  const appliedTotal = r2(open.reduce((t, d) => t + n(applied[d.id]), 0));
  const advance = r2(amt - appliedTotal);

  const problem = (() => {
    if (!partyId) return cfg.partyMissing;
    if (!paymentDate) return "Enter the payment date.";
    if (!(amt > 0)) return `Enter the ${cfg.amountLabel.toLowerCase()}.`;
    for (const d of open) {
      const v = applied[d.id];
      if (v === undefined || v === "") continue;
      const x = n(v);
      if (x < 0) return `${d.number}: enter 0 or more.`;
      if (x > d.balance) return `${cfg.doc} ${d.number} has only ${formatRupees(d.balance)} left to pay, but ${formatRupees(x)} was applied.`;
      if (x > 0 && d.date > paymentDate) return `${cfg.doc} ${d.number} is dated after this payment, so it can't be settled by it.`;
    }
    if (appliedTotal > amt) return `${formatRupees(appliedTotal)} is applied, more than the ${formatRupees(amt)} ${kind === "receipt" ? "received" : "paid"}.`;
    return "";
  })();

  const mut = useMutation({
    mutationFn: () => api.post(cfg.endpoint, {
      ...(kind === "receipt" ? { customer_id: partyId } : { vendor_id: partyId }),
      payment_date: paymentDate,
      amount: amt,
      payment_mode: mode,
      reference: reference.trim() || null,
      bank_account: bank.trim() || null,
      notes: notes.trim() || null,
      allocations: open.filter((d) => n(applied[d.id]) > 0).map((d) => kind === "receipt"
        ? { invoice_id: d.id, allocated_amount: n(applied[d.id]) }
        : { purchase_entry_id: d.id, allocated_amount: n(applied[d.id]) }),
    }),
    onSuccess: (res) => {
      for (const key of [cfg.listKey, cfg.openKey, "invoices", "doc-invoice", "purchase-entries", "grn"]) qc.invalidateQueries({ queryKey: [key] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`${cfg.detail}${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The payment could not be saved.")),
  });

  const inputCls = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">{cfg.title}</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">{cfg.party} *</label>
            <SearchableSelect
              value={partyId}
              onChange={(v) => { setPartyId(v); setManual(false); setError(""); }}
              placeholder={cfg.partyPlaceholder}
              accent={cfg.accent}
              options={partyOptions}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">{cfg.dateLabel} *</label>
            <DatePicker value={paymentDate} onChange={setPaymentDate} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-amount">{cfg.amountLabel} (₹) *</label>
            <input id="pm-amount" aria-label={cfg.amountLabel} type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)} className={`${inputCls} text-right`} />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Mode</label>
            <SearchableSelect value={mode} onChange={(v) => setMode(v || "neft")} options={PAYMENT_MODES} accent={cfg.accent} clearable={false} />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-ref">Reference (UTR / cheque no.)</label>
            <input id="pm-ref" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={100} className={inputCls} />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-bank">{cfg.bankLabel}</label>
            <input id="pm-bank" value={bank} onChange={(e) => setBank(e.target.value)} maxLength={100} className={inputCls} />
          </div>
        </div>

        {partyId && (
          <div>
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Apply to {cfg.docs} (oldest first)</span>
              {manual && (
                <button type="button" className="text-xs text-primary hover:underline" onClick={() => setManual(false)}>Apply oldest first again</button>
              )}
            </div>
            {open.length === 0 ? (
              <p className="text-xs text-muted-foreground mt-2">{cfg.noDocs}</p>
            ) : (
              <div className="border rounded mt-2">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">{cfg.doc}</th>
                      <th className="text-left px-2 py-1.5 font-medium">Date</th>
                      <th className="text-left px-2 py-1.5 font-medium">{cfg.extraHeader}</th>
                      <th className="text-right px-2 py-1.5 font-medium">Total</th>
                      <th className="text-right px-2 py-1.5 font-medium">Balance</th>
                      <th className="text-right px-2 py-1.5 font-medium w-28">Apply</th>
                    </tr>
                  </thead>
                  <tbody>
                    {open.map((d) => {
                      const v = applied[d.id] ?? "";
                      const over = v !== "" && (n(v) > d.balance || n(v) < 0);
                      return (
                        <tr key={d.id} className="border-t">
                          <td className="px-2 py-1 font-medium">{d.number}</td>
                          <td className="px-2 py-1">{formatDate(d.date)}</td>
                          <td className="px-2 py-1">{d.extra ?? "—"}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(d.total)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(d.balance)}</td>
                          <td className="px-2 py-1">
                            <input type="number" min="0" step="0.01" value={v}
                              aria-label={`Apply to ${d.number}`} aria-invalid={over || undefined}
                              onChange={(e) => { setManual(true); setApplied((m) => ({ ...m, [d.id]: e.target.value })); }}
                              className={`w-full rounded border bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring ${over ? "border-destructive" : "border-input"}`} />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="mt-2 flex justify-end gap-6 text-xs">
              <span><span className="text-muted-foreground">Applied:</span> {formatRupees(appliedTotal)}</span>
              <span><span className="text-muted-foreground">Advance (not applied):</span> {formatRupees(Math.max(advance, 0))}</span>
            </div>
          </div>
        )}

        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-notes">Notes</label>
          <textarea id="pm-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className={`${inputCls} resize-none`} />
        </div>
        {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : cfg.save}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}
