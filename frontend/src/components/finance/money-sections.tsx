"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";
import {
  BillToBill, MODE_LABEL, MONEY_CONFIG, MONEY_KEYS, SettlePaymentModal,
} from "@/components/finance/settle-payment-modal";

const n = (v: unknown) => Number(v ?? 0) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;

function Card({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="bg-card border border-border rounded-2xl p-5">
      <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{label}</p>
      <p className="text-xl font-bold tracking-tight tabular-nums mt-1" style={tone ? { color: tone } : undefined}>{value}</p>
      {note && <p className="text-xs text-muted-foreground mt-1">{note}</p>}
    </div>
  );
}

// ── Receivables / Payables ─────────────────────────────────────────────────────

type AgeingRow = {
  party_id: string; party_name: string; opening: string; bills: number;
  not_due: string; d1_30: string; d31_60: string; d61_90: string; d90_plus: string;
  outstanding: string; advances: string; credits: string; net: string; due_today: string;
};
type AgeingView = { [K in keyof AgeingRow]: AgeingRow[K] } & { overdue: number; out: number; netv: number };

/** What each customer owes us (receivables) or we owe each vendor (payables), by age. */
export function AgeingSection({ side }: { side: "receivables" | "payables" }) {
  const kind = side === "receivables" ? "receipt" : "vendor";
  const [search, setSearch] = useState("");
  const [settle, setSettle] = useState<string | null>(null);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["money", `/finance/${side}`],
    queryFn: async () => (await api.get(`/finance/${side}`)).data.data as AgeingRow[],
  });
  const rows = useMemo<AgeingView[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .map((r) => ({ ...r, overdue: n(r.d1_30) + n(r.d31_60) + n(r.d61_90) + n(r.d90_plus), out: n(r.outstanding), netv: n(r.net) }))
      .filter((r) => !s || r.party_name.toLowerCase().includes(s));
  }, [data, search]);
  const sum = (k: keyof AgeingRow) => (data ?? []).reduce((t, r) => t + n(r[k]), 0);
  const overdue = sum("d1_30") + sum("d31_60") + sum("d61_90") + sum("d90_plus");
  const party = side === "receivables" ? "Customer" : "Vendor";
  const amt = (v: string) => (n(v) ? formatRupees(v) : <span className="text-muted-foreground">—</span>);
  const columns: Column<AgeingView>[] = [
    { key: "party_name", header: party, sortable: true },
    { key: "opening", header: "Opening", className: "text-right", render: (r) => amt(r.opening) },
    { key: "not_due", header: "Not due", className: "text-right", render: (r) => amt(r.not_due) },
    { key: "d1_30", header: "1–30 days", className: "text-right", render: (r) => amt(r.d1_30) },
    { key: "d31_60", header: "31–60", className: "text-right", render: (r) => amt(r.d31_60) },
    { key: "d61_90", header: "61–90", className: "text-right", render: (r) => amt(r.d61_90) },
    { key: "d90_plus", header: "90+", className: "text-right", render: (r) => n(r.d90_plus) ? <span className="text-destructive font-medium">{formatRupees(r.d90_plus)}</span> : amt(r.d90_plus) },
    { key: "out", header: "Outstanding", sortable: true, className: "text-right", render: (r) => <span className="font-semibold">{formatRupees(r.out)}</span> },
    { key: "advances", header: "Advances", className: "text-right", render: (r) => amt(r.advances) },
    { key: "credits", header: side === "receivables" ? "Credit notes" : "Debit notes", className: "text-right", render: (r) => amt(r.credits) },
    { key: "netv", header: "Net", sortable: true, className: "text-right", render: (r) => formatRupees(r.netv) },
    {
      key: "act", header: "",
      render: (r) => r.out > 0 ? (
        <Can perm="finance.create">
          <button type="button" onClick={(e) => { e.stopPropagation(); setSettle(r.party_id); }}
            className="text-xs font-semibold text-primary hover:underline" aria-label={`${side === "receivables" ? "Receive from" : "Pay"} ${r.party_name}`}>
            {side === "receivables" ? "Receive" : "Pay"}
          </button>
        </Can>
      ) : null,
    },
  ];
  return (
    <div className="space-y-4">
      {settle && <SettlePaymentModal kind={kind} partyId={settle} onClose={() => setSettle(null)} />}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Card label={side === "receivables" ? "To collect" : "To pay"} value={formatRupees(sum("outstanding"))}
          note={`${(data ?? []).filter((r) => n(r.outstanding) > 0).length} ${side === "receivables" ? "customers" : "vendors"}`} />
        <Card label="Overdue" value={formatRupees(overdue)} tone={overdue > 0 ? "#B42318" : undefined} note="Past the due date" />
        <Card label="Due today" value={formatRupees(sum("due_today"))} />
        <Card label={side === "receivables" ? "Advances received" : "Advances paid"} value={formatRupees(sum("advances"))} note="Not yet applied to a bill" />
      </div>
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{side.toUpperCase()}</p>
            <p className="text-sm font-medium mt-0.5">Outstanding by age, oldest bills first in Bill to Bill</p>
          </div>
          <input type="search" placeholder={`Search ${party.toLowerCase()}`} aria-label={`Search ${side}`} value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        <div className="p-6">
          <DataTable columns={columns} data={rows} loading={isLoading} rowKey={(r) => r.party_id}
            emptyMessage={search.trim() ? `No ${party.toLowerCase()} matches "${search.trim()}".` : side === "receivables" ? "No customer owes anything." : "Nothing is owed to any vendor."}
            error={isError ? parseApiError(error, `The ${side} could not be loaded.`) : null} onRetry={() => refetch()} />
        </div>
      </div>
    </div>
  );
}

