"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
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

const ACCENT = "#8174F5";
const GST_RATES = [0, 5, 12, 18, 28];

type CreditNote = {
  id: string;
  credit_note_number: string;
  customer_id: string;
  customer_name: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  credit_note_date: string;
  reason: string | null;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  total_amount: string;
  status: string;
};
type Row = CreditNote & { taxable: number; gst: number; total: number };

interface OpenInvoice {
  id: string; invoice_number: string; customer_id: string; customer_name: string | null;
  invoice_date: string; taxable_amount: string; cgst_amount: string; sgst_amount: string; igst_amount: string;
  total_amount: string; balance_amount: string;
}

const n = (v: unknown) => Number(v ?? 0) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;

const columns: Column<Row>[] = [
  { key: "credit_note_number", header: "CN No.", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "credit_note_date", header: "Date", sortable: true, render: (row) => formatDate(row.credit_note_date) },
  {
    key: "invoice_number", header: "Invoice", sortable: true,
    render: (row) => row.invoice_number || <span className="text-muted-foreground">On account</span>,
  },
  { key: "reason", header: "Reason", render: (row) => row.reason || "—" },
  { key: "taxable", header: "Taxable", sortable: true, className: "text-right", render: (row) => formatRupees(row.taxable) },
  { key: "gst", header: "GST", sortable: true, className: "text-right", render: (row) => formatRupees(row.gst) },
  { key: "total", header: "Total", sortable: true, className: "text-right", render: (row) => <span className="font-medium">{formatRupees(row.total)}</span> },
];

/** The invoice's GST rate, worked out from its tax, rounded to a standard slab where it is one. */
function invoiceRate(inv: OpenInvoice): number {
  const taxable = n(inv.taxable_amount);
  if (taxable <= 0) return 0;
  const rate = ((n(inv.cgst_amount) + n(inv.sgst_amount) + n(inv.igst_amount)) / taxable) * 100;
  const slab = GST_RATES.find((s) => Math.abs(s - rate) < 0.05);
  return slab ?? Math.round(rate * 100) / 100;
}

function NewCreditNoteModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [customerId, setCustomerId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [cnDate, setCnDate] = useState(localToday());
  const [reason, setReason] = useState("");
  const [taxable, setTaxable] = useState("");
  const [rate, setRate] = useState("5");
  const [interState, setInterState] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const { data: customers } = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<{ id: string; legal_name: string }>("/sales/customers"),
    retry: false,
  });
  const { data: allOpen } = useQuery({
    queryKey: ["finance-open-invoices"],
    queryFn: async () => (await api.get("/finance/open-invoices")).data.data as OpenInvoice[],
  });
  const customerOptions = useMemo(() => {
    const names = new Map<string, string>();
    for (const c of customers ?? []) names.set(c.id, c.legal_name);
    for (const i of allOpen ?? []) if (!names.has(i.customer_id)) names.set(i.customer_id, i.customer_name ?? "—");
    return Array.from(names, ([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label));
  }, [customers, allOpen]);

  const open = useMemo(() => (allOpen ?? []).filter((i) => i.customer_id === customerId), [allOpen, customerId]);
  const invoice = open.find((i) => i.id === invoiceId) ?? null;
  const invoiceOptions = open.map((i) => ({
    value: i.id, label: i.invoice_number, meta: `${formatRupees(i.balance_amount)} left · ${formatDate(i.invoice_date)}`,
  }));

  // An invoice sets the GST: its rate, and IGST or CGST + SGST as it was charged.
  useEffect(() => {
    if (!invoice) return;
    setRate(String(invoiceRate(invoice)));
    setInterState(n(invoice.igst_amount) > 0);
  }, [invoice]);

  const rateOptions = useMemo(() => {
    const rates = new Set(GST_RATES.map(String));
    rates.add(rate);
    return Array.from(rates).sort((a, b) => n(a) - n(b)).map((r) => ({ value: r, label: `${r}%` }));
  }, [rate]);

  const tx = r2(n(taxable));
  const half = r2((tx * n(rate)) / 200);
  const cgst = interState ? 0 : half;
  const sgst = interState ? 0 : half;
  const igst = interState ? r2((tx * n(rate)) / 100) : 0;
  const total = r2(tx + cgst + sgst + igst);

  const problem = (() => {
    if (!customerId) return "Choose the customer.";
    if (!cnDate) return "Enter the credit note date.";
    if (!reason.trim()) return "Enter the reason for the credit (for example, goods returned or a price reduction).";
    if (!(tx > 0)) return "Enter the taxable amount being credited.";
    if (invoice) {
      if (invoice.invoice_date > cnDate) return `Invoice ${invoice.invoice_number} is dated after this credit note.`;
      if (total > n(invoice.balance_amount))
        return `Invoice ${invoice.invoice_number} has only ${formatRupees(invoice.balance_amount)} left to pay, so the credit note can't be ${formatRupees(total)}. Leave the invoice out to keep it as credit on the customer's account.`;
    }
    return "";
  })();

  const mut = useMutation({
    mutationFn: () => api.post("/finance/credit-notes", {
      customer_id: customerId,
      invoice_id: invoiceId || null,
      credit_note_date: cnDate,
      reason: reason.trim(),
      taxable_amount: tx, cgst_amount: cgst, sgst_amount: sgst, igst_amount: igst, total_amount: total,
      notes: notes.trim() || null,
    }),
    onSuccess: (res) => {
      for (const key of ["finance-credit-notes", "finance-open-invoices", "invoices", "doc-invoice"]) qc.invalidateQueries({ queryKey: [key] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/finance/credit-notes/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The credit note could not be saved.")),
  });

  const inputCls = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Credit Note</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Customer *</label>
            <SearchableSelect
              value={customerId}
              onChange={(v) => { setCustomerId(v); setInvoiceId(""); setError(""); }}
              placeholder="Select customer…"
              accent={ACCENT}
              options={customerOptions}
            />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Against invoice</label>
            <SearchableSelect
              value={invoiceId}
              onChange={(v) => { setInvoiceId(v); setError(""); }}
              placeholder={customerId ? "Select invoice… (or leave blank for credit on account)" : "Select invoice… (choose the customer first)"}
              accent={ACCENT}
              options={invoiceOptions}
              disabled={!customerId}
            />
            {customerId && open.length === 0 && (
              <p className="mt-1 text-xs text-muted-foreground">This customer has no invoices left to pay. The credit stays on their account.</p>
            )}
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Date *</label>
            <DatePicker value={cnDate} onChange={setCnDate} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="cn-taxable">Taxable amount (₹) *</label>
            <input id="cn-taxable" aria-label="Taxable amount" type="number" min="0" step="0.01" value={taxable}
              onChange={(e) => setTaxable(e.target.value)} className={`${inputCls} text-right`} />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground" htmlFor="cn-reason">Reason *</label>
            <input id="cn-reason" aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
              placeholder="e.g. Goods returned, price reduction" className={inputCls} />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">GST rate</label>
            <SearchableSelect value={rate} onChange={(v) => setRate(v || "0")} options={rateOptions} accent={ACCENT}
              clearable={false} disabled={!!invoice} />
          </div>
          <div>
            <span className="text-xs font-medium text-muted-foreground">GST type</span>
            <div className="mt-2 flex gap-4 text-sm" role="radiogroup" aria-label="GST type">
              <label className="flex items-center gap-1.5">
                <input type="radio" name="cn-gst" checked={!interState} disabled={!!invoice} onChange={() => setInterState(false)} />
                CGST + SGST
              </label>
              <label className="flex items-center gap-1.5">
                <input type="radio" name="cn-gst" checked={interState} disabled={!!invoice} onChange={() => setInterState(true)} />
                IGST
              </label>
            </div>
          </div>
        </div>
        {invoice && <p className="text-xs text-muted-foreground">GST follows invoice {invoice.invoice_number}.</p>}

        <div className="rounded border bg-muted/30 px-3 py-2 text-xs flex flex-wrap justify-end gap-x-5 gap-y-1">
          <span><span className="text-muted-foreground">Taxable:</span> {formatRupees(tx)}</span>
          {interState
            ? <span><span className="text-muted-foreground">IGST:</span> {formatRupees(igst)}</span>
            : <>
                <span><span className="text-muted-foreground">CGST:</span> {formatRupees(cgst)}</span>
                <span><span className="text-muted-foreground">SGST:</span> {formatRupees(sgst)}</span>
              </>}
          <span className="font-medium"><span className="text-muted-foreground">Total credit:</span> {formatRupees(total)}</span>
        </div>

        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="cn-notes">Notes</label>
          <textarea id="cn-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className={`${inputCls} resize-none`} />
        </div>
        {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Save Credit Note"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export default function CreditNotesPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["finance-credit-notes", "all"],
    queryFn: () => fetchAll<CreditNote>("/finance/credit-notes"),
  });

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .map((c) => ({
        ...c, taxable: n(c.taxable_amount), total: n(c.total_amount),
        gst: n(c.cgst_amount) + n(c.sgst_amount) + n(c.igst_amount),
      }))
      .filter((c) => !s || [c.credit_note_number, c.customer_name, c.invoice_number, c.reason]
        .some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [data, search]);

  return (
    <div className="p-8 space-y-8">
      {showAdd && <NewCreditNoteModal onClose={() => setShowAdd(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">FINANCE / CREDIT NOTES</p>
          <h1 className="text-2xl font-bold tracking-tight">Credit Notes</h1>
          <p className="text-sm text-muted-foreground mt-1">Credit given to customers — against an invoice (it then owes less) or on account.</p>
        </div>
        <Can perm="finance.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: ACCENT }}
        >
          <Plus className="h-4 w-4" /> New Credit Note
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">CREDIT NOTES</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} note{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search note, customer, invoice, reason"
            aria-label="Search credit notes"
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
            onRowClick={(row) => router.push(`/finance/credit-notes/${row.id}`)}
            emptyMessage={search.trim() ? `No credit notes match "${search.trim()}".` : "No credit notes yet. Use New Credit Note to give a customer credit."}
            error={isError ? parseApiError(error, "The credit notes could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
