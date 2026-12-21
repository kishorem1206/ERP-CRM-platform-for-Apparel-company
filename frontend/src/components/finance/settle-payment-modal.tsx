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

/** One open line of a party: the opening balance, or a bill (invoice / GRN). */
export interface BillRow {
  kind: "bill" | "opening";
  id: string | null;
  number: string;
  bill_date: string | null;
  due_date: string | null;
  reference: string | null;
  amount: string;
  credited: string;
  paid: string;
  balance: string;
  overdue_days: number;
}
export interface BillToBill {
  party_id: string; party_name: string; opening_balance: string; rows: BillRow[];
  outstanding: string; advances: string; credits: string;
}
export interface Account { id: string; name: string; kind: string; is_default: boolean; is_active: boolean }
export type Kind = "receipt" | "vendor";

export const MONEY_CONFIG = {
  receipt: {
    title: "Bill to Bill · New Receipt", party: "Customer", partyPlaceholder: "Select customer…", doc: "Invoice",
    amountLabel: "Amount received", dateLabel: "Received on", accountLabel: "Received into",
    credited: "Credit notes", paidLabel: "Received", discount: "Credit / Dis", discountNote: "credit note",
    save: "Save Receipt", partyMissing: "Choose the customer who paid.",
    noDocs: "Nothing is owed by this customer. The whole amount is kept as an advance.",
    accent: "#8174F5", endpoint: "/finance/payments", lines: "/finance/bill-to-bill/", preview: "/finance/payments/fifo-preview",
    detail: "/finance/payments/", ageing: "/finance/receivables", listKey: "finance-payments",
  },
  vendor: {
    title: "Voucher · New Vendor Payment", party: "Vendor", partyPlaceholder: "Select vendor…", doc: "GRN",
    amountLabel: "Amount paid", dateLabel: "Paid on", accountLabel: "Paid from",
    credited: "Debit notes", paidLabel: "Paid", discount: "Discount", discountNote: "debit note",
    save: "Save Payment", partyMissing: "Choose the vendor you paid.",
    noDocs: "Nothing is owed to this vendor. The whole amount is kept as an advance.",
    accent: "#0F78FF", endpoint: "/finance/vendor-payments", lines: "/finance/voucher/", preview: "/finance/vendor-payments/fifo-preview",
    detail: "/finance/vendor-payments/", ageing: "/finance/payables", listKey: "finance-vendor-payments",
  },
} as const;

/** Every query the money pages read, to refresh after money moves. */
export const MONEY_KEYS = ["finance-payments", "finance-vendor-payments", "money", "invoices", "invoice", "doc-invoice",
  "purchase-entries", "grn", "finance-credit-notes", "finance-debit-notes", "finance-open-invoices", "finance-open-bills"];

const n = (v: unknown) => Number(v ?? 0) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;
const keyOf = (r: BillRow) => r.id ?? "opening";

/** Bill to Bill (receipt) or Voucher (vendor payment): money in or out,
 *  spread over the party's opening balance and open bills oldest first.
 *  Every line can be changed; a discount closes a bill with a credit or
 *  debit note; what isn't applied stays as an advance. */
