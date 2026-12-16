"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { StatusBadge } from "@/components/shared/status-badge";
import { PO_STATUS_LABEL } from "@/lib/po-tolerance";
import { formatDate } from "@/lib/format";
import { Column } from "@/components/shared/data-table";
import { useVendorOptions } from "@/components/reports/filter-sources";

type Row = {
  id: string; po_number: string; vendor_name: string; order_date: string; expected_date: string | null;
  status: string; total_amount: string; ordered_qty: string; received_qty: string; received_pct: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

// The statuses POs really have (cancelled ones show only when picked here).
const STATUS_OPTIONS = Object.entries(PO_STATUS_LABEL).map(([value, label]) => ({ value, label }));

const columns: Column<Row>[] = [
  {
    key: "po_number", header: "PO #", sortable: true,
    render: (r) => <Link href={`/purchase/orders/${r.id}`} className="font-medium text-primary hover:underline">{r.po_number}</Link>,
  },
  { key: "vendor_name", header: "Vendor", sortable: true },
  { key: "order_date", header: "Order Date", sortable: true },
  { key: "expected_date", header: "Expected Date", render: (r) => (r.expected_date ? formatDate(r.expected_date) : "—") },
  {
    key: "status", header: "Status",
    render: (r) => <StatusBadge status={r.status} label={PO_STATUS_LABEL[r.status] ?? r.status} />,
  },
  { key: "ordered_qty", header: "Ordered Qty", render: (r) => Number(r.ordered_qty).toLocaleString("en-IN") },
  { key: "received_qty", header: "Received Qty", render: (r) => Number(r.received_qty).toLocaleString("en-IN") },
  {
    key: "received_pct", header: "Received %",
    render: (r) => {
      const pct = Number(r.received_pct);
      return (
        <span className="font-semibold tabular-nums" style={{ color: pct >= 100 ? "#0049A7" : "#1D0DB0" }}>
          {pct.toFixed(1)}%
        </span>
      );
    },
    sortable: true,
  },
  { key: "total_amount", header: "Total", render: (r) => fmt(r.total_amount), sortable: true },
];

export default function PurchaseOrderRegisterPage() {
  const vendors = useVendorOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / PURCHASING"
      title="Purchase Order Register"
      description="Every PO with ordered vs received percentage. Cancelled POs show only when you pick Cancelled."
      queryKey="report-po-register"
      endpoint="/reports/po-register"
      filters={[
        { key: "vendor_id", label: "Vendor", options: vendors, width: "220px" },
        { key: "status", label: "Status", options: STATUS_OPTIONS },
      ]}
      columns={columns}
      totals={[{ key: "total_amount", label: "TOTAL PO VALUE", format: fmt }]}
    />
  );
}
