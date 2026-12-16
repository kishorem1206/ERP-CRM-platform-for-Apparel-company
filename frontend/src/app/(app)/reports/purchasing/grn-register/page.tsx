"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { StatusBadge } from "@/components/shared/status-badge";
import { Column } from "@/components/shared/data-table";
import { useVendorOptions } from "@/components/reports/filter-sources";

type Row = {
  id: string; entry_number: string; debited_amount: string; vendor_name: string; entry_date: string; status: string; payment_status: string;
  total_amount: string; paid_amount: string; balance_amount: string;
  received_qty: string; accepted_qty: string; rejected_qty: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

// GRNs are saved as received ("confirmed"); imported ones are "posted".
const STATUS_LABEL: Record<string, string> = { confirmed: "Received", posted: "Imported", cancelled: "Cancelled", draft: "Draft" };
const PAYMENT_LABEL: Record<string, string> = { unpaid: "Unpaid", partial: "Part paid", paid: "Paid" };
const STATUS_OPTIONS = [
  { value: "confirmed", label: "Received" },
  { value: "posted", label: "Imported" },
  { value: "cancelled", label: "Cancelled" },
];

const columns: Column<Row>[] = [
  {
    key: "entry_number", header: "GRN #", sortable: true,
    render: (r) => <Link href={`/purchase/grn/${r.id}`} className="font-medium text-primary hover:underline">{r.entry_number}</Link>,
  },
  { key: "vendor_name", header: "Vendor", sortable: true },
  { key: "entry_date", header: "Date", sortable: true },
  { key: "received_qty", header: "Received", render: (r) => Number(r.received_qty).toLocaleString("en-IN") },
  { key: "accepted_qty", header: "Accepted", render: (r) => Number(r.accepted_qty).toLocaleString("en-IN") },
  {
    key: "rejected_qty", header: "Rejected",
    render: (r) => (
      <span style={{ color: Number(r.rejected_qty) > 0 ? "#1D0DB0" : undefined }}>
        {Number(r.rejected_qty).toLocaleString("en-IN")}
      </span>
    ),
  },
  { key: "total_amount", header: "Total", render: (r) => fmt(r.total_amount), sortable: true },
  { key: "paid_amount", header: "Paid", render: (r) => fmt(r.paid_amount) },
  { key: "debited_amount", header: "Debit notes", render: (r) => fmt(r.debited_amount) },
  { key: "balance_amount", header: "Balance", render: (r) => fmt(r.balance_amount), sortable: true },
  {
    key: "status", header: "Status",
    render: (r) => (
      <div className="flex flex-wrap gap-1">
        <StatusBadge status={r.status === "cancelled" ? "cancelled" : "received"} label={STATUS_LABEL[r.status] ?? r.status} />
        {r.status !== "cancelled" && (
          <StatusBadge status={r.payment_status === "paid" ? "completed" : r.payment_status === "partial" ? "partial" : "pending"}
            label={PAYMENT_LABEL[r.payment_status] ?? r.payment_status} />
        )}
      </div>
    ),
  },
];

export default function GrnRegisterPage() {
  const vendors = useVendorOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / PURCHASING"
      title="GRN Register"
      description="Goods receipts with quantities, payments, debit notes and what is still owed. Cancelled GRNs show only when you pick Cancelled."
      queryKey="report-grn-register"
      endpoint="/reports/grn-register"
      filters={[
        { key: "vendor_id", label: "Vendor", options: vendors, width: "220px" },
        { key: "status", label: "Status", options: STATUS_OPTIONS },
      ]}
      columns={columns}
      totals={[
        { key: "total_amount", label: "TOTAL GRN VALUE", format: fmt },
        { key: "paid_amount", label: "PAID", format: fmt },
        { key: "debited_amount", label: "DEBIT NOTES", format: fmt },
        { key: "balance_amount", label: "BALANCE", format: fmt },
      ]}
    />
  );
}