export function SettlePaymentModal({ kind, onClose, partyId: initialParty = "" }: { kind: Kind; onClose: () => void; partyId?: string }) {
  const cfg = MONEY_CONFIG[kind];
  const qc = useQueryClient();
  const router = useRouter();
  const [partyId, setPartyId] = useState(initialParty);
  const [paymentDate, setPaymentDate] = useState(localToday());
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState("neft");
  const [accountId, setAccountId] = useState<string | null>(null);   // null: the default for the mode
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [toPay, setToPay] = useState<Record<string, string>>({});
  const [disc, setDisc] = useState<Record<string, string>>({});
  const [remark, setRemark] = useState<Record<string, string>>({});
  const [manual, setManual] = useState(false);
  const [error, setError] = useState("");

  const { data: parties } = useQuery({
    queryKey: kind === "receipt" ? ["customers-list", "all"] : ["vendors-list", "all"],
    queryFn: async () => kind === "receipt"
      ? (await fetchAll<{ id: string; legal_name: string }>("/sales/customers")).map((c) => ({ id: c.id, name: c.legal_name }))
      : (await fetchAll<{ id: string; name: string }>("/purchase/vendors")).map((v) => ({ id: v.id, name: v.name })),
    retry: false,
  });
  const { data: ageing } = useQuery({
    queryKey: ["money", cfg.ageing],
    queryFn: async () => (await api.get(cfg.ageing)).data.data as { party_id: string; party_name: string; outstanding: string }[],
  });
  const { data: accounts } = useQuery({
    queryKey: ["bank-accounts"],
    queryFn: async () => (await api.get("/admin/bank-accounts")).data.data as Account[],
  });
  const { data: b2b, isLoading: linesLoading } = useQuery({
    queryKey: ["money", cfg.lines, partyId],
    queryFn: async () => (await api.get(`${cfg.lines}${partyId}`)).data.data as BillToBill,
    enabled: !!partyId,
  });

  const partyOptions = useMemo(() => {
    const owed = new Map((ageing ?? []).map((a) => [a.party_id, n(a.outstanding)]));
    const names = new Map<string, string>();
    for (const p of parties ?? []) names.set(p.id, p.name);
    for (const a of ageing ?? []) if (!names.has(a.party_id)) names.set(a.party_id, a.party_name);
    return Array.from(names, ([value, label]) => ({
      value, label, meta: owed.get(value) ? `${formatRupees(owed.get(value))} ${kind === "receipt" ? "due" : "owed"}` : undefined,
    })).sort((a, b) => a.label.localeCompare(b.label));
  }, [parties, ageing, kind]);

  const fits = useMemo(() => (accounts ?? []).filter((a) => a.is_active && (a.kind === "cash") === (mode === "cash")), [accounts, mode]);
  const account = accountId === null
    ? ((fits.find((a) => a.is_default) ?? fits[0])?.id ?? "")
    : (fits.some((a) => a.id === accountId) ? accountId : "");

  const rows = useMemo(() => b2b?.rows ?? [], [b2b]);
  const amt = n(amount);
  const afterDate = (r: BillRow) => r.kind === "bill" && !!r.bill_date && !!paymentDate && r.bill_date > paymentDate;

  // Until a line is changed by hand, the server spreads the amount oldest first.
  useEffect(() => {
    if (manual || !partyId || !paymentDate) return;
    if (!(amt > 0)) { setToPay({}); return; }
    const t = setTimeout(async () => {
      try {
        const res = await api.post(cfg.preview, { party_id: partyId, amount: amt, payment_date: paymentDate });
        const lines = res.data.data.lines as { id: string | null; take: string }[];
        setToPay(Object.fromEntries(lines.filter((l) => n(l.take) > 0).map((l) => [l.id ?? "opening", String(n(l.take))])));
      } catch { /* the grid stays as it is; Save shows any problem */ }
    }, 250);
    return () => clearTimeout(t);
  }, [amt, partyId, paymentDate, manual, cfg.preview, b2b]);

  const paidTotal = r2(rows.reduce((t, r) => t + n(toPay[keyOf(r)]), 0));
  const discTotal = r2(rows.reduce((t, r) => t + n(disc[keyOf(r)]), 0));
  const advance = r2(amt - paidTotal);

  const problem = (() => {
    if (!partyId) return cfg.partyMissing;
    if (!paymentDate) return "Enter the payment date.";
    if (!(amt > 0)) return `Enter the ${cfg.amountLabel.toLowerCase()}.`;
    for (const r of rows) {
      const p = n(toPay[keyOf(r)]), d = n(disc[keyOf(r)]);
      if (p < 0 || d < 0) return `${r.number}: enter 0 or more.`;
      if (p + d > n(r.balance) + 0.001) return `${r.number} has only ${formatRupees(r.balance)} left, but ${formatRupees(p + d)} was applied.`;
      if ((p > 0 || d > 0) && afterDate(r)) return `${cfg.doc} ${r.number} is dated after this payment, so it can't be settled by it.`;
    }
    if (paidTotal > amt + 0.001) return `${formatRupees(paidTotal)} is applied, more than the ${formatRupees(amt)} ${kind === "receipt" ? "received" : "paid"}.`;
    return "";
  })();

  const mut = useMutation({
    mutationFn: () => {
      const extra = rows.filter((r) => remark[keyOf(r)]?.trim()).map((r) => `${r.number}: ${remark[keyOf(r)].trim()}`);
      return api.post(cfg.endpoint, {
        ...(kind === "receipt" ? { customer_id: partyId } : { vendor_id: partyId }),
        payment_date: paymentDate,
        amount: amt,
        payment_mode: mode,
        reference: reference.trim() || null,
        bank_account_id: account || null,
        notes: [notes.trim(), ...extra].filter(Boolean).join("\n") || null,
        allocations: rows.filter((r) => n(toPay[keyOf(r)]) > 0 || n(disc[keyOf(r)]) > 0).map((r) => r.kind === "opening"
          ? { kind: "opening", allocated_amount: n(toPay[keyOf(r)]) }
          : { kind: "bill", ...(kind === "receipt" ? { invoice_id: r.id } : { purchase_entry_id: r.id }),
              allocated_amount: n(toPay[keyOf(r)]), discount_amount: n(disc[keyOf(r)]) }),
      });
    },
    onSuccess: (res) => {
      for (const key of MONEY_KEYS) qc.invalidateQueries({ queryKey: [key] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`${cfg.detail}${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The payment could not be saved.")),
  });

  const inputCls = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
  const cellInput = (bad: boolean) =>
    `w-full rounded border bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-40 ${bad ? "border-destructive" : "border-input"}`;

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-6xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">{cfg.title}</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form aria-label={cfg.title} className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="col-span-2" aria-label={cfg.party}>
            <label className="text-xs font-medium text-muted-foreground">{cfg.party} *</label>
            <SearchableSelect
              value={partyId}
              onChange={(v) => { setPartyId(v); setManual(false); setDisc({}); setRemark({}); setError(""); }}
              placeholder={cfg.partyPlaceholder}
              accent={cfg.accent}
              options={partyOptions}
              clearable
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
          <div aria-label="Mode">
            <label className="text-xs font-medium text-muted-foreground">Mode</label>
            <SearchableSelect value={mode} onChange={(v) => setMode(v || "neft")} options={PAYMENT_MODES} accent={cfg.accent} clearable={false} />
          </div>
          <div aria-label={cfg.accountLabel}>
            <label className="text-xs font-medium text-muted-foreground">{cfg.accountLabel}</label>
            <SearchableSelect
              value={account}
              onChange={(v) => setAccountId(v)}
              options={fits.map((a) => ({ value: a.id, label: a.name, meta: a.kind === "cash" ? "Cash" : "Bank" }))}
              placeholder={fits.length ? "Select account…" : mode === "cash" ? "No cash account" : "No bank account"}
              accent={cfg.accent}
              clearable
            />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-ref">Reference (UTR / cheque no.)</label>
            <input id="pm-ref" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={100} className={inputCls} />
          </div>
        </div>

        {partyId && (
          <div>
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">
                Pending bills, oldest first{b2b ? ` · outstanding ${formatRupees(b2b.outstanding)}` : ""}
                {b2b && n(b2b.advances) > 0 ? ` · earlier advances ${formatRupees(b2b.advances)}` : ""}
              </span>
              {manual && (
                <button type="button" className="text-xs text-primary hover:underline" onClick={() => { setManual(false); setDisc({}); }}>
                  Auto-fill oldest first
                </button>
              )}
            </div>
            {linesLoading ? (
              <p className="text-xs text-muted-foreground mt-2">Loading bills…</p>
            ) : rows.length === 0 ? (
              <p className="text-xs text-muted-foreground mt-2">{cfg.noDocs}</p>
            ) : (
              <div className="border rounded mt-2 overflow-x-auto">
                <table className="w-full text-xs" aria-label="Pending bills">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Bill No.</th>
                      <th className="text-left px-2 py-1.5 font-medium">Date</th>
                      <th className="text-left px-2 py-1.5 font-medium">Due</th>
                      <th className="text-right px-2 py-1.5 font-medium">Amount</th>
                      <th className="text-right px-2 py-1.5 font-medium">{cfg.credited}</th>
                      <th className="text-right px-2 py-1.5 font-medium">{cfg.paidLabel}</th>
                      <th className="text-right px-2 py-1.5 font-medium">Balance</th>
                      <th className="text-right px-2 py-1.5 font-medium w-28">To pay</th>
                      <th className="text-right px-2 py-1.5 font-medium w-24">{cfg.discount}</th>
                      <th className="text-right px-2 py-1.5 font-medium">Current balance</th>
                      <th className="text-left px-2 py-1.5 font-medium w-36">Remark</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const k = keyOf(r);
                      const p = toPay[k] ?? "", d = disc[k] ?? "";
                      const bad = n(p) + n(d) > n(r.balance) + 0.001 || n(p) < 0 || n(d) < 0;
                      const late = afterDate(r);
                      const left = r2(n(r.balance) - n(p) - n(d));
                      return (
                        <tr key={k} className="border-t">
                          <td className="px-2 py-1 font-medium">
                            {r.number}
                            {r.reference && <span className="block text-[10px] text-muted-foreground">Bill {r.reference}</span>}
                          </td>
                          <td className="px-2 py-1">{r.bill_date ? formatDate(r.bill_date) : "—"}</td>
                          <td className="px-2 py-1">
                            {r.due_date ? formatDate(r.due_date) : "—"}
                            {r.overdue_days > 0 && <span className="block text-[10px] text-destructive">{r.overdue_days} days overdue</span>}
                          </td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(r.amount)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{n(r.credited) ? formatRupees(r.credited) : "—"}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{n(r.paid) ? formatRupees(r.paid) : "—"}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(r.balance)}</td>
                          <td className="px-2 py-1">
                            <input type="number" min="0" step="0.01" value={p} disabled={late}
                              title={late ? "Dated after this payment" : undefined}
                              aria-label={`To pay on ${r.number}`} aria-invalid={bad || undefined}
                              onChange={(e) => { setManual(true); setToPay((m) => ({ ...m, [k]: e.target.value })); }}
                              className={cellInput(bad)} />
                          </td>
                          <td className="px-2 py-1">
                            {r.kind === "opening" ? <span className="block text-right text-muted-foreground">—</span> : (
                              <input type="number" min="0" step="0.01" value={d} disabled={late}
                                aria-label={`${cfg.discount} on ${r.number}`} aria-invalid={bad || undefined}
                                onChange={(e) => { setManual(true); setDisc((m) => ({ ...m, [k]: e.target.value })); }}
                                className={cellInput(bad)} />
                            )}
                          </td>
                          <td className={`px-2 py-1 text-right tabular-nums ${left < 0 ? "text-destructive" : ""}`}>{formatRupees(left)}</td>
                          <td className="px-2 py-1">
                            <input value={remark[k] ?? ""} maxLength={200} aria-label={`Remark on ${r.number}`}
                              onChange={(e) => setRemark((m) => ({ ...m, [k]: e.target.value }))}
                              className="w-full rounded border border-input bg-background px-1.5 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-ring" />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="mt-2 flex justify-end flex-wrap gap-6 text-xs" role="status" aria-label="Totals">
              <span><span className="text-muted-foreground">Applied:</span> {formatRupees(paidTotal)}</span>
              {discTotal > 0 && <span><span className="text-muted-foreground">{cfg.discount} ({cfg.discountNote}):</span> {formatRupees(discTotal)}</span>}
              <span><span className="text-muted-foreground">Advance (not applied):</span> {formatRupees(Math.max(advance, 0))}</span>
            </div>
          </div>
        )}

        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="pm-notes">Notes</label>
          <textarea id="pm-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={4000}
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
