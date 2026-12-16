"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { fetchAll, localToday } from "@/components/sales/sales-lines";
import { Can } from "@/lib/permissions";

const ACCENT = "#0F78FF";

type DebitNote = {
  id: string;
  debit_note_number: string;
  vendor_id: string;
  vendor_name: string | null;
  purchase_entry_id: string | null;
  entry_number: string | null;
  debit_note_date: string;
  reason: string | null;
  total_amount: string;
  status: string;
};
type Row = DebitNote & { total: number };

interface OpenBill {
  id: string; entry_number: string; vendor_id: string; vendor_name: string | null;
  entry_date: string; invoice_number: string | null; total_amount: string; paid_amount: string; balance_amount: string;
}

const n = (v: unknown) => Number(v ?? 0) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;

const columns: Column<Row>[] = [
  { key: "debit_note_number", header: "DN No.", sortable: true },
  { key: "vendor_name", header: "Vendor", sortable: true, render: (row) => row.vendor_name || "—" },
  { key: "debit_note_date", header: "Date", sortable: true, render: (row) => formatDate(row.debit_note_date) },
  {
    key: "entry_number", header: "GRN", sortable: true,
    render: (row) => row.entry_number || <span className="text-muted-foreground">On account</span>,
  },
  { key: "reason", header: "Reason", render: (row) => row.reason || "—" },
  { key: "total", header: "Amount", sortable: true, className: "text-right", render: (row) => <span className="font-medium">{formatRupees(row.total)}</span> },
];

function NewDebitNoteModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [vendorId, setVendorId] = useState("");
  const [entryId, setEntryId] = useState("");
  const [dnDate, setDnDate] = useState(localToday());
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const { data: vendors } = useQuery({
    queryKey: ["vendors-list", "all"],
    queryFn: () => fetchAll<{ id: string; name: string }>("/purchase/vendors"),
    retry: false,
  });
  const { data: allOpen } = useQuery({
    queryKey: ["finance-open-bills"],
    queryFn: async () => (await api.get("/finance/open-bills")).data.data as OpenBill[],
  });
  const vendorOptions = useMemo(() => {
    const names = new Map<string, string>();
    for (const v of vendors ?? []) names.set(v.id, v.name);
    for (const b of allOpen ?? []) if (!names.has(b.vendor_id)) names.set(b.vendor_id, b.vendor_name ?? "—");
    return Array.from(names, ([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label));
  }, [vendors, allOpen]);

  const open = useMemo(() => (allOpen ?? []).filter((b) => b.vendor_id === vendorId), [allOpen, vendorId]);
  const bill = open.find((b) => b.id === entryId) ?? null;
  const billOptions = open.map((b) => ({
    value: b.id, label: b.entry_number,
    meta: `${formatRupees(b.balance_amount)} left · ${formatDate(b.entry_date)}${b.invoice_number ? ` · bill ${b.invoice_number}` : ""}`,
  }));

  const total = r2(n(amount));
  const problem = (() => {
    if (!vendorId) return "Choose the vendor.";
    if (!dnDate) return "Enter the debit note date.";
    if (!reason.trim()) return "Enter the reason (for example, goods returned, short supply or a rate difference).";
    if (!(total > 0)) return "Enter the amount the vendor owes back.";
    if (bill) {
      if (bill.entry_date > dnDate) return `GRN ${bill.entry_number} is dated after this debit note.`;
      if (total > n(bill.balance_amount))
        return `GRN ${bill.entry_number} has only ${formatRupees(bill.balance_amount)} left to pay, so the debit note can't be ${formatRupees(total)}. Leave the GRN out to keep it on the vendor's account.`;
    }
    return "";
  })();

  const mut = useMutation({
    mutationFn: () => api.post("/finance/debit-notes", {
      vendor_id: vendorId,
      purchase_entry_id: entryId || null,
      debit_note_date: dnDate,
      reason: reason.trim(),
      total_amount: total,
      notes: notes.trim() || null,
    }),
    onSuccess: (res) => {
      for (const key of ["finance-debit-notes", "finance-open-bills", "purchase-entries", "doc-grn"]) qc.invalidateQueries({ queryKey: [key] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/finance/debit-notes/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The debit note could not be saved.")),
  });

  const inputCls = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Debit Note</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Vendor *</label>
            <SearchableSelect
              value={vendorId}
              onChange={(v) => { setVendorId(v); setEntryId(""); setError(""); }}
              placeholder="Select vendor…"
              accent={ACCENT}
              options={vendorOptions}
            />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Against GRN</label>
            <SearchableSelect
              value={entryId}
              onChange={(v) => { setEntryId(v); setError(""); }}
              placeholder={vendorId ? "Select GRN… (or leave blank to keep it on account)" : "Select GRN… (choose the vendor first)"}
              accent={ACCENT}
              options={billOptions}
              disabled={!vendorId}
            />
            {vendorId && open.length === 0 && (
              <p className="mt-1 text-xs text-muted-foreground">Nothing is owed to this vendor on any GRN. The debit stays on their account.</p>
            )}
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Date *</label>
            <DatePicker value={dnDate} onChange={setDnDate} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="dn-amount">Amount (₹) *</label>
            <input id="dn-amount" aria-label="Amount" type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)} className={`${inputCls} text-right`} />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground" htmlFor="dn-reason">Reason *</label>
            <input id="dn-reason" aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
              placeholder="e.g. Goods returned, short supply, rate difference" className={inputCls} />
          </div>
        </div>
        {bill && (
          <p className="text-xs text-muted-foreground">
            GRN {bill.entry_number}: {formatRupees(bill.total_amount)}, {formatRupees(bill.balance_amount)} still owed.
            {total > 0 && total <= n(bill.balance_amount) && <> After this note: {formatRupees(r2(n(bill.balance_amount) - total))}.</>}
          </p>
        )}
        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="dn-notes">Notes</label>
          <textarea id="dn-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className={`${inputCls} resize-none`} />
        </div>
        {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Save Debit Note"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export default function DebitNotesPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["finance-debit-notes", "all"],
    queryFn: () => fetchAll<DebitNote>("/finance/debit-notes"),
  });

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .map((d) => ({ ...d, total: n(d.total_amount) }))
      .filter((d) => !s || [d.debit_note_number, d.vendor_name, d.entry_number, d.reason]
        .some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [data, search]);

  return (
    <div className="p-8 space-y-8">
      {showAdd && <NewDebitNoteModal onClose={() => setShowAdd(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">FINANCE / DEBIT NOTES</p>
          <h1 className="text-2xl font-bold tracking-tight">Debit Notes</h1>
          <p className="text-sm text-muted-foreground mt-1">Money vendors owe back — against a GRN (you then owe that much less on it) or on account.</p>
        </div>
        <Can perm="finance.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: ACCENT }}
        >
          <Plus className="h-4 w-4" /> New Debit Note
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">DEBIT NOTES</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} note{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search note, vendor, GRN, reason"
            aria-label="Search debit notes"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={rows}
            loading={isLoading}
            rowKey={(row) => row.id}
            onRowClick={(row) => router.push(`/finance/debit-notes/${row.id}`)}
            emptyMessage={search.trim() ? `No debit notes match "${search.trim()}".` : "No debit notes yet. Use New Debit Note when a vendor owes money back."}
            error={isError ? parseApiError(error, "The debit notes could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
