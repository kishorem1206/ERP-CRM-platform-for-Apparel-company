"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { Column } from "@/components/shared/data-table";
import { useProductOptions } from "@/components/reports/filter-sources";

type Row = {
  issue_id: string; lot_id: string; sku: string | null;
  lot_number: string; product_name: string; issue_number: string; issue_date: string;
  issued_qty: string; returned_qty: string; wastage_qty: string; consumed_qty: string;
  unit_symbol: string; unit_cost: string; total_cost: string; stage_name: string;
};
const qty = (v: unknown, u: string) => `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${u}`;

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const columns: Column<Row>[] = [
  {
    key: "issue_number", header: "Issue #", sortable: true,
    render: (r) => <Link href={`/production/mis/${r.issue_id}`} className="font-medium text-primary hover:underline">{r.issue_number}</Link>,
  },
  {
    key: "lot_number", header: "Lot #", sortable: true,
    render: (r) => <Link href={`/production/lots/${r.lot_id}`} className="text-primary hover:underline">{r.lot_number}</Link>,
  },
  { key: "product_name", header: "Product", sortable: true },
  { key: "sku", header: "SKU", render: (r) => r.sku ?? "—" },
  { key: "stage_name", header: "Stage" },
  { key: "issue_date", header: "Date", sortable: true },
  { key: "issued_qty", header: "Issued", render: (r) => qty(r.issued_qty, r.unit_symbol) },
  { key: "returned_qty", header: "Returned", render: (r) => (Number(r.returned_qty) ? qty(r.returned_qty, r.unit_symbol) : "—") },
  { key: "consumed_qty", header: "Used", render: (r) => qty(r.consumed_qty, r.unit_symbol), sortable: true },
  { key: "total_cost", header: "Cost of used", render: (r) => fmt(r.total_cost), sortable: true },
];

export default function MaterialConsumptionPage() {
  const products = useProductOptions();
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / PRODUCTION"
      title="Material Consumption"
      description="Materials used by production lots: issued less returned, at the issue's cost (as the lot costing counts it)."
      queryKey="report-material-consumption"
      endpoint="/reports/material-consumption"
      filters={[{ key: "product_id", label: "Product", options: products, width: "220px" }]}
      columns={columns}
      csvColumns={[
        { key: "issue_number", header: "Issue #" }, { key: "lot_number", header: "Lot #" },
        { key: "product_name", header: "Product" }, { key: "sku", header: "SKU" }, { key: "stage_name", header: "Stage" },
        { key: "issue_date", header: "Date" }, { key: "issued_qty", header: "Issued" }, { key: "returned_qty", header: "Returned" },
        { key: "wastage_qty", header: "Wastage" }, { key: "consumed_qty", header: "Used" }, { key: "unit_symbol", header: "Unit" },
        { key: "unit_cost", header: "Unit cost" }, { key: "total_cost", header: "Cost of used" },
      ]}
      totals={[{ key: "total_cost", label: "TOTAL MATERIAL COST", format: fmt }]}
    />
  );
}
