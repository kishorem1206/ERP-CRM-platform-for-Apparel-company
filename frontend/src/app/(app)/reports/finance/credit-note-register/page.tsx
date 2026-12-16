"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { Column } from "@/components/shared/data-table";
import { useCustomerOptions } from "@/components/reports/filter-sources";

type Row = {
  id: string; invoice_id: string | null; taxable_amount: string; gst_amount: string; credit_note_number: string; customer_name: string; credit_note_date: string;
  total_amount: string; status: string; reason: string | null; invoice_number: string | null;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const columns: Column<Row>[] = [
  {
    key: "credit_note_number", header: "Credit Note #", sortable: true,
    render: (r) => <Link href={`/finance/credit-notes/${r.id}`} className="font-medium text-primary hover:underline">{r.credit_note_number}</Link>,
  },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "credit_note_date", header: "Date", sortable: true },
  {
    key: "invoice_number", header: "Against Invoice",
    render: (r) => (r.invoice_id && r.invoice_number
      ? <Link href={`/sales/invoices/${r.invoice_id}`} className="text-primary hover:underline">{r.invoice_number}</Link>
      : "On account"),
  },
  { key: "reason", header: "Reason", render: (r) => r.reason ?? "—" },
  { key: "taxable_amount", header: "Taxable", render: (r) => fmt(r.taxable_amount) },
  { key: "gst_amount", header: "GST", render: (r) => fmt(r.gst_amount) },
  { key: "total_amount", header: "Amount", render: (r) => fmt(r.total_amount), sortable: true },
];

export default function CreditNoteRegisterPage() {
  const customers = useCustomerOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / FINANCE"
      title="Credit Note Register"
      description="Credit notes issued to customers against invoices."
      queryKey="report-credit-note-register"
      endpoint="/reports/credit-note-register"
      filters={[{ key: "customer_id", label: "Customer", options: customers, width: "220px" }]}
      columns={columns}
      totals={[
        { key: "taxable_amount", label: "TAXABLE", format: fmt },
        { key: "gst_amount", label: "GST (reduces output tax)", format: fmt },
        { key: "total_amount", label: "TOTAL CREDIT NOTES", format: fmt },
      ]}
    />
  );
}
