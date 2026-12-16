"use client";

import Link from "next/link";
import { ReportPage } from "@/components/reports/report-page";
import { usePermissions } from "@/lib/permissions";
import { KIND_LABELS, type ProductKind } from "@/lib/product-kinds";
import { Column } from "@/components/shared/data-table";

type Row = {
  id: string; product_name: string | null; sku: string | null; lot_number: string; material_type: string; supplier_name: string;
  invoice_number: string | null; invoice_date: string | null; unit_cost: string | null;
  lot_date: string; received_qty: string; unit_symbol: string | null;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const kind = (t: string) => KIND_LABELS[t as ProductKind] ?? t;
const MATERIAL_TYPE_OPTIONS = Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label }));

const baseColumns: Column<Row>[] = [
  {
    key: "lot_number", header: "Lot #", sortable: true,
    render: (r) => <Link href={`/inventory/lots/${r.id}`} className="font-medium text-primary hover:underline">{r.lot_number}</Link>,
  },
  { key: "material_type", header: "Material", render: (r) => kind(r.material_type) },
  { key: "product_name", header: "Product", render: (r) => r.product_name ?? "—", sortable: true },
  { key: "sku", header: "SKU", render: (r) => r.sku ?? "—" },
  { key: "supplier_name", header: "Supplier", sortable: true },
  { key: "lot_date", header: "Received", sortable: true },
  { key: "invoice_number", header: "Invoice #", render: (r) => r.invoice_number ?? "—" },
  {
    key: "received_qty", header: "Received Qty",
    render: (r) => `${Number(r.received_qty).toLocaleString("en-IN")} ${r.unit_symbol ?? ""}`,
  },
];
const costColumn: Column<Row> = { key: "unit_cost", header: "Unit Cost", render: (r) => (r.unit_cost ? fmt(r.unit_cost) : "—") };

export default function MaterialLotRegisterPage() {
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / INVENTORY"
      title="Material Lot Register"
      description="Every batch received: material, product, supplier, invoice and quantity, by the date it was received."
      queryKey="report-material-lot-register"
      endpoint="/reports/material-lot-register"
      filters={[{ key: "material_type", label: "Material", options: MATERIAL_TYPE_OPTIONS }]}
      columns={showValue ? [...baseColumns, costColumn] : baseColumns}
      csvColumns={[
        { key: "lot_number", header: "Lot #" }, { key: "material_type", header: "Material" },
        { key: "product_name", header: "Product" }, { key: "sku", header: "SKU" },
        { key: "supplier_name", header: "Supplier" }, { key: "lot_date", header: "Received" },
        { key: "invoice_number", header: "Invoice #" }, { key: "received_qty", header: "Received Qty" },
        { key: "unit_symbol", header: "Unit" },
        ...(showValue ? [{ key: "unit_cost", header: "Unit Cost" }] : []),
      ]}
    />
  );
}