// ── Advances ───────────────────────────────────────────────────────────────────

type Advance = {
  id: string; number: string; party_id: string; party_name: string | null; payment_date: string;
  amount: string; applied: string; unapplied: string; payment_mode: string; reference: string | null;
  order_number: string | null; proforma_number: string | null;
};
type AdvanceView = { [K in keyof Advance]: Advance[K] } & { left: number };

/** Receipts (or vendor payments) with money not yet applied to a bill, and applying it. */
export function AdvancesSection() {
  const [side, setSide] = useState<"customer" | "vendor">("customer");
  const [applying, setApplying] = useState<Advance | null>(null);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["money", "advances", side],
    queryFn: async () => (await api.get("/finance/advances", { params: { side } })).data.data as Advance[],
  });
  const rows = useMemo<AdvanceView[]>(() => (data ?? []).map((a) => ({ ...a, left: n(a.unapplied) })), [data]);
  const detail = side === "customer" ? "/finance/payments/" : "/finance/vendor-payments/";
  const columns: Column<AdvanceView>[] = [
    { key: "number", header: side === "customer" ? "Receipt No." : "Payment No.", sortable: true,
      render: (a) => <Link href={`${detail}${a.id}`} className="text-primary hover:underline">{a.number}</Link> },
    { key: "party_name", header: side === "customer" ? "Customer" : "Vendor", sortable: true, render: (a) => a.party_name || "—" },
    { key: "payment_date", header: "Date", sortable: true, render: (a) => formatDate(a.payment_date) },
    { key: "payment_mode", header: "Mode", render: (a) => MODE_LABEL[a.payment_mode] ?? a.payment_mode },
    ...(side === "customer" ? [{ key: "order_number", header: "Order form / proforma",
      render: (a: AdvanceView) => [a.order_number, a.proforma_number].filter(Boolean).join(" · ") || "—" }] : []),
    { key: "amount", header: "Amount", className: "text-right", render: (a) => formatRupees(a.amount) },
    { key: "applied", header: "Applied", className: "text-right", render: (a) => formatRupees(a.applied) },
    { key: "left", header: "Not applied", sortable: true, className: "text-right", render: (a) => <span className="font-semibold text-[#0049A7]">{formatRupees(a.left)}</span> },
    { key: "act", header: "", render: (a) => (
      <Can perm="finance.create">
        <button type="button" className="text-xs font-semibold text-primary hover:underline" aria-label={`Apply ${a.number}`}
          onClick={(e) => { e.stopPropagation(); setApplying(a); }}>Apply</button>
      </Can>
    ) },
  ];
  const total = rows.reduce((t, a) => t + a.left, 0);
  return (
    <div className="space-y-4">
      {applying && <ApplyAdvanceDialog side={side} adv={applying} onClose={() => setApplying(null)} />}
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit" role="radiogroup" aria-label="Advances of">
        {(["customer", "vendor"] as const).map((s) => (
          <button key={s} type="button" role="radio" aria-checked={side === s} onClick={() => setSide(s)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${side === s ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
            {s === "customer" ? "Received from customers" : "Paid to vendors"}
          </button>
        ))}
      </div>
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="px-6 py-4 border-b border-border">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ADVANCES</p>
          <p className="text-sm font-medium mt-0.5">{rows.length} with {formatRupees(total)} not applied</p>
        </div>
        <div className="p-6">
          <DataTable columns={columns} data={rows} loading={isLoading} rowKey={(a) => a.id}
            emptyMessage={side === "customer" ? "No receipt has money waiting to be applied." : "No vendor payment has money waiting to be applied."}
            error={isError ? parseApiError(error, "The advances could not be loaded.") : null} onRetry={() => refetch()} />
        </div>
      </div>
    </div>
  );
}

/** Apply what's left of a receipt / vendor payment to the party's bills, oldest first. */
export function ApplyAdvanceDialog({ side, adv, onClose }: { side: "customer" | "vendor"; adv: Advance; onClose: () => void }) {
  const cfg = MONEY_CONFIG[side === "customer" ? "receipt" : "vendor"];
  const qc = useQueryClient();
  const [take, setTake] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const left = n(adv.unapplied);
  const { data: b2b, isLoading } = useQuery({
    queryKey: ["money", cfg.lines, adv.party_id],
    queryFn: async () => (await api.get(`${cfg.lines}${adv.party_id}`)).data.data as BillToBill,
  });
  const bills = useMemo(() => (b2b?.rows ?? []).filter((r) => r.kind === "bill" && r.id), [b2b]);
  useEffect(() => {
    let rest = left;
    const out: Record<string, string> = {};
    for (const b of bills) {
      if (rest <= 0) break;
      const t = r2(Math.min(rest, n(b.balance)));
      if (t > 0) { out[b.id!] = String(t); rest = r2(rest - t); }
    }
    setTake(out);
  }, [bills, left]);
  const total = r2(bills.reduce((t, b) => t + n(take[b.id!]), 0));
  const problem = (() => {
    for (const b of bills) {
      const v = n(take[b.id!]);
      if (v < 0) return `${b.number}: enter 0 or more.`;
      if (v > n(b.balance) + 0.001) return `${b.number} has only ${formatRupees(b.balance)} left.`;
    }
    if (!(total > 0)) return "Enter what to apply to at least one bill.";
    if (total > left + 0.001) return `Only ${formatRupees(left)} is left to apply.`;
    return "";
  })();
  const mut = useMutation({
    mutationFn: () => api.post(`${cfg.endpoint}/${adv.id}/apply`, {
      lines: bills.filter((b) => n(take[b.id!]) > 0).map((b) => ({ bill_id: b.id, amount: n(take[b.id!]) })),
    }),
    onSuccess: () => { for (const k of MONEY_KEYS) qc.invalidateQueries({ queryKey: [k] }); onClose(); },
    onError: (e: unknown) => setError(parseApiError(e, "It could not be applied.")),
  });
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-3xl">
      <form aria-label="Apply advance" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">Apply {adv.number} · {adv.party_name}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-3">
          <p className="text-xs text-muted-foreground">{formatRupees(left)} of {formatRupees(adv.amount)} is not applied yet. It is spread over the oldest bills first; change any line.</p>
          {isLoading ? <p className="text-xs text-muted-foreground">Loading bills…</p> : bills.length === 0 ? (
            <p className="text-xs text-muted-foreground">There are no open bills to apply it to.</p>
          ) : (
            <table className="w-full text-xs border rounded" aria-label="Open bills">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left px-2 py-1.5 font-medium">Bill No.</th>
                  <th className="text-left px-2 py-1.5 font-medium">Date</th>
                  <th className="text-right px-2 py-1.5 font-medium">Balance</th>
                  <th className="text-right px-2 py-1.5 font-medium w-32">Apply</th>
                </tr>
              </thead>
              <tbody>
                {bills.map((b) => {
                  const v = take[b.id!] ?? "";
                  const bad = n(v) > n(b.balance) + 0.001 || n(v) < 0;
                  return (
                    <tr key={b.id} className="border-t">
                      <td className="px-2 py-1 font-medium">{b.number}</td>
                      <td className="px-2 py-1">{b.bill_date ? formatDate(b.bill_date) : "—"}</td>
                      <td className="px-2 py-1 text-right tabular-nums">{formatRupees(b.balance)}</td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="0.01" value={v} aria-label={`Apply to ${b.number}`} aria-invalid={bad || undefined}
                          onChange={(e) => setTake((m) => ({ ...m, [b.id!]: e.target.value }))}
                          className={`w-full rounded border bg-background px-1.5 py-1 text-xs text-right ${bad ? "border-destructive" : "border-input"}`} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <p className="text-xs text-right"><span className="text-muted-foreground">Applying:</span> {formatRupees(total)}</p>
          {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 px-5 pb-5">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Applying…" : "Apply"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

// ── Cash & bank ────────────────────────────────────────────────────────────────

type CashAccount = { id: string | null; name: string; kind: string; is_active: boolean; money_in: string; money_out: string; balance: string; count: number };
type Txn = { id: string; direction: "in" | "out"; number: string; txn_date: string; party_name: string | null; payment_mode: string; reference: string | null; amount: string; running: string };
type TxnView = { [K in keyof Txn]: Txn[K] } & { inAmt: number; outAmt: number };

/** Each cash and bank account: money in (receipts), out (vendor payments), and its transactions. */
export function CashBankSection() {
  const [picked, setPicked] = useState<string | null | undefined>(undefined);   // undefined: the first account
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const { data: accounts, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["money", "cash-bank"],
    queryFn: async () => (await api.get("/finance/cash-bank")).data.data as CashAccount[],
  });
  const current = picked === undefined ? accounts?.[0] : accounts?.find((a) => a.id === picked);
  const { data: txns, isLoading: txLoading, isError: txIsError, error: txError } = useQuery({
    queryKey: ["money", "cash-bank-txns", current?.id ?? "none", from, to],
    queryFn: async () => (await api.get("/finance/cash-bank/transactions", {
      params: { ...(current?.id ? { account_id: current.id } : {}), ...(from ? { from_date: from } : {}), ...(to ? { to_date: to } : {}) },
    })).data.data as Txn[],
    enabled: !!current,
  });
  const rows = useMemo<TxnView[]>(() => (txns ?? []).map((t) => ({
    ...t, inAmt: t.direction === "in" ? n(t.amount) : 0, outAmt: t.direction === "out" ? n(t.amount) : 0,
  })), [txns]);
  const columns: Column<TxnView>[] = [
    { key: "txn_date", header: "Date", render: (t) => formatDate(t.txn_date) },
    { key: "number", header: "No.", render: (t) => (
      <Link className="text-primary hover:underline" href={`${t.direction === "in" ? "/finance/payments/" : "/finance/vendor-payments/"}${t.id}`}>{t.number}</Link>) },
    { key: "party_name", header: "Party", render: (t) => t.party_name || "—" },
    { key: "payment_mode", header: "Mode", render: (t) => MODE_LABEL[t.payment_mode] ?? t.payment_mode },
    { key: "reference", header: "Reference", render: (t) => t.reference || "—" },
    { key: "inAmt", header: "In", className: "text-right", render: (t) => t.inAmt ? <span className="text-emerald-700">{formatRupees(t.inAmt)}</span> : "—" },
    { key: "outAmt", header: "Out", className: "text-right", render: (t) => t.outAmt ? <span className="text-destructive">{formatRupees(t.outAmt)}</span> : "—" },
    { key: "running", header: "Balance", className: "text-right", render: (t) => formatRupees(t.running) },
  ];
  if (isError) return <p className="text-sm text-destructive" role="alert">{parseApiError(error, "The accounts could not be loaded.")} <button className="underline" onClick={() => refetch()}>Retry</button></p>;
  return (
    <div className="space-y-4">
      {isLoading ? <p className="text-sm text-muted-foreground">Loading accounts…</p> : (accounts ?? []).length === 0 ? (
        <p className="text-sm text-muted-foreground">No cash or bank accounts yet. Add them in Settings → Company.</p>
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4" role="radiogroup" aria-label="Accounts">
          {(accounts ?? []).map((a) => {
            const on = current && (current.id ?? "none") === (a.id ?? "none");
            return (
              <button key={a.id ?? "none"} type="button" role="radio" aria-checked={!!on} onClick={() => setPicked(a.id)}
                className={`text-left bg-card border rounded-2xl p-5 transition-all ${on ? "border-primary ring-2 ring-primary/20" : "border-border hover:border-primary/30"}`}>
                <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">
                  {a.kind === "cash" ? "Cash" : a.kind === "bank" ? "Bank" : "No account chosen"}{a.is_active ? "" : " · not in use"}
                </p>
                <p className="font-semibold mt-0.5">{a.name}</p>
                <p className="text-xl font-bold tabular-nums mt-1">{formatRupees(a.balance)}</p>
                <p className="text-xs text-muted-foreground mt-1">In {formatRupees(a.money_in)} · Out {formatRupees(a.money_out)}</p>
              </button>
            );
          })}
        </div>
      )}
      {current && (
        <div className="bg-card border border-border rounded-2xl overflow-hidden">
          <div className="flex items-end justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">TRANSACTIONS</p>
              <p className="text-sm font-medium mt-0.5">{current.name}</p>
            </div>
            <div className="flex items-end gap-2">
              <div className="w-40"><label className="text-xs text-muted-foreground">From</label><DatePicker value={from} onChange={setFrom} max={to || undefined} /></div>
              <div className="w-40"><label className="text-xs text-muted-foreground">To</label><DatePicker value={to} onChange={setTo} min={from || undefined} /></div>
              {(from || to) && <button type="button" className="text-xs text-primary hover:underline pb-2" onClick={() => { setFrom(""); setTo(""); }}>Clear dates</button>}
            </div>
          </div>
          <div className="p-6">
            <DataTable columns={columns} data={rows} loading={txLoading} rowKey={(t) => `${t.direction}-${t.id}`}
              emptyMessage="No money in or out of this account in this period."
              error={txIsError ? parseApiError(txError, "The transactions could not be loaded.") : null} />
          </div>
        </div>
      )}
    </div>
  );
}
