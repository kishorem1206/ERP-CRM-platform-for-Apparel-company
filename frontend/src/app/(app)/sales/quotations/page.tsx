"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { SalesLinesEditor, emptyLine, fetchAll, lineProblem, linePayload, localToday, useSalesMasters } from "@/components/sales/sales-lines";
import type { SalesLine } from "@/components/sales/sales-lines";
import { useQuickCustomer } from "@/components/sales/quick-customer";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";

// ── Palette ───────────────────────────────────────────────────────────────────
const LAVENDER = "#0F78FF";

// ── StatusDot ─────────────────────────────────────────────────────────────────
const STATUS_HEX: Record<string, string> = {
  draft: "#94A3B8", sent: "#0049A7", approved: "#0F78FF", converted: "#8174F5", rejected: "#1D0DB0",
};

function StatusDot({ status }: { status: string }) {
  const color = STATUS_HEX[status?.toLowerCase()] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

// ── Types ─────────────────────────────────────────────────────────────────────
type Quotation = Record<string, unknown> & {
  id: string;
  quotation_number: string;
  customer_name: string | null;
  quotation_date: string;
  valid_until: string | null;
  status: string;
  total_amount: string;
  items: unknown[];
};
type Row = Quotation & { total: number; lines: number };

const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "Sent", value: "sent" },
  { label: "Approved", value: "approved" },
  { label: "Converted", value: "converted" },
  { label: "Rejected", value: "rejected" },
];

const columns: Column<Row>[] = [
  { key: "quotation_number", header: "Number", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "quotation_date", header: "Date", sortable: true, render: (row) => formatDate(row.quotation_date) },
  { key: "valid_until", header: "Valid Until", sortable: true, render: (row) => (row.valid_until ? formatDate(row.valid_until) : "—") },
  { key: "lines", header: "Lines", sortable: true, className: "text-right" },
  { key: "status", header: "Status", sortable: true, render: (row) => <StatusDot status={row.status} /> },
  { key: "total", header: "Total", sortable: true, className: "text-right", render: (row) => formatRupees(row.total) },
];

// ── Modal ─────────────────────────────────────────────────────────────────────
function AddQuotationModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [customerId, setCustomerId] = useState("");
  const [quotationDate, setQuotationDate] = useState(localToday());
  const [validUntil, setValidUntil] = useState("");
  const [notes, setNotes] = useState("");
  const [terms, setTerms] = useState("");
  const [intrastate, setIntrastate] = useState(true);
  const [items, setItems] = useState<SalesLine[]>([emptyLine()]);
  const [error, setError] = useState("");

  const quickCustomer = useQuickCustomer();
  const { customers, products, units, productById } = useSalesMasters();

  const problem = !customerId ? "Pick a customer"
    : !quotationDate ? "Pick the quotation date"
    : validUntil && validUntil < quotationDate ? "Valid until can't be before the quotation date"
    : items.map((it, i) => lineProblem(it, i + 1)).find(Boolean) ?? "";

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/quotations", {
        customer_id: customerId,
        quotation_date: quotationDate,
        valid_until: validUntil || null,
        notes: notes.trim() || null,
        terms: terms.trim() || null,
        intrastate,
        items: items.map(linePayload),
      }),
    onMutate: () => setError(""),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["quotations"] });
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/quotations/${id}`); else onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "The quotation could not be saved.")),
  });

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-6xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Quotation</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Customer *</label>
            {quickCustomer.modal}
            <SearchableSelect
              onCreate={quickCustomer.onCreate}
              createNoun="customer"
              value={customerId}
              onChange={(v) => setCustomerId(v)}
              placeholder="Select customer…"
              accent="#0F78FF"
              options={[
                { value: "", label: "Select customer…" },
                ...(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name, meta: c.code })),
              ]}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Date *</label>
            <DatePicker value={quotationDate} onChange={(v) => setQuotationDate(v)} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Valid Until</label>
            <DatePicker value={validUntil} onChange={(v) => setValidUntil(v)} />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input type="checkbox" id="intrastate-qt" checked={intrastate} onChange={(e) => setIntrastate(e.target.checked)}
            className="rounded border-input" />
          <label htmlFor="intrastate-qt" className="text-sm">Intrastate (CGST+SGST). Untick for an interstate buyer (IGST).</label>
        </div>

        <SalesLinesEditor
          items={items} setItems={setItems} customerId={customerId} onDate={quotationDate} intrastate={intrastate}
          accent="#0F78FF" products={products} units={units} productById={productById}
        />

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Notes</label>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Terms</label>
            <textarea value={terms} onChange={(e) => setTerms(e.target.value)} rows={2} maxLength={5000}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
          </div>
        </div>
        {error ? <p role="alert" className="text-xs text-destructive">{error}</p>
          : problem && <p className="text-xs text-muted-foreground">{problem}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Create Quotation"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function QuotationsPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["quotations", "all"],
    queryFn: () => fetchAll<Quotation>("/sales/quotations"),
  });

  const counts = useMemo(() => {
    const c: Record<string, number> = { "": data?.length ?? 0 };
    for (const q of data ?? []) c[q.status] = (c[q.status] ?? 0) + 1;
    return c;
  }, [data]);

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((q) => !statusFilter || q.status === statusFilter)
      .filter((q) => !s || [q.quotation_number, q.customer_name, q.status].some((v) => (v ?? "").toLowerCase().includes(s)))
      .map((q) => ({ ...q, total: Number(q.total_amount), lines: (q.items ?? []).length }));
  }, [data, statusFilter, search]);

  const emptyMessage = search.trim()
    ? `No quotations match "${search.trim()}".`
    : statusFilter ? `No ${statusFilter} quotations.` : "No quotations yet. Use New Quotation to price a buyer's enquiry.";

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddQuotationModal onClose={() => setShowAdd(false)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / QUOTATIONS</p>
          <h1 className="text-2xl font-bold tracking-tight">Quotations</h1>
          <p className="text-sm text-muted-foreground mt-1">Price quotes sent to buyers. Open one to send, approve or convert it to a sales order.</p>
        </div>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: LAVENDER }}
        >
          <Plus className="h-4 w-4" /> New Quotation
        </button></Can>
      </div>

      {/* Filter tab strip */}
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {STATUS_FILTERS.map((t) => (
          <button
            key={t.value}
            onClick={() => setStatusFilter(t.value)}
            aria-pressed={statusFilter === t.value}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              statusFilter === t.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t.label}{data ? ` (${counts[t.value] ?? 0})` : ""}
          </button>
        ))}
      </div>

      {/* Table card */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL QUOTATIONS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search number, customer, status"
            aria-label="Search quotations"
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
            onRowClick={(row) => router.push(`/sales/quotations/${row.id}`)}
            emptyMessage={emptyMessage}
            error={isError ? parseApiError(error, "The quotations could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
