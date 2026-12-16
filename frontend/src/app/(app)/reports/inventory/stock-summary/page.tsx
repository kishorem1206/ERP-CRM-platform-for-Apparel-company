"use client";

import { ReportPage } from "@/components/reports/report-page";
import { usePermissions } from "@/lib/permissions";
import { KIND_LABELS, type ProductKind } from "@/lib/product-kinds";
import { Column } from "@/components/shared/data-table";
import { useWarehouseOptions, useCategoryOptions } from "@/components/reports/filter-sources";

type Row = {
  product_id: string; variant_id: string | null; product_name: string; product_code: string; product_type: string; category_name: string | null;
  warehouse_name: string; unit_symbol: string; balance: string; stock_value: string | null;
};

const fmt = (v: unknown) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

const kind = (t: string) => KIND_LABELS[t as ProductKind] ?? t;
const PRODUCT_TYPE_OPTIONS = Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label }));

const baseColumns: Column<Row>[] = [
  { key: "product_name", header: "Product", sortable: true },
  { key: "product_code", header: "SKU" },
  { key: "product_type", header: "Type", render: (r) => kind(r.product_type) },
  { key: "category_name", header: "Category", render: (r) => r.category_name ?? "—" },
  { key: "warehouse_name", header: "Warehouse", sortable: true },
  { key: "balance", header: "Balance", render: (r) => `${Number(r.balance).toLocaleString("en-IN")} ${r.unit_symbol}`, sortable: true },
];
const valueColumn: Column<Row> = { key: "stock_value", header: "Stock Value", render: (r) => fmt(r.stock_value), sortable: true };

export default function StockSummaryPage() {
  const warehouses = useWarehouseOptions();
  const categories = useCategoryOptions();
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  return (
    <ReportPage<Row>
      breadcrumb="REPORTS / INVENTORY"
      title="Stock Summary"
      description={showValue ? "Current stock and its value by SKU and warehouse (the same figures as the Stock page)." : "Current stock by SKU and warehouse."}
      queryKey="report-stock-summary"
      endpoint="/reports/stock-summary"
      dateRange={false}
      filters={[
        { key: "warehouse_id", label: "Warehouse", options: warehouses, width: "200px" },
        { key: "category_id", label: "Category", options: categories },
        { key: "product_type", label: "Type", options: PRODUCT_TYPE_OPTIONS },
      ]}
      columns={showValue ? [...baseColumns, valueColumn] : baseColumns}
      csvColumns={[
        { key: "product_name", header: "Product" }, { key: "product_code", header: "SKU" },
        { key: "product_type", header: "Type" }, { key: "category_name", header: "Category" },
        { key: "warehouse_name", header: "Warehouse" }, { key: "balance", header: "Balance" },
        { key: "unit_symbol", header: "Unit" },
        ...(showValue ? [{ key: "stock_value", header: "Stock Value" }] : []),
      ]}
      totals={showValue ? [{ key: "stock_value", label: "TOTAL STOCK VALUE", format: fmt }] : []}
    />
  );
}
