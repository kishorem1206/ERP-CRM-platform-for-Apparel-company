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
