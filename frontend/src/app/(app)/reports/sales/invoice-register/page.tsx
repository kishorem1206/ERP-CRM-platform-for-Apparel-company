"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatDate } from "@/lib/format";
import { Column } from "@/components/shared/data-table";
import { useCustomerOptions } from "@/components/reports/filter-sources";

const INDIGO = "#1D0DB0";

type Row = {
  id: string; credited_amount: string; invoice_number: string; customer_name: string; invoice_date: string; due_date: string | null;
  status: string; total_amount: string; paid_amount: string; balance_amount: string;
  age_days: number; age_bucket: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const STATUS_LABEL: Record<string, string> = { unpaid: "Unpaid", partial: "Part paid", paid: "Paid", cancelled: "Cancelled" };
// Cancelled invoices show only when picked here.
const STATUS_OPTIONS = Object.entries(STATUS_LABEL).map(([value, label]) => ({ value, label }));
const BUCKET_COLOR: Record<string, string> = { "Not due": "#0F78FF", Paid: "#0049A7", Cancelled: "#94A3B8" };

const columns: Column<Row>[] = [
  { key: "invoice_number", header: "Invoice #", sortable: true, render: (r) => <Link href={`/sales/invoices/${r.id}`} className="font-medium text-primary hover:underline">{r.invoice_number}</Link> },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "invoice_date", header: "Date", sortable: true },
  { key: "due_date", header: "Due Date", render: (r) => (r.due_date ? formatDate(r.due_date) : "—") },
  { key: "total_amount", header: "Total", render: (r) => fmt(r.total_amount), sortable: true },
  { key: "paid_amount", header: "Paid", render: (r) => fmt(r.paid_amount) },
  { key: "credited_amount", header: "Credit notes", render: (r) => fmt(r.credited_amount) },
  {
    key: "balance_amount", header: "Balance",
    render: (r) => (
      <span className="font-semibold tabular-nums" style={{ color: Number(r.balance_amount) > 0 ? INDIGO : "#0049A7" }}>
        {fmt(r.balance_amount)}
      </span>
    ),
  },
  { key: "status", header: "Status", render: (r) => <StatusBadge status={r.status === "unpaid" ? "pending" : r.status} label={STATUS_LABEL[r.status] ?? r.status} /> },
  { key: "age_days", header: "Days overdue", render: (r) => (r.age_bucket === "Not due" || r.age_bucket === "Paid" || r.age_bucket === "Cancelled" ? "—" : r.age_days), sortable: true },
  {
    key: "age_bucket", header: "Ageing",
    render: (r) => {
      const c = BUCKET_COLOR[r.age_bucket] ?? INDIGO;
      return (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap" style={{ background: `${c}18`, color: c }}>
          {r.age_bucket}
        </span>
      );
    },
  },
];

export default function InvoiceRegisterPage() {
  const customers = useCustomerOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / SALES"
      title="Invoice Register & AR Ageing"
      description="Every invoice with its due date, payments, credit notes, balance and how long it is overdue (Not due until its due date). Cancelled invoices show only when you pick Cancelled."
      queryKey="report-invoice-register"
      endpoint="/reports/invoice-register"
      filters={[
        { key: "customer_id", label: "Customer", options: customers, width: "220px" },
        { key: "status", label: "Status", options: STATUS_OPTIONS },
      ]}
      columns={columns}
      totals={[
        { key: "total_amount", label: "TOTAL INVOICED", format: fmt },
        { key: "paid_amount", label: "RECEIVED", format: fmt },
        { key: "credited_amount", label: "CREDIT NOTES", format: fmt },
        { key: "balance_amount", label: "OUTSTANDING", format: fmt },
      ]}
    />
  );
}
