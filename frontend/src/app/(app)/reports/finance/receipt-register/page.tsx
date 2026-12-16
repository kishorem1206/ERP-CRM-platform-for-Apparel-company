"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { PAYMENT_MODES, MODE_LABEL } from "@/components/finance/settle-payment-modal";
import { Column } from "@/components/shared/data-table";
import { useCustomerOptions } from "@/components/reports/filter-sources";

type Row = {
  id: string; payment_number: string; customer_name: string; payment_date: string;
  amount: string; payment_mode: string; reference: string | null; status: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

// The modes a payment can be recorded with.
const MODE_OPTIONS = PAYMENT_MODES;

const columns: Column<Row>[] = [
  {
    key: "payment_number", header: "Receipt #", sortable: true,
    render: (r) => <Link href={`/finance/payments/${r.id}`} className="font-medium text-primary hover:underline">{r.payment_number}</Link>,
  },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "payment_date", header: "Date", sortable: true },
  { key: "payment_mode", header: "Mode", render: (r) => MODE_LABEL[r.payment_mode] ?? r.payment_mode },
  { key: "reference", header: "Reference", render: (r) => r.reference ?? "—" },
  { key: "amount", header: "Amount", render: (r) => fmt(r.amount), sortable: true },
];

export default function ReceiptRegisterPage() {
  const customers = useCustomerOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / FINANCE"
      title="Receipt Register"
      description="Customer payments received, by mode and reference."
      queryKey="report-receipt-register"
      endpoint="/reports/receipt-register"
      filters={[
        { key: "customer_id", label: "Customer", options: customers, width: "220px" },
        { key: "payment_mode", label: "Mode", options: MODE_OPTIONS },
      ]}
      columns={columns}
      totals={[{ key: "amount", label: "TOTAL RECEIVED", format: fmt }]}
    />
  );
}
