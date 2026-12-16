"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatDate } from "@/lib/format";
import { Column } from "@/components/shared/data-table";
import { useCustomerOptions } from "@/components/reports/filter-sources";

type Row = {
  id: string; converted_order_id: string | null; quotation_number: string; customer_name: string; quotation_date: string; valid_until: string | null;
  status: string; total_amount: string; converted_order_number: string | null;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const STATUS_LABEL: Record<string, string> = {
  draft: "Draft", sent: "Sent", approved: "Approved", rejected: "Rejected", converted: "Converted",
};
const STATUS_OPTIONS = Object.entries(STATUS_LABEL).map(([value, label]) => ({ value, label }));

const columns: Column<Row>[] = [
  { key: "quotation_number", header: "Quote #", sortable: true, render: (r) => <Link href={`/sales/quotations/${r.id}`} className="font-medium text-primary hover:underline">{r.quotation_number}</Link> },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "quotation_date", header: "Date", sortable: true },
  { key: "valid_until", header: "Valid Until", render: (r) => (r.valid_until ? formatDate(r.valid_until) : "—") },
  {
    key: "status", header: "Status",
    render: (r) => <StatusBadge status={r.status === "converted" ? "completed" : r.status === "sent" ? "pending" : r.status} label={STATUS_LABEL[r.status] ?? r.status} />,
  },
  { key: "total_amount", header: "Total", render: (r) => fmt(r.total_amount), sortable: true },
  {
    key: "converted_order_number", header: "Converted Order",
    render: (r) => (r.converted_order_id && r.converted_order_number
      ? <Link href={`/sales/orders/${r.converted_order_id}`} className="text-primary hover:underline">{r.converted_order_number}</Link>
      : "—"),
  },
];

export default function QuotationRegisterPage() {
  const customers = useCustomerOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / SALES"
      title="Quotation Register"
      description="Every quotation with status and the order it converted to."
      queryKey="report-quotation-register"
      endpoint="/reports/quotation-register"
      filters={[
        { key: "customer_id", label: "Customer", options: customers, width: "220px" },
        { key: "status", label: "Status", options: STATUS_OPTIONS },
      ]}
      columns={columns}
      totals={[{ key: "total_amount", label: "TOTAL QUOTED", format: fmt }]}
    />
  );
}
