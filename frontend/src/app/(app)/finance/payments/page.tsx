"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { fetchAll } from "@/components/sales/sales-lines";
import { SettlePaymentModal, MODE_LABEL } from "@/components/finance/settle-payment-modal";
import { Can } from "@/lib/permissions";

const TEAL = "#8174F5";

type Payment = {
  id: string;
  payment_number: string;
  customer_id: string;
  customer_name: string | null;
  payment_date: string;
  amount: string;
  payment_mode: string;
  reference: string | null;
  status: string;
  applied_amount: string;
  advance_amount: string;
  allocations: { invoice_id: string; invoice_number: string | null; allocated_amount: string }[];
};
type Row = Payment & { amt: number; advance: number; invoices: string };

const n = (v: unknown) => Number(v ?? 0) || 0;

const columns: Column<Row>[] = [
  { key: "payment_number", header: "Receipt No.", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "payment_date", header: "Date", sortable: true, render: (row) => formatDate(row.payment_date) },
  { key: "amt", header: "Amount", sortable: true, className: "text-right", render: (row) => formatRupees(row.amt) },
  { key: "payment_mode", header: "Mode", sortable: true, render: (row) => MODE_LABEL[row.payment_mode] ?? row.payment_mode },
  { key: "reference", header: "Reference", render: (row) => row.reference || "—" },
  { key: "invoices", header: "Invoices", render: (row) => row.invoices || <span className="text-muted-foreground">—</span> },
  {
    key: "advance", header: "Advance", sortable: true, className: "text-right",
    render: (row) => row.advance > 0 ? <span className="text-[#0049A7] font-medium">{formatRupees(row.advance)}</span> : "—",
  },
];

export default function PaymentsPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["finance-payments", "all"],
    queryFn: () => fetchAll<Payment>("/finance/payments"),
  });

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .map((p) => ({
        ...p, amt: n(p.amount), advance: n(p.advance_amount),
        invoices: (p.allocations ?? []).map((a) => a.invoice_number).filter(Boolean).join(", "),
      }))
      .filter((p) => !s || [p.payment_number, p.customer_name, p.reference, p.invoices]
        .some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [data, search]);

  return (
    <div className="p-8 space-y-8">
      {showAdd && <SettlePaymentModal kind="receipt" onClose={() => setShowAdd(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">FINANCE / RECEIPTS</p>
          <h1 className="text-2xl font-bold tracking-tight">Customer Payments</h1>
          <p className="text-sm text-muted-foreground mt-1">Record money received from customers and apply it to their invoices.</p>
        </div>
        <Can perm="finance.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: TEAL }}
        >
          <Plus className="h-4 w-4" /> New Receipt
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">RECEIPTS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} receipt{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search receipt, customer, reference, invoice"
            aria-label="Search receipts"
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
            onRowClick={(row) => router.push(`/finance/payments/${row.id}`)}
            emptyMessage={search.trim() ? `No receipts match "${search.trim()}".` : "No receipts yet. Use New Receipt when a customer pays."}
            error={isError ? parseApiError(error, "The receipts could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
