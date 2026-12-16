"use client";

import { useMemo } from "react";
import { ReportPage } from "@/components/reports/report-page";
import { usePermissions } from "@/lib/permissions";
import { Column } from "@/components/shared/data-table";
import { useProductOptions, useWarehouseOptions } from "@/components/reports/filter-sources";

type Row = {
  transaction_type: string; product_id: string; warehouse_id: string;
  product_name?: string | null; sku?: string | null; warehouse_name?: string | null;
  quantity: string; unit_cost: string; total_cost: string; direction: number;
  transaction_date: string; material_type: string;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

// The movement types the ledger records (same names as the Transaction Log).
const TYPE_LABEL: Record<string, string> = {
  stock_in: "Stock In", stock_out: "Stock Out", transfer_in: "Transfer In", transfer_out: "Transfer Out",
  adjustment: "Adjustment", receipt: "Receipt", batch_split: "Batch Split",
};
const TXN_TYPE_OPTIONS = Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label }));

export default function StockMovementPage() {
  const products = useProductOptions();
  const warehouses = useWarehouseOptions();
  const { can } = usePermissions();
  const showValue = can("inventory.value");

  const productMap = useMemo(() => new Map(products.map((p) => [p.value, p.label])), [products]);
  const warehouseMap = useMemo(() => new Map(warehouses.map((w) => [w.value, w.label])), [warehouses]);

  const columns: Column<Row>[] = [
    { key: "transaction_date", header: "Date", sortable: true },
    { key: "transaction_type", header: "Type", render: (r) => TYPE_LABEL[r.transaction_type] ?? r.transaction_type.replace(/_/g, " ") },
    { key: "product_id", header: "Product", render: (r) => r.product_name ?? productMap.get(r.product_id) ?? "—" },
    { key: "sku", header: "SKU", render: (r) => r.sku ?? "—" },
    { key: "warehouse_id", header: "Warehouse", render: (r) => r.warehouse_name ?? warehouseMap.get(r.warehouse_id) ?? "—" },
    {
      key: "quantity", header: "Qty",
      render: (r) => (
        <span style={{ color: r.direction > 0 ? "#0049A7" : "#1D0DB0" }}>
          {r.direction > 0 ? "+" : "−"}{Number(r.quantity).toLocaleString("en-IN")}
        </span>
      ),
      sortable: true,
    },
    ...(showValue ? [
      { key: "unit_cost", header: "Unit Cost", render: (r: Row) => fmt(r.unit_cost) },
      { key: "total_cost", header: "Total Cost", render: (r: Row) => fmt(r.total_cost), sortable: true },
    ] as Column<Row>[] : []),
  ];

  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / INVENTORY"
      title="Stock Movement Ledger"
      description="Every inventory transaction — receipts, issues, transfers, and adjustments."
      queryKey="report-stock-movement"
      endpoint="/inventory/transactions"
      paged
      filters={[
        { key: "product_id", label: "Product", options: products, width: "200px" },
        { key: "warehouse_id", label: "Warehouse", options: warehouses },
        { key: "transaction_type", label: "Type", options: TXN_TYPE_OPTIONS },
      ]}
      columns={columns}
      csvColumns={[
        { key: "transaction_date", header: "Date" },
        { key: "transaction_type", header: "Type" },
        { key: "product_name", header: "Product" },
        { key: "sku", header: "SKU" },
        { key: "warehouse_name", header: "Warehouse" },
        { key: "direction", header: "In (1) / Out (-1)" },
        { key: "quantity", header: "Qty" },
        ...(showValue ? [{ key: "unit_cost", header: "Unit Cost" }, { key: "total_cost", header: "Total Cost" }] : []),
      ]}
    />
  );
}
