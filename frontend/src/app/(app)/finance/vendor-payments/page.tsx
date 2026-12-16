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

const BLUE = "#0F78FF";

type VendorPayment = {
  id: string;
  payment_number: string;
  vendor_id: string;
  vendor_name: string | null;
  payment_date: string;
  amount: string;
  payment_mode: string;
  reference: string | null;
  status: string;
  applied_amount: string;
  advance_amount: string;
  allocations: { purchase_entry_id: string; entry_number: string | null; allocated_amount: string }[];
};
type Row = VendorPayment & { amt: number; advance: number; grns: string };

const n = (v: unknown) => Number(v ?? 0) || 0;

const columns: Column<Row>[] = [
  { key: "payment_number", header: "Payment No.", sortable: true },
  { key: "vendor_name", header: "Vendor", sortable: true, render: (row) => row.vendor_name || "—" },
  { key: "payment_date", header: "Date", sortable: true, render: (row) => formatDate(row.payment_date) },
  { key: "amt", header: "Amount", sortable: true, className: "text-right", render: (row) => formatRupees(row.amt) },
  { key: "payment_mode", header: "Mode", sortable: true, render: (row) => MODE_LABEL[row.payment_mode] ?? row.payment_mode },
  { key: "reference", header: "Reference", render: (row) => row.reference || "—" },
  { key: "grns", header: "GRNs", render: (row) => row.grns || <span className="text-muted-foreground">—</span> },
  {
    key: "advance", header: "Advance", sortable: true, className: "text-right",
    render: (row) => row.advance > 0 ? <span className="text-[#0049A7] font-medium">{formatRupees(row.advance)}</span> : "—",
  },
];

export default function VendorPaymentsPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["finance-vendor-payments", "all"],
    queryFn: () => fetchAll<VendorPayment>("/finance/vendor-payments"),
  });

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .map((p) => ({
        ...p, amt: n(p.amount), advance: n(p.advance_amount),
        grns: (p.allocations ?? []).map((a) => a.entry_number).filter(Boolean).join(", "),
      }))
      .filter((p) => !s || [p.payment_number, p.vendor_name, p.reference, p.grns]
        .some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [data, search]);

  return (
    <div className="p-8 space-y-8">
      {showAdd && <SettlePaymentModal kind="vendor" onClose={() => setShowAdd(false)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">FINANCE / VENDOR PAYMENTS</p>
          <h1 className="text-2xl font-bold tracking-tight">Vendor Payments</h1>
          <p className="text-sm text-muted-foreground mt-1">Record money paid to suppliers and apply it to their GRNs.</p>
        </div>
        <Can perm="finance.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: BLUE }}
        >
          <Plus className="h-4 w-4" /> New Payment
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">PAYMENTS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} payment{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search payment, vendor, reference, GRN"
            aria-label="Search vendor payments"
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
            onRowClick={(row) => router.push(`/finance/vendor-payments/${row.id}`)}
            emptyMessage={search.trim() ? `No payments match "${search.trim()}".` : "No vendor payments yet. Use New Payment when you pay a supplier."}
            error={isError ? parseApiError(error, "The vendor payments could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
