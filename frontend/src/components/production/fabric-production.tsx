/** Yarn to Fabric Production: shared types and small bits. */
import api from "@/lib/api";

export const FP_ACCENT = "#0F78FF";

export interface FPProcess {
  id: string; seq: number; process_name: string; process_master_id: string | null; mode: "internal" | "external"; vendor_id: string | null; vendor_name: string | null;
  input_qty: string | null; input_unit: string | null; output_qty: string | null; output_unit: string | null;
  wastage_qty: string | null; rejected_qty: string | null; tolerance_pct: string | null; rate: string | null; cost: string | null;
  start_date: string | null; completed_date: string | null; status: "pending" | "in_process" | "completed" | "skipped";
  remarks: string | null; warning: string | null;
}
export interface FPInput {
  id: string; product_id: string; product_name: string | null; inventory_lot_id: string | null; lot_number: string | null;
  warehouse_name: string | null; quantity: string; returned_qty: string; unit_cost: string; total_cost: string; issue_date: string;
}
export interface FabricProduction {
  id: string; production_number: string; status: "draft" | "in_process" | "completed" | "cancelled";
  product_id: string; product_name: string | null; variant_id: string | null; sku: string | null;
  gsm: string | null; dia: string | null; colour: string | null; knit_type: string | null; planned_output_qty: string | null;
  output_warehouse_id: string | null; output_warehouse_name: string | null; start_date: string | null; completed_date: string | null;
  yarn_issued_qty: string; yarn_cost: string; process_cost: string; other_cost: string; total_cost: string | null;
  cost_per_unit: string | null; output_qty: string | null; rejected_qty: string | null; wastage_qty: string | null;
  output_lot_id: string | null; output_lot_number: string | null; quality_status: string | null; notes: string | null;
  production_lot_id: string | null; production_lot_number: string | null;
  processes: FPProcess[]; inputs?: FPInput[]; yarn_plans?: FPYarnPlan[];
  /** "simple" = the older one-fabric steps; "staged" = style → knitting → dyeing per colour/dia → compacting → GRN. */
  workflow?: "simple" | "staged"; style_id?: string | null; style_code?: string | null; style_name?: string | null;
  stage_summary?: { fabrics: number; knitting: number; colours: number; received: number } | null;
  fabrics?: StagedFabric[]; po_yarns?: StagedPoYarn[]; knitting?: StagedKnitting[]; dyeing_lines?: StagedDyeingLine[];
  receipts?: StagedReceipt[]; totals?: StagedTotals;
}

