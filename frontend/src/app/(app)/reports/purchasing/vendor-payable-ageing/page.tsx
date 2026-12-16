"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { formatRupees } from "@/lib/format";
import { Column } from "@/components/shared/data-table";
import { useVendorOptions } from "@/components/reports/filter-sources";

const RED = "#1D0DB0";

type Row = {
  id: string; vendor_name: string; entry_number: string; entry_date: string;
  total_amount: string; balance_amount: string; age_days: number; age_bucket: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const columns: Column<Row>[] = [
  { key: "vendor_name", header: "Vendor", sortable: true },
  {
    key: "entry_number", header: "GRN #", sortable: true,
    render: (r) => <Link href={`/purchase/grn/${r.id}`} className="font-medium text-primary hover:underline">{r.entry_number}</Link>,
  },
  { key: "entry_date", header: "Date", sortable: true },
  { key: "total_amount", header: "Total", render: (r) => fmt(r.total_amount) },
  {
    key: "balance_amount", header: "Outstanding",
    render: (r) => <span className="font-semibold" style={{ color: RED }}>{fmt(r.balance_amount)}</span>,
    sortable: true,
  },
  { key: "age_days", header: "Days", render: (r) => Number(r.age_days).toLocaleString("en-IN"), sortable: true },
  {
    key: "age_bucket", header: "Ageing",
    render: (r) => (
      <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
        style={{ background: `${RED}18`, color: RED }}>
        {r.age_bucket}
      </span>
    ),
  },
];

const BUCKETS = ["0-30 days", "31-60 days", "61-90 days", "90+ days"];

function BucketCards({ rows }: { rows: Row[] }) {
  return (
    <div data-testid="ageing-buckets" className="grid grid-cols-2 lg:grid-cols-4 gap-4">
      {BUCKETS.map((b) => {
        const inB = rows.filter((r) => r.age_bucket === b);
        const sum = inB.reduce((a, r) => a + Number(r.balance_amount), 0);
        return (
          <div key={b} className="bg-card border border-border rounded-2xl p-5">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{b.replace("-", "–")}</p>
            <p className="text-xl font-bold tracking-tight tabular-nums mt-1">{formatRupees(sum)}</p>
            <p className="text-xs text-muted-foreground mt-0.5">{inB.length} GRN{inB.length !== 1 ? "s" : ""}</p>
          </div>
        );
      })}
    </div>
  );
}

export default function VendorPayableAgeingPage() {
  const vendors = useVendorOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / PURCHASING"
      title="Vendor Payable Ageing"
      description="Outstanding GRN balances bucketed by age, as of today."
      queryKey="report-vendor-payable-ageing"
      endpoint="/reports/vendor-payable-ageing"
      dateRange={false}
      filters={[{ key: "vendor_id", label: "Vendor", options: vendors, width: "220px" }]}
      columns={columns}
      totals={[{ key: "balance_amount", label: "TOTAL OUTSTANDING", format: fmt }]}
      extra={(rows) => <BucketCards rows={rows} />}
    />
  );
}