type Num = string | null;
interface VendorRef { vendor_id: string | null; vendor_name: string | null; vendor_address: string | null }
export interface StagedFabric {
  id: string; seq: number; style_fabric_id: string | null; product_id: string; product_name: string | null; product_code: string | null;
  planned_qty: Num; gsm: Num; knit_dia: Num; finish_dia: Num; notes: string | null;
  greige_kg: string; sent_to_dyeing_kg: string; greige_balance_kg: string;
}
export interface StagedPoYarn {
  id: string; purchase_order_id: string; po_number: string | null; po_item_id: string; product_id: string; product_name: string | null;
  delivered_to_vendor_id: string | null; delivered_to_name: string | null; delivered_to_address: string | null;
  quantity: string; unit_cost: string; total_cost: string; delivery_date: string | null; notes: string | null;
}
export interface StagedKnitting extends VendorRef {
  id: string; production_fabric_id: string; fabric_name: string | null; entry_date: string | null; texture: string | null; loop_length: string | null;
  gsm: Num; dia: Num; yarn_kg: Num; greige_kg: string; knitting_loss_kg: Num; rate: Num; cost: Num; notes: string | null;
}
export interface StagedCompacting extends VendorRef {
  id: string; sent_date: string | null; received_date: string | null; sent_kg: string; received_kg: Num; wastage_kg: Num;
  rate: Num; cost: Num; notes: string | null; status: "received" | "at_compacting";
}
export interface StagedCost {
  share_pct: string; yarn_cost: string; knitting_cost: string; dyeing_cost: string; extra_roll_cost: string; compacting_cost: string;
  total_cost: string; compacting_sent_kg: string; compacting_received_kg: Num; compacting_wastage_kg: Num; compacting_pending: boolean; ready_kg: Num;
}
export interface StagedDyeingLine extends VendorRef {
  id: string; production_fabric_id: string; fabric_name: string | null; colour_id: string; colour: string; dia: Num;
  sent_date: string | null; received_date: string | null; input_kg: string; output_kg: Num; dyeing_loss_kg: Num; rate: Num; cost: Num; notes: string | null;
  extra_rolls: { id: string; product_name: string | null; lot_number: string | null; warehouse_name: string | null; quantity: string; unit_cost: string; total_cost: string; issue_date: string }[];
  compacting: StagedCompacting[]; cost_breakup: StagedCost;
  status: "at_dyeing" | "at_compacting" | "ready" | "received"; grn_number: string | null; received_kg: Num; unit_cost: Num;
}
export interface StagedReceipt {
  id: string; grn_number: string; receipt_date: string; warehouse_id: string; warehouse_name: string | null; notes: string | null;
  lines: { id: string; dyeing_line_id: string; product_name: string | null; sku: string | null; received_kg: string; yarn_cost: string; knitting_cost: string;
    dyeing_cost: string; extra_roll_cost: string; compacting_cost: string; total_cost: string; unit_cost: string; inventory_lot_id: string; lot_number: string | null }[];
}
export interface StagedTotals {
  warehouse_yarn_kg: string; warehouse_yarn_cost: string; po_yarn_kg: string; po_yarn_cost: string; yarn_cost: string; knitting_cost: string;
  greige_kg: string; sent_to_dyeing_kg: string; dyeing_cost: string; extra_roll_kg: string; extra_roll_cost: string; compacting_cost: string;
  compacting_wastage_kg: string; received_kg: string; received_cost: string; yarn_knitting_not_received: string;
}
export interface FPYarnPlan {
  id: string; product_id: string | null; yarn_name: string; consumption_pct: string | null;
  planned_qty: string | null; issued_qty: string | null;
}
export interface ProcessMasterItem { id: string; name: string; used_for: string; default_planned_rate: string | null; default_tolerance_pct: string | null }

/** Fabric steps from the Process master (fabric + both). */
export const fabricProcessesQuery = {
  queryKey: ["master-processes", "fabric"],
  queryFn: async () => (await api.get("/master/processes", { params: { used_for: "fabric" } })).data.data as ProcessMasterItem[],
};

/** Vendors as picker options: name, with the address underneath so the right branch is chosen. */
export const vendorAddressQuery = {
  queryKey: ["vendors", "with-address"],
  queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 500, active_only: false } })).data.data as {
    id: string; name: string; is_active?: boolean; address_line1: string | null; address_line2: string | null; city: string | null; state: string | null; pincode: string | null;
  }[],
};
export const vendorLine = (v: { address_line1: string | null; address_line2: string | null; city: string | null; state: string | null; pincode: string | null }) =>
  [v.address_line1, v.address_line2, v.city, [v.state, v.pincode].filter(Boolean).join(" ")].filter(Boolean).join(", ");

export const STATUS_LABEL: Record<string, string> = {
  draft: "Planned", in_process: "In process", completed: "Completed", cancelled: "Cancelled",
  pending: "Not started", skipped: "Skipped",
};

export function StatusPill({ status }: { status: string }) {
  const tone = status === "completed" ? { background: "#0F78FF18", color: "#0049A7" }
    : status === "cancelled" || status === "skipped" ? { background: "hsl(var(--muted))", color: "hsl(var(--muted-foreground))" }
    : status === "in_process" ? { background: "#8174F518", color: "#5B4FD6" } : { background: "hsl(var(--muted))", color: "hsl(var(--foreground))" };
  return <span className="inline-block text-[11px] font-semibold px-2 py-0.5 rounded" style={tone}>{STATUS_LABEL[status] ?? status}</span>;
}

export const fpQty = (v: string | number | null | undefined, unit = "kg") =>
  v == null || v === "" ? "—" : `${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${unit}`;
export const fpInr = (v: string | number | null | undefined) =>
  v == null || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v));
