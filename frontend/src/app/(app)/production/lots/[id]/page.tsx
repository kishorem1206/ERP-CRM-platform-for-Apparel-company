"use client";
import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useIsFetching, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft, Pencil, Plus, X, ChevronRight, Truck, Trash2, RotateCcw, Inbox, Download, FileText,
  Flame, Printer, Shirt, CircleDot, Sparkles, Droplets, CheckCircle2, Wind, Package, MoreHorizontal, Scissors, Flag,
} from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { LotFabricAllocation } from "@/components/production/lot-fabric-allocation";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useCreateMaster } from "@/lib/use-create-master";
import { useVendorTypeLabel } from "@/lib/vendor-types";
import { CostBasisPicker, basisPreview, basisText, rateLabel, tdsSplit, type CostBasis } from "@/components/production/cost-basis";
import { DatePicker, todayString } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";
import { styleLabel } from "@/lib/style-label";
import { LotDispatchList, SendEarlyModal, SkuProgressTable } from "@/components/production/lot-send-early";
import { StageSubProcesses, type StageSubProcess } from "@/components/production/stage-sub-processes";

const INDIGO = "#0049A7";
const inputCls =
  "w-full rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

const STATUS_HEX: Record<string, string> = {
  cutting: "#8174F5", checking: "#A096F7", packing: "#0F78FF",
  completed: "#0F78FF", cancelled: "#1D0DB0",
};
const STATUS_FLOW: Record<string, string> = {
  cutting: "checking", checking: "packing", packing: "completed",
};
const STAGE_STATUS_HEX: Record<string, string> = {
  pending: "#94A3B8", in_progress: "#0049A7", completed: "#0F78FF", skipped: "#94A3B8",
};

/** A stage that's done for flow purposes: finished, or bypassed. */
const stageDone = (s: { status: string }) => s.status === "completed" || s.status === "skipped";
/** The nearest earlier stage that actually ran (skipped ones pass nothing of their own). */
const prevWorkedStage = (stages: Stage[], idx: number): Stage | null => {
  for (let i = idx - 1; i >= 0; i--) if (stages[i].status !== "skipped") return stages[i];
  return null;
};

function StatusBadge({ status }: { status: string }) {
  const color = STATUS_HEX[status] ?? STAGE_STATUS_HEX[status] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

const boxesLabel = (qty: number, perBox: number | null) => {
  if (!perBox || perBox <= 0 || qty <= 0) return null;
  const full = Math.floor(qty / perBox);
  const rem = qty % perBox;
  return rem
    ? `${full + 1} boxes (${full} × ${perBox} + ${rem})`
    : `${full} boxes (${full} × ${perBox})`;
};

const INR = (v: number) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

interface Size { id: string; name: string }
interface LotSize { id: string; size_id: string; planned_qty: number; cut_qty: number; sewn_qty: number; finished_qty: number }
interface StageEntry {
  id: string; entry_date: string; pieces_in: number; pieces_out: number; rejected: number; missing: number;
  balance_kg: number | null; balance_action: "return" | "waste" | null;
  input_weight_kg: number | null; output_weight_kg: number | null; wastage_kg: number | null; recoverable_kg: number | null;
  operator: string | null; machine: string | null; notes: string | null;
}
interface StageChallan {
  id: string; challan_number: string; vendor_id: string | null; worker_id: string | null;
  out_date: string; out_qty: number;
  in_date: string | null; in_qty: number | null; rejected_qty: number | null; missing_qty: number | null; pending_qty: number;
  expected_return_days: number | null;
  status: string; bill_amount: number | null; bill_received: boolean;
  bill_received_date: string | null; notes: string | null;
}
interface Stage {
  id: string; stage_type: string; stage_name: string; planned_qty: number | null;
  input_qty: number; output_qty: number; sent_qty: number; received_qty: number; accepted_qty: number;
  rejected_qty: number; rework_qty: number; missing_qty: number; status: string; skip_reason: string | null;
  assignment_type: string | null; vendor_id: string | null; worker_id: string | null;
  rate_per_pc: number | null; bill_amount: number | null; notes: string | null;
  tolerance_pct: number | null; input_unit: string | null; output_unit: string | null; conversion_rule: string | null;
  min_rate: number | null; max_rate: number | null; planned_rate: number | null;
  input_weight_kg: number | null; output_weight_kg: number | null; wastage_kg: number | null; recoverable_kg: number | null;
  variance_kg: number | null; permitted_tolerance_kg: number | null; within_tolerance: boolean | null;
  weight_per_piece: number | null; effective_rate_per_kg: number | null;
  operations: { name: string; planned_rate: number | null; estimated_cost_share: number | null }[];
  sub_processes: StageSubProcess[]; rate_from_sub_processes: boolean;
  sizes: StageSize[];
  completion_warnings: string[];
  entries: StageEntry[]; challans: StageChallan[];
}
interface Worker { id: string; name: string; role_title: string | null }
interface StageSize {
  id: string; size_id: string; input_qty: number; accepted_qty: number;
  rejected_qty: number; rework_qty: number; pending_qty: number; defect_reason: string | null;
}
interface LotAdditionalCost {
  id: string; cost_type: string; description: string;
  planned_amount: number | null; actual_amount: number | null;
  basis: string | null; rate: number | null; tds_pct: number | string | null; party_vendor_id: string | null; notes: string | null;
}
interface LotTrim {
  id: string; trim_name: string; category: string | null; trim_type: string | null; stage_id: string | null; unit: string | null;
  planned_qty: number | null; actual_qty: number | null; notes: string | null;
}
interface LotPackingMaterial {
  id: string; material_name: string; product_name: string | null; consumption_stage: string | null; unit: string | null;
  planned_qty: number | null; actual_qty: number | null; notes: string | null; size_id?: string | null; size_name?: string | null;
}
interface FabricProcessing {
  id: string; process_type: string; vendor_id: string | null;
  in_date: string; input_kg: number; out_date: string | null; output_kg: number | null;
  gain_loss_kg: number | null; rate_per_kg: number | null; bill_amount: number | null;
  status: string; notes: string | null;
}
interface LotCostDetail { name: string; sku: string | null; quantity: number | string; unit: string | null; unit_cost: number | string | null; amount: number | string }
interface LotCostComponent {
  name: string; planned_amount: number | null; actual_amount: number | null;
  variance_amount: number | null; variance_pct: number | null; note: string | null;
  /** The materials behind a Fabric / Trims / Packing row. */
  details?: LotCostDetail[];
}
interface LotCostSummary {
  components: LotCostComponent[]; total_planned: number | null; total_actual: number;
  first_quality_qty: number; rejected_qty: number; total_output_qty: number; yield_pct: number | null;
  cost_per_first_quality_piece: number | null; target_price: number | null;
  target_revenue: number | null; expected_margin_pct: number | null;
  actual_selling_price_per_piece: number | null; selling_price_source: string | null;
  actual_revenue: number | null; profit_per_piece: number | null; actual_profit: number | null;
  gross_margin_pct: number | null; is_final: boolean; missing_rate_warnings: string[];
  /** Pieces sent early (before the lot closed) and what they were sold for. */
  dispatched_qty?: number | string; dispatched_revenue?: number | string;
}
interface LotDetail {
  id: string; lot_number: string; style_id: string | null; style_name: string | null; style_code?: string | null; style_product_id?: string | null;
  customer_id: string | null; order_ref: string | null; planned_qty: number; actual_qty: number;
  colour_id: string | null; planned_weight_kg: number | null; actual_weight_kg: number | null;
  delivery_date: string | null; season: string | null; target_sp: number | null;
  actual_selling_price: number | null; pieces_per_box: number | null; status: string;
  notes: string | null; final_output_unit: string | null; style_version: number | null;
  closed_at: string | null; closed_early_reason: string | null;
  sizes: LotSize[]; stages: Stage[]; additional_costs: LotAdditionalCost[];
  trims: LotTrim[]; packing_materials: LotPackingMaterial[]; boxes_required: number | null;
  fabric_blockers: string[];
  fabric_processing: FabricProcessing[]; cost_summary: LotCostSummary;
  part_colours: LotPartColour[];
}
interface LotPartColour {
  id: string; style_part_name: string | null; colour_id: string | null; colour_name: string | null;
  sizes: { size_id: string; planned_qty: number; weight_g: string | number | null }[];
}
interface MISItem {
  id: string; product_id: string; product_name: string | null; unit_abbreviation: string | null;
  issued_qty: number; total_cost: number; excess_qty: number | null;
  used_qty: number | null; returned_qty: number | null; wastage_qty: number | null; return_notes: string | null;
}
interface MISRow { id: string; issue_number: string; issue_date: string; status: string; items: MISItem[] }
interface LotMaterial {
  id: string; product_id: string; product_name: string; product_code: string | null; product_type: string;
  unit_id: string | null; unit_abbreviation: string | null;
  planned_qty: string | null; per_piece_qty: string | null; issued_qty: string; balance_qty: string | null; notes: string | null;
}
interface OutputRow { id: string; output_number: string; output_date: string; quantity: number; rejected_qty: number | null; unit_cost: number; total_cost: number; sku?: string | null; product_name?: string | null; warehouse_name?: string | null; cost_is_manual?: boolean }
interface MistakeLog {
  id: string; stage_id: string | null; stage_name: string | null; process_name: string | null;
  staff_id: string | null; staff_name: string | null; resolved_staff_name: string | null;
  mistake_date: string; description: string; problem_type: string | null; action_taken: string | null;
}
interface BomLine {
  id: string; category: string; name: string; style_part_name: string | null; colour_name: string | null;
  unit: string | null; required_qty: number | null; available_qty: number | null; shortage_qty: number | null;
  is_informational: boolean; notes: string | null;
}
interface LotBom {
  production_lot_id: string; lot_number: string;
  yarn: BomLine[]; fabric: BomLine[]; trims: BomLine[]; packing_materials: BomLine[];
  total_lines: number; shortage_lines: number;
}
interface StageSummaryBucket {
  stage_type: string; label: string;
  input_qty: number; accepted_qty: number; rejected_qty: number; rework_qty: number; pending_qty: number;
}
interface AuditEntry {
  id: string; entity_type: string; action: string; field_name: string | null;
  old_value: string | null; new_value: string | null; changed_by_name: string | null; changed_at: string;
}
interface LotProductionSummary {
  production_lot_id: string; lot_number: string; planned_qty: number;
  cut_qty: number; checked_qty: number; accepted_qty: number; packed_qty: number;
  rejected_qty: number; rework_qty: number; remaining_qty: number;
  buckets: StageSummaryBucket[];
}

function Card({ title, subtitle, action, children }: { title: string; subtitle?: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="bg-card border border-border rounded-2xl overflow-hidden">
      <div className="px-6 py-4 border-b border-border flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>}
        </div>
        {action}
      </div>
      <div className="p-6">{children}</div>
    </section>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="text-sm text-muted-foreground">{text}</p>;
}

// ── Edit Lot Modal ────────────────────────────────────────────────────────────
function EditLotModal({ lot, onClose }: { lot: LotDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const [deliveryDate, setDeliveryDate] = useState(lot.delivery_date ?? "");
  const [season, setSeason] = useState(lot.season ?? "");
  const [targetSp, setTargetSp] = useState(lot.target_sp != null ? String(lot.target_sp) : "");
  const [notes, setNotes] = useState(lot.notes ?? "");
  const [piecesPerBox, setPiecesPerBox] = useState(lot.pieces_per_box != null ? String(lot.pieces_per_box) : "");

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/lots/${lot.id}`, {
        pieces_per_box: piecesPerBox ? Number(piecesPerBox) : null,
        delivery_date: deliveryDate || null,
        season: season || null,
        target_sp: targetSp ? Number(targetSp) : null,
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lot.id] });
      qc.invalidateQueries({ queryKey: ["production-lots"] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not save the lot.")),
  });

  return (
    <ModalShell maxWidth="max-w-md" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Edit Lot</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Delivery Date</label>
            <DatePicker value={deliveryDate} onChange={(v) => setDeliveryDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Season</label>
            <input className={inputCls} placeholder="e.g. SS26" maxLength={50} value={season} onChange={(e) => setSeason(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Target Selling Price (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={targetSp} onChange={(e) => setTargetSp(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Pieces per Box</label>
          <input type="number" min="1" className={inputCls} value={piecesPerBox} onChange={(e) => setPiecesPerBox(e.target.value)} placeholder="e.g. 12" />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save Changes"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Edit Stage Modal ───────────────────────────────────────────────────────────
function EditStageModal({ stage, lotId, onClose }: { stage: Stage; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [ratePerPc, setRatePerPc] = useState(stage.rate_per_pc != null ? String(stage.rate_per_pc) : "");
  const [sentQty, setSentQty] = useState(String(stage.sent_qty));
  const [receivedQty, setReceivedQty] = useState(String(stage.received_qty));
  const [rejectedQty, setRejectedQty] = useState(String(stage.rejected_qty));
  const [notes, setNotes] = useState(stage.notes ?? "");
  const [err, setErr] = useState<string | null>(null);
  const isAssigned = !!stage.assignment_type;

  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/stages/${stage.id}`, {
        // A rate made of sub-process rates is changed there, not here.
        ...(stage.rate_from_sub_processes ? {} : { rate_per_pc: ratePerPc ? Number(ratePerPc) : null }),
        ...(isAssigned
          ? { sent_qty: Number(sentQty) || 0, received_qty: Number(receivedQty) || 0, rejected_qty: Number(rejectedQty) || 0 }
          : {}),
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onError: (e: unknown) => setErr(parseApiError(e, "Failed to save")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Edit — {stage.stage_name}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Rate per Piece (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={ratePerPc} onChange={(e) => setRatePerPc(e.target.value)}
            disabled={stage.rate_from_sub_processes} aria-label="Rate per Piece" />
          {stage.rate_from_sub_processes && (
            <p className="text-[11px] text-muted-foreground mt-1">This is the total of the stage&apos;s sub-process rates; change those on the stage.</p>
          )}
          {stage.planned_rate != null && (
            <p className="text-[11px] text-muted-foreground mt-1">Style's planned rate: {INR(stage.planned_rate)}</p>
          )}
        </div>
        {isAssigned && (
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Sent OUT</label>
              <input type="number" min="0" className={inputCls} value={sentQty} onChange={(e) => setSentQty(e.target.value)} />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">First Quality</label>
              <input type="number" min="0" className={inputCls} value={receivedQty} onChange={(e) => setReceivedQty(e.target.value)} />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Rejected</label>
              <input type="number" min="0" className={inputCls} value={rejectedQty} onChange={(e) => setRejectedQty(e.target.value)} />
            </div>
          </div>
        )}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {err && <p className="text-xs text-[#1D0DB0]">{err}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setErr(null); mut.mutate(); }}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Record Actual Additional Cost Modal ───────────────────────────────────────
// ── Edit Selling Price Modal ───────────────────────────────────────────────────
function EditSellingPriceModal({ lot, onClose }: { lot: LotDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const [price, setPrice] = useState(lot.actual_selling_price != null ? String(lot.actual_selling_price) : "");

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: (value: number | null) =>
      api.patch(`/production/lots/${lot.id}`, { actual_selling_price: value }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lot.id] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not save the selling price.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Selling Price / Piece</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Actual Selling Price (₹ / piece)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={price} onChange={(e) => setPrice(e.target.value)} autoFocus />
          <p className="text-[11px] text-muted-foreground mt-1">
            Once set, this is used as the actual selling price for this lot (ahead of any sales order or product MRP),
            and is applied to the produced product&apos;s MRP in Inventory.
          </p>
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        {lot.actual_selling_price != null && (
          <button
            onClick={() => mut.mutate(null)}
            disabled={mut.isPending}
            className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors mr-auto"
          >
            Clear
          </button>
        )}
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate(price ? Number(price) : null)}
          disabled={mut.isPending || !price}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Add Additional Cost / Agent Commission Modal ──────────────────────────────
function AddLotCostModal({ lotId, pieces, sellingPrice, onClose }: {
  lotId: string; pieces: number; sellingPrice: number | null; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [costType, setCostType] = useState<"additional" | "agent_commission">("additional");
  const [description, setDescription] = useState("");
  const [basis, setBasis] = useState<CostBasis>("lumpsum");
  const [planned, setPlanned] = useState("");
  const [tdsPct, setTdsPct] = useState("");
  const [actual, setActual] = useState("");
  const [partyVendorId, setPartyVendorId] = useState("");
  const { data: agentVendors } = useQuery({
    queryKey: ["vendors", "agent"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { vendor_type: "agent", page_size: 200 } })).data.data as { id: string; name: string; is_active?: boolean }[],
  });
  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () => api.post(`/production/lots/${lotId}/additional-costs`, {
      cost_type: costType, description: description.trim(),
      basis, rate: planned ? Number(planned) : undefined,
      tds_pct: tdsPct ? Number(tdsPct) : undefined,
      actual_amount: actual ? Number(actual) : undefined,
      party_vendor_id: costType === "agent_commission" && partyVendorId ? partyVendorId : undefined,
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["production-lot", lotId] }); onClose(); },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not add this cost.")),
  });
  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Add Cost</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-6 space-y-4">
        <div className="flex gap-2">
          {(["additional", "agent_commission"] as const).map((t) => (
            <button key={t} type="button" onClick={() => setCostType(t)}
              className="flex-1 px-3 py-2 rounded-full border text-sm font-medium"
              style={costType === t ? { borderColor: INDIGO, background: `${INDIGO}12`, color: INDIGO } : { borderColor: "hsl(var(--border))" }}>
              {t === "additional" ? "Additional Cost" : "Agent Commission"}
            </button>
          ))}
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Description</label>
          <input className={inputCls} value={description} maxLength={200} onChange={(e) => setDescription(e.target.value)} placeholder="e.g. Freight" autoFocus />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Charged as</label>
          <CostBasisPicker value={basis} onChange={setBasis} accent={INDIGO} />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">{basis === "lumpsum" ? "Planned (₹)" : rateLabel(basis)}</label>
            <input type="number" step="0.01" min="0" className={inputCls} value={planned} onChange={(e) => setPlanned(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Actual (₹)</label>
            <input type="number" min="0" step="0.01" className={inputCls} value={actual} onChange={(e) => setActual(e.target.value)} />
          </div>
        </div>
        {planned && <p className="text-[11px] text-muted-foreground -mt-2">{basisPreview(basis, planned, pieces, sellingPrice)}</p>}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">TDS % (held back when paying)</label>
          <input type="number" step="0.01" min="0" max="100" className={inputCls} value={tdsPct}
            onChange={(e) => setTdsPct(e.target.value)} placeholder="e.g. 1" />
        </div>
        {costType === "agent_commission" && (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Agent</label>
            <SearchableSelect clearable
              value={partyVendorId}
              onChange={setPartyVendorId}
              placeholder="Select Agent"
              accent={INDIGO}
              options={(agentVendors ?? []).filter((v) => v.is_active !== false).map((v) => ({ value: v.id, label: v.name }))}
            />
          </div>
        )}
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">Cancel</button>
        <button onClick={() => mut.mutate()} disabled={mut.isPending || !description.trim()}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold disabled:opacity-50" style={{ background: INDIGO }}>
          {mut.isPending ? "Saving…" : "Add"}
        </button>
      </div>
    </ModalShell>
  );
}

/** "2026-12-15" → "15 Dec 2026" (read as a local date, so it never shifts a day). */
function fmtDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/** 850 g → "850 g", 12500 g → "12.5 kg". */
function fmtWeight(grams: number): string {
  return grams >= 1000
    ? `${(grams / 1000).toLocaleString("en-IN", { maximumFractionDigits: 2 })} kg`
    : `${grams.toLocaleString("en-IN", { maximumFractionDigits: 1 })} g`;
}

function RecordActualCostModal({ cost, lotId, onClose }: { cost: LotAdditionalCost; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [actualAmount, setActualAmount] = useState(cost.actual_amount != null ? String(cost.actual_amount) : "");
  const [tdsPct, setTdsPct] = useState(cost.tds_pct != null ? String(Number(cost.tds_pct)) : "");
  const [notes, setNotes] = useState(cost.notes ?? "");

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/lots/additional-costs/${cost.id}`, {
        actual_amount: actualAmount ? Number(actualAmount) : null,
        tds_pct: tdsPct ? Number(tdsPct) : null,
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not save the actual cost.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Record Actual — {cost.description}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Actual Amount (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={actualAmount} onChange={(e) => setActualAmount(e.target.value)} />
          {cost.planned_amount != null && (
            <p className="text-[11px] text-muted-foreground mt-1">Planned amount: {INR(cost.planned_amount)}</p>
          )}
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">TDS %</label>
          <input type="number" step="0.01" min="0" max="100" className={inputCls} value={tdsPct} onChange={(e) => setTdsPct(e.target.value)} placeholder="e.g. 1" />
          {tdsPct && (actualAmount || cost.planned_amount != null) && (
            <p className="text-[11px] text-muted-foreground mt-1">
              {tdsSplit(actualAmount ? Number(actualAmount) : Number(cost.planned_amount), tdsPct)}
            </p>
          )}
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Record MIS Return Modal (Used / Returned / Wastage) ────────────────────────
function RecordMISReturnModal({ item, lotId, onClose }: { item: MISItem; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [usedQty, setUsedQty] = useState(item.used_qty != null ? String(item.used_qty) : "");
  const [returnedQty, setReturnedQty] = useState(item.returned_qty != null ? String(item.returned_qty) : "");
  const [wastageQty, setWastageQty] = useState(item.wastage_qty != null ? String(item.wastage_qty) : "");
  const [notes, setNotes] = useState(item.return_notes ?? "");
  const [error, setError] = useState("");

  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/mis/items/${item.id}/return`, {
        used_qty: usedQty ? Number(usedQty) : null,
        returned_qty: returnedQty ? Number(returnedQty) : null,
        wastage_qty: wastageQty ? Number(wastageQty) : null,
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      qc.invalidateQueries({ queryKey: ["lot-materials", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to record return")),
  });

  const total = (Number(usedQty) || 0) + (Number(returnedQty) || 0) + (Number(wastageQty) || 0);

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Record Return — {item.product_name ?? "Material"}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <p className="text-[11px] text-muted-foreground">
          Issued {item.issued_qty} {item.unit_abbreviation ?? ""} — Used + Returned + Wastage must not exceed this.
          Returned quantity flows back into real inventory.
        </p>
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Used</label>
            <input type="number" min="0" step="0.0001" className={inputCls} value={usedQty} onChange={(e) => setUsedQty(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Returned</label>
            <input type="number" min="0" step="0.0001" className={inputCls} value={returnedQty} onChange={(e) => setReturnedQty(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Wastage</label>
            <input type="number" min="0" step="0.0001" className={inputCls} value={wastageQty} onChange={(e) => setWastageQty(e.target.value)} />
          </div>
        </div>
        <p className={`text-[11px] ${total > item.issued_qty ? "text-[#1D0DB0]" : "text-muted-foreground"}`}>
          Total: {total} {item.unit_abbreviation ?? ""}
        </p>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Record Actual Qty Modal (Trims / Packing Materials) ───────────────────────
function RecordActualQtyModal({
  title, endpoint, item, lotId, onClose,
}: {
  title: string; endpoint: string;
  item: { id: string; planned_qty: number | null; actual_qty: number | null; notes: string | null };
  lotId: string; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [actualQty, setActualQty] = useState(item.actual_qty != null ? String(item.actual_qty) : "");
  const [notes, setNotes] = useState(item.notes ?? "");

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.patch(endpoint, {
        actual_qty: actualQty ? Number(actualQty) : null,
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not save the actual quantity.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Record Actual — {title}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Actual Qty</label>
          <input type="number" min="0" step="0.0001" className={inputCls} value={actualQty} onChange={(e) => setActualQty(e.target.value)} />
          {item.planned_qty != null && (
            <p className="text-[11px] text-muted-foreground mt-1">Planned qty: {Number(item.planned_qty).toLocaleString("en-IN")}</p>
          )}
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Add Stage Entry Modal ─────────────────────────────────────────────────────
function AddEntryModal({ stage, prevStage, lotId, onClose }: {
  stage: Stage; prevStage: Stage | null; lotId: string; onClose: () => void;
}) {
  const qc = useQueryClient();
  const today = todayString();
  // Cutting turns fabric (kg) into pieces, so it has no pieces-in of its own.
  const isCutting = stage.stage_type === "cutting";
  // What the previous stage has passed on that this stage hasn't logged yet.
  const prevOut = prevStage ? (prevStage.assignment_type ? prevStage.received_qty : prevStage.output_qty) : null;
  const suggestedIn = prevOut !== null ? Math.max(prevOut - stage.input_qty, 0) : 0;
  const [entryDate, setEntryDate] = useState(today);
  const [piecesIn, setPiecesIn] = useState(String(suggestedIn));
  const [piecesOut, setPiecesOut] = useState("0");
  const [rejected, setRejected] = useState("0");
  const [missing, setMissing] = useState("0");
  const [inputWeightKg, setInputWeightKg] = useState("");
  const [inputTouched, setInputTouched] = useState(false);
  const [balanceKg, setBalanceKg] = useState("");
  const [balanceAction, setBalanceAction] = useState<"return" | "waste">("return");
  // Fabric In for cutting starts from what's been issued to the lot (in kg)
  // and not yet cut; leftover returned to the warehouse no longer counts as cut.
  const lotMaterials = useLotMaterials(lotId);
  const issuedFabricKg = (lotMaterials.data ?? [])
    .filter((m) => m.product_type === "fabric" && ["kg", "kgs"].includes((m.unit_abbreviation ?? "").toLowerCase()))
    .reduce((sum, m) => sum + Number(m.issued_qty), 0);
  const returnedKg = stage.entries.reduce((sum, e) => sum + (e.balance_action === "return" ? Number(e.balance_kg ?? 0) : 0), 0);
  const alreadyCutKg = Number(stage.input_weight_kg ?? 0) - returnedKg;
  const fabricLeftKg = Math.max(Math.round((issuedFabricKg - alreadyCutKg) * 1000) / 1000, 0);
  useEffect(() => {
    if (isCutting && !inputTouched && lotMaterials.isSuccess && fabricLeftKg > 0) setInputWeightKg(String(fabricLeftKg));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lotMaterials.isSuccess, fabricLeftKg]);
  const usedKg = (Number(inputWeightKg) || 0) - (Number(balanceKg) || 0);
  const [outputWeightKg, setOutputWeightKg] = useState("");
  const [wastageKg, setWastageKg] = useState("");
  const [recoverableKg, setRecoverableKg] = useState("");
  const [operator, setOperator] = useState("");
  const [machine, setMachine] = useState("");
  const [error, setError] = useState("");

  const workers = useQuery({
    queryKey: ["production-workers"],
    queryFn: async () => (await api.get("/production/workers")).data.data as Worker[],
  });
  const createWorker = useCreateMaster("worker");
  // Operator is saved as the worker's name, so a new worker is selected by name.
  const createOperator = createWorker && (async (name: string) => { await createWorker(name); return name; });

  const mut = useMutation({
    mutationFn: () =>
      api.post(`/production/stages/${stage.id}/entries`, {
        entry_date: entryDate,
        pieces_in: isCutting ? 0 : Number(piecesIn) || 0,
        pieces_out: Number(piecesOut) || 0,
        rejected: Number(rejected) || 0,
        missing: Number(missing) || 0,
        input_weight_kg: inputWeightKg ? Number(inputWeightKg) : undefined,
        ...(isCutting
          ? (Number(balanceKg) > 0 ? { balance_kg: Number(balanceKg), balance_action: balanceAction } : {})
          : {
              output_weight_kg: outputWeightKg ? Number(outputWeightKg) : undefined,
              wastage_kg: wastageKg ? Number(wastageKg) : undefined,
              recoverable_kg: recoverableKg ? Number(recoverableKg) : undefined,
            }),
        operator: operator || undefined,
        machine: machine || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      // A returned leftover changes what's issued and what's in stock.
      qc.invalidateQueries({ queryKey: ["lot-materials", lotId] });
      qc.invalidateQueries({ queryKey: ["production-mis", "lot", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to log entry")),
  });

  return (
    <ModalShell maxWidth="max-w-md" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Log Entry — {stage.stage_name}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Date</label>
          <DatePicker value={entryDate} onChange={(v) => setEntryDate(v)} />
        </div>
        <div className="grid grid-cols-4 gap-2.5">
          {isCutting ? (
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Fabric In (kg)</label>
              <input type="number" min="0" step="0.001" className={inputCls} value={inputWeightKg}
                onChange={(e) => { setInputTouched(true); setInputWeightKg(e.target.value); }} />
            </div>
          ) : (
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Pieces In</label>
              <input type="number" min="0" className={inputCls} value={piecesIn} onChange={(e) => setPiecesIn(e.target.value)} />
            </div>
          )}
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Pieces Out</label>
            <input type="number" min="0" className={inputCls} value={piecesOut} onChange={(e) => setPiecesOut(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Rejected</label>
            <input type="number" min="0" className={inputCls} value={rejected} onChange={(e) => setRejected(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1" title="Pieces lost or not returned — not rejects">Missing</label>
            <input type="number" min="0" className={inputCls} value={missing} onChange={(e) => setMissing(e.target.value)} />
          </div>
        </div>
        {isCutting && lotMaterials.isSuccess && (
          <p className="-mt-2 text-[11px] text-muted-foreground">
            {issuedFabricKg <= 0
              ? "No fabric (in kg) has been issued to this lot yet — issue it under Material Issues, or type the weight."
              : fabricLeftKg > 0
                ? `Fabric In is filled from the fabric issued to this lot: ${qtyFmt(issuedFabricKg)} kg issued${alreadyCutKg > 0 ? `, ${qtyFmt(alreadyCutKg)} kg already cut` : ""}. Change it if needed.`
                : `All ${qtyFmt(issuedFabricKg)} kg issued to this lot has already been cut — issue more fabric, or type the weight.`}
          </p>
        )}
        {!isCutting && prevStage && (
          <p className="-mt-2 text-[11px] text-muted-foreground">
            Pieces In is filled from {prevStage.stage_name}&apos;s output ({prevOut} out
            {stage.input_qty > 0 ? `, ${stage.input_qty} already logged here` : ""}). Change it if needed.
          </p>
        )}
        {isCutting ? (
          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1.5">Leftover fabric (kg)</p>
            <div className="flex items-center gap-3">
              <input type="number" step="0.001" min="0" placeholder="0" className={`${inputCls} max-w-[9rem]`} value={balanceKg} onChange={(e) => setBalanceKg(e.target.value)} />
              <div className="inline-flex rounded-lg border border-border p-0.5 text-xs font-semibold">
                {([["return", "Return to warehouse"], ["waste", "Waste"]] as const).map(([v, label]) => (
                  <button key={v} type="button" onClick={() => setBalanceAction(v)}
                    className="px-2.5 py-1.5 rounded-md transition-colors"
                    style={balanceAction === v ? { background: INDIGO, color: "#fff" } : undefined}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <p className="text-[11px] text-muted-foreground mt-1">
              {Number(balanceKg) > 0
                ? balanceAction === "return"
                  ? `${qtyFmt(Number(balanceKg))} kg goes back into stock for future lots.`
                  : `${qtyFmt(Number(balanceKg))} kg is written off as waste.`
                : "Fabric left after cutting, if any."}
              {Number(inputWeightKg) > 0 && ` Used: ${qtyFmt(usedKg)} kg${Number(piecesOut) > 0 ? ` · ${qtyFmt(usedKg / Number(piecesOut))} kg per piece` : ""}.`}
            </p>
          </div>
        ) : (
        <div>
          <p className="text-xs font-medium text-muted-foreground mb-1.5">Weight Tracking (kg, optional)</p>
          <div className="grid grid-cols-2 gap-3">
            <input type="number" min="0" step="0.001" placeholder="Input weight" className={inputCls} value={inputWeightKg} onChange={(e) => setInputWeightKg(e.target.value)} />
            <input type="number" min="0" step="0.001" placeholder="Output weight" className={inputCls} value={outputWeightKg} onChange={(e) => setOutputWeightKg(e.target.value)} />
            <input type="number" min="0" step="0.001" placeholder="Wastage" className={inputCls} value={wastageKg} onChange={(e) => setWastageKg(e.target.value)} />
            <input type="number" min="0" step="0.001" placeholder="Recoverable / Resale" className={inputCls} value={recoverableKg} onChange={(e) => setRecoverableKg(e.target.value)} />
          </div>
          <p className="text-[11px] text-muted-foreground mt-1">Wastage + Recoverable can't exceed Input − Output.</p>
        </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Operator</label>
            <SearchableSelect
              value={operator}
              onChange={setOperator}
              placeholder="Select worker"
              accent={INDIGO}
              onCreate={createOperator}
              createNoun="worker"
              options={[
                { value: "", label: "— None —" },
                ...(workers.data ?? []).map((w) => ({ value: w.name, label: w.name, meta: w.role_title ?? undefined })),
              ]}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Machine</label>
            <input className={inputCls} maxLength={100} value={machine} onChange={(e) => setMachine(e.target.value)} />
          </div>
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Log Entry"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Send to Vendor Modal (create Job Work Challan) ────────────────────────────
function AssignmentTypeToggle({ value, onChange, allowNone }: {
  value: "vendor" | "internal_worker" | null; onChange: (v: "vendor" | "internal_worker" | null) => void; allowNone?: boolean;
}) {
  const ALL_OPTIONS: { value: "vendor" | "internal_worker" | null; label: string }[] = [
    { value: null, label: "Unassigned" },
    { value: "vendor", label: "Vendor" },
    { value: "internal_worker", label: "Internal Worker" },
  ];
  const OPTIONS = allowNone ? ALL_OPTIONS : ALL_OPTIONS.slice(1);
  return (
    <div className="flex items-center gap-2 mb-1">
      {OPTIONS.map((o) => {
        const isActive = value === o.value;
        return (
          <button
            key={o.label}
            type="button"
            onClick={() => onChange(o.value)}
            className="flex-1 px-3.5 py-2 rounded-full border text-sm font-medium transition-colors"
            style={isActive ? { borderColor: INDIGO, background: `${INDIGO}12`, color: INDIGO } : { borderColor: "hsl(var(--border))" }}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function SendToVendorModal({ stage, lotId, onClose }: { stage: Stage; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [assignmentType, setAssignmentType] = useState<"vendor" | "internal_worker">(
    stage.assignment_type === "internal_worker" ? "internal_worker" : "vendor"
  );
  const [vendorId, setVendorId] = useState(stage.vendor_id ?? "");
  const [workerId, setWorkerId] = useState(stage.worker_id ?? "");
  const [outDate, setOutDate] = useState(today);
  const [outQty, setOutQty] = useState(String(stage.planned_qty ?? ""));
  const [expectedReturnDays, setExpectedReturnDays] = useState("3");
  const [notes, setNotes] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const vendorTypeLabel = useVendorTypeLabel();
  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string; vendor_type: string; is_active?: boolean }[],
    enabled: assignmentType === "vendor",
  });
  const createWorker = useCreateMaster("worker");
  const workers = useQuery({
    queryKey: ["production-workers"],
    queryFn: async () => (await api.get("/production/workers")).data.data as Worker[],
    enabled: assignmentType === "internal_worker",
  });

  const mut = useMutation({
    mutationFn: () =>
      api.post(`/production/stages/${stage.id}/challans`, {
        vendor_id: assignmentType === "vendor" ? vendorId : undefined,
        worker_id: assignmentType === "internal_worker" ? workerId : undefined,
        out_date: outDate,
        out_qty: Number(outQty) || 0,
        expected_return_days: expectedReturnDays ? Number(expectedReturnDays) : undefined,
        notes: notes || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onError: (e: unknown) => setErr(parseApiError(e, "Failed to send")),
  });

  const assigneeId = assignmentType === "vendor" ? vendorId : workerId;

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Assign & Send — {stage.stage_name}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-2">Assignment Type</label>
          <AssignmentTypeToggle value={assignmentType} onChange={(v) => setAssignmentType(v ?? "vendor")} />
        </div>
        {assignmentType === "vendor" ? (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Vendor</label>
            <SearchableSelect
              value={vendorId}
              onChange={setVendorId}
              placeholder="Select job-work vendor"
              accent={INDIGO}
              options={(vendors.data ?? []).filter((v) => v.is_active !== false || v.id === vendorId).map((v) => ({ value: v.id, label: v.name, meta: vendorTypeLabel(v.vendor_type) }))}
            />
          </div>
        ) : (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Internal Worker</label>
            <SearchableSelect
              value={workerId}
              onChange={setWorkerId}
              placeholder="Select internal worker"
              accent={INDIGO}
              onCreate={createWorker}
              createNoun="worker"
              options={(workers.data ?? []).map((w) => ({ value: w.id, label: w.name, meta: w.role_title ?? undefined }))}
            />
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Out Date</label>
            <DatePicker value={outDate} onChange={(v) => setOutDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Out Qty</label>
            <input type="number" min="0" className={inputCls} value={outQty} onChange={(e) => setOutQty(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Expected Return (days)</label>
          <input type="number" min="0" className={inputCls} value={expectedReturnDays} onChange={(e) => setExpectedReturnDays(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {err && <p className="text-xs text-[#1D0DB0]">{err}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setErr(null); mut.mutate(); }}
          disabled={mut.isPending || !assigneeId || !outQty}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Sending…" : "Send"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Close Lot Early Modal ──────────────────────────────────────────────────────
function CloseEarlyModal({ lot, onClose }: { lot: LotDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const untouched = lot.stages.filter((s) => s.status === "pending" && s.input_qty === 0 && s.sent_qty === 0 && s.output_qty === 0);
  const unfinished = lot.stages.filter((s) => !stageDone(s) && !untouched.includes(s));
  const mut = useMutation({
    mutationFn: () => api.post(`/production/lots/${lot.id}/close-early`, { reason: reason.trim() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lot.id] });
      qc.invalidateQueries({ queryKey: ["production-lots"] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Could not close this lot.")),
  });
  return (
    <ModalShell maxWidth="max-w-md" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Close {lot.lot_number} early</h2>
        <button onClick={onClose} className="p-1 rounded hover:bg-muted transition-colors" aria-label="Close"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-6 space-y-3 text-sm">
        <p className="text-muted-foreground">The lot is marked completed now, without finishing every stage. Everything recorded so far is kept.</p>
        {untouched.length > 0 && (
          <p><span className="font-medium">Skipped:</span> {untouched.map((s) => s.stage_name).join(", ")}</p>
        )}
        {unfinished.length > 0 && (
          <p><span className="font-medium">Left as they are:</span> {unfinished.map((s) => s.stage_name).join(", ")} (work already recorded)</p>
        )}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Reason *</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Urgent dispatch — buyer took 800 pcs as is" autoFocus />
        </div>
        <p className="text-[11px] text-muted-foreground">You can reopen the lot later if needed.</p>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">Cancel</button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending || !reason.trim()}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: "#B45309" }}
        >
          {mut.isPending ? "Closing…" : "Close lot"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Add Stage Modal ─────────────────────────────────────────────────────────────

const STAGE_CHIPS: { name: string; stage_type: string; icon: typeof Flame }[] = [
  { name: "Cutting", stage_type: "cutting", icon: Scissors },
  { name: "Fusing", stage_type: "making", icon: Flame },
  { name: "Printing", stage_type: "making", icon: Printer },
  { name: "Stitching", stage_type: "making", icon: Shirt },
  { name: "Button", stage_type: "making", icon: CircleDot },
  { name: "Embroidery", stage_type: "making", icon: Sparkles },
  { name: "Washing", stage_type: "making", icon: Droplets },
  { name: "Checking", stage_type: "qc", icon: CheckCircle2 },
  { name: "Ironing", stage_type: "finishing", icon: Wind },
  { name: "Packing", stage_type: "packing", icon: Package },
];

function AddStageModal({ lotId, stages, onClose }: { lotId: string; stages: Stage[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  // Default: straight after the stage in progress, so an urgent extra step comes next.
  const firstOpen = stages.find((st) => !stageDone(st));
  const [afterStageId, setAfterStageId] = useState(firstOpen?.id ?? "");
  const [customName, setCustomName] = useState("");
  const [assignmentType, setAssignmentType] = useState<"vendor" | "internal_worker" | null>(null);
  const [vendorId, setVendorId] = useState("");
  const [workerId, setWorkerId] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const vendorTypeLabel = useVendorTypeLabel();
  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string; vendor_type: string; is_active?: boolean }[],
    enabled: assignmentType === "vendor",
  });
  const createWorker = useCreateMaster("worker");
  const workers = useQuery({
    queryKey: ["production-workers"],
    queryFn: async () => (await api.get("/production/workers")).data.data as Worker[],
    enabled: assignmentType === "internal_worker",
  });

  const isOther = selected === "Other";
  const stageName = isOther ? customName.trim() : (selected ?? "");
  const stageType = STAGE_CHIPS.find((c) => c.name === selected)?.stage_type ?? "making";

  const mut = useMutation({
    mutationFn: () =>
      api.post(`/production/lots/${lotId}/stages`, {
        stage_type: stageType,
        stage_name: stageName,
        assignment_type: assignmentType || undefined,
        vendor_id: assignmentType === "vendor" ? (vendorId || undefined) : undefined,
        worker_id: assignmentType === "internal_worker" ? (workerId || undefined) : undefined,
        notes: notes || undefined,
        after_stage_id: afterStageId || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to add stage")),
  });

  return (
    <ModalShell maxWidth="max-w-lg" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Add Stage</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-2">Stage</label>
          <div className="flex flex-wrap gap-2">
            {STAGE_CHIPS.map((c) => {
              const isActive = selected === c.name;
              return (
                <button
                  key={c.name}
                  type="button"
                  onClick={() => setSelected(c.name)}
                  className="flex items-center gap-1.5 px-3.5 py-2 rounded-full border text-sm font-medium transition-colors"
                  style={isActive ? { borderColor: INDIGO, background: `${INDIGO}12`, color: INDIGO } : { borderColor: "hsl(var(--border))" }}
                >
                  <c.icon className="h-3.5 w-3.5" />
                  {c.name}
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => setSelected("Other")}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-full border border-dashed text-sm font-medium transition-colors"
              style={isOther ? { borderColor: INDIGO, background: `${INDIGO}12`, color: INDIGO } : { borderColor: "hsl(var(--border))" }}
            >
              <MoreHorizontal className="h-3.5 w-3.5" />
              Other
            </button>
          </div>
          {isOther && (
            <input
              className={`${inputCls} mt-2`}
              placeholder="Custom stage name"
              maxLength={100}
              value={customName}
              onChange={(e) => setCustomName(e.target.value)}
              autoFocus
            />
          )}
        </div>
        {stages.length > 0 && (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Position</label>
            <SearchableSelect
              value={afterStageId}
              onChange={setAfterStageId}
              placeholder="At the end"
              accent={INDIGO}
              options={[
                { value: "", label: "At the end" },
                ...stages.map((st, i) => ({
                  value: st.id,
                  label: `After ${i + 1}. ${st.stage_name}`,
                  meta: st.status === "pending" ? undefined : st.status.replace(/_/g, " "),
                })),
              ]}
            />
          </div>
        )}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-2">Assignment (optional)</label>
          <AssignmentTypeToggle value={assignmentType} onChange={setAssignmentType} allowNone />
          {assignmentType === "vendor" && (
            <SearchableSelect clearable
              value={vendorId}
              onChange={setVendorId}
              placeholder="Start typing a vendor"
              accent={INDIGO}
              options={(vendors.data ?? []).filter((v) => v.is_active !== false || v.id === vendorId).map((v) => ({ value: v.id, label: v.name, meta: vendorTypeLabel(v.vendor_type) }))}
            />
          )}
          {assignmentType === "internal_worker" && (
            <SearchableSelect clearable
              value={workerId}
              onChange={setWorkerId}
              placeholder="Start typing a worker"
              accent={INDIGO}
              onCreate={createWorker}
              createNoun="worker"
              options={(workers.data ?? []).map((w) => ({ value: w.id, label: w.name, meta: w.role_title ?? undefined }))}
            />
          )}
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending || !stageName}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Adding…" : "Add stage"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Receive Challan Modal ──────────────────────────────────────────────────────
function ReceiveChallanModal({ challan, lotId, onClose }: { challan: StageChallan; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [inDate, setInDate] = useState(today);
  const [inQty, setInQty] = useState(String(challan.out_qty));
  const [rejectedQty, setRejectedQty] = useState("0");
  const [missingQty, setMissingQty] = useState("0");
  const [billAmount, setBillAmount] = useState("");
  const [notes, setNotes] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const pending = challan.out_qty - (Number(inQty) || 0) - (Number(rejectedQty) || 0) - (Number(missingQty) || 0);

  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/stages/challans/${challan.id}/receive`, {
        in_date: inDate,
        in_qty: Number(inQty) || 0,
        rejected_qty: Number(rejectedQty) || 0,
        missing_qty: Number(missingQty) || 0,
        bill_amount: billAmount ? Number(billAmount) : undefined,
        notes: notes || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onError: (e: unknown) => setErr(parseApiError(e, "Failed to receive challan")),
  });

  return (
    <ModalShell maxWidth="max-w-md" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Receive — {challan.challan_number}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <p className="text-xs text-muted-foreground">Sent OUT: {challan.out_qty} pcs on {challan.out_date}</p>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">In Date</label>
          <DatePicker value={inDate} onChange={(v) => setInDate(v)} />
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">First Quality</label>
            <input type="number" min="0" className={inputCls} value={inQty} onChange={(e) => setInQty(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Rejected</label>
            <input type="number" min="0" className={inputCls} value={rejectedQty} onChange={(e) => setRejectedQty(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1" title="Sent out but never came back">Missing</label>
            <input type="number" min="0" className={inputCls} value={missingQty} onChange={(e) => setMissingQty(e.target.value)} />
          </div>
        </div>
        <p className="text-[11px] text-muted-foreground -mt-2">
          Pending / still with {challan.worker_id ? "worker" : "vendor"}: <span className="font-semibold" style={{ color: pending === 0 ? INDIGO : "#A096F7" }}>{pending}</span>
          {" "}({challan.out_qty} sent = {inQty || 0} received + {rejectedQty || 0} rejected + {missingQty || 0} missing + {pending} pending)
        </p>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Bill Amount / Cost (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={billAmount} onChange={(e) => setBillAmount(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {err && <p className="text-xs text-[#1D0DB0]">{err}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setErr(null); mut.mutate(); }}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Receive"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Start Fabric Processing Modal ─────────────────────────────────────────────
function StartFabricProcessingModal({ lotId, onClose }: { lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [processType, setProcessType] = useState<"dyeing" | "printing" | "other">("dyeing");
  const [vendorId, setVendorId] = useState("");
  const [inDate, setInDate] = useState(today);
  const [inputKg, setInputKg] = useState("");
  const [ratePerKg, setRatePerKg] = useState("");
  const [notes, setNotes] = useState("");

  const vendorTypeLabel = useVendorTypeLabel();
  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string; vendor_type: string; is_active?: boolean }[],
  });

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.post(`/production/lots/${lotId}/fabric-processing`, {
        process_type: processType,
        vendor_id: vendorId || undefined,
        in_date: inDate,
        input_kg: Number(inputKg) || 0,
        rate_per_kg: ratePerKg ? Number(ratePerKg) : undefined,
        notes: notes || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not start fabric processing.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Start Fabric Processing</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Process Type</label>
          <SearchableSelect
            value={processType}
            onChange={(v) => setProcessType(v as typeof processType)}
            placeholder="Select type"
            accent={INDIGO}
            options={[{ value: "dyeing", label: "Dyeing" }, { value: "printing", label: "Printing" }, { value: "other", label: "Other" }]}
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Vendor (optional)</label>
          <SearchableSelect clearable
            value={vendorId}
            onChange={setVendorId}
            placeholder="In-house / select vendor"
            accent={INDIGO}
            options={(vendors.data ?? []).filter((v) => v.is_active !== false || v.id === vendorId).map((v) => ({ value: v.id, label: v.name, meta: vendorTypeLabel(v.vendor_type) }))}
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">In Date</label>
            <DatePicker value={inDate} onChange={(v) => setInDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Input (kg)</label>
            <input type="number" min="0" step="0.001" className={inputCls} value={inputKg} onChange={(e) => setInputKg(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Rate per Kg (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={ratePerKg} onChange={(e) => setRatePerKg(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending || !inputKg}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Starting…" : "Start"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Complete Fabric Processing Modal ──────────────────────────────────────────
function CompleteFabricProcessingModal({ entry, lotId, onClose }: { entry: FabricProcessing; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [outDate, setOutDate] = useState(today);
  const [outputKg, setOutputKg] = useState(String(entry.input_kg));
  const [billAmount, setBillAmount] = useState("");
  const [notes, setNotes] = useState("");

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/fabric-processing/${entry.id}/complete`, {
        out_date: outDate,
        output_kg: Number(outputKg) || 0,
        bill_amount: billAmount ? Number(billAmount) : undefined,
        notes: notes || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not complete fabric processing.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Complete Processing</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <p className="text-xs text-muted-foreground">Input: {entry.input_kg} kg on {entry.in_date}</p>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Out Date</label>
            <DatePicker value={outDate} onChange={(v) => setOutDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Output (kg)</label>
            <input type="number" min="0" step="0.001" className={inputCls} value={outputKg} onChange={(e) => setOutputKg(e.target.value)} />
          </div>
        </div>
        <p className="text-[11px] text-muted-foreground">
          A weight increase or decrease is both valid here — dyeing/printing can gain weight from absorbed dye/moisture.
        </p>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Bill Amount (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={billAmount} onChange={(e) => setBillAmount(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Complete"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Edit Fabric Processing Modal ──────────────────────────────────────────────
function EditFabricProcessingModal({ entry, lotId, onClose }: { entry: FabricProcessing; lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [vendorId, setVendorId] = useState(entry.vendor_id ?? "");
  const [inDate, setInDate] = useState(entry.in_date);
  const [inputKg, setInputKg] = useState(String(entry.input_kg));
  const [ratePerKg, setRatePerKg] = useState(entry.rate_per_kg != null ? String(entry.rate_per_kg) : "");
  const [outDate, setOutDate] = useState(entry.out_date ?? "");
  const [outputKg, setOutputKg] = useState(entry.output_kg != null ? String(entry.output_kg) : "");
  const [billAmount, setBillAmount] = useState(entry.bill_amount != null ? String(entry.bill_amount) : "");
  const [notes, setNotes] = useState(entry.notes ?? "");

  const vendorTypeLabel = useVendorTypeLabel();
  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string; vendor_type: string; is_active?: boolean }[],
  });

  const [saveError, setSaveError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/production/fabric-processing/${entry.id}`, {
        vendor_id: vendorId || null,
        in_date: inDate,
        input_kg: Number(inputKg) || 0,
        rate_per_kg: ratePerKg ? Number(ratePerKg) : null,
        out_date: entry.status === "completed" ? (outDate || null) : undefined,
        output_kg: entry.status === "completed" ? (outputKg ? Number(outputKg) : null) : undefined,
        bill_amount: entry.status === "completed" ? (billAmount ? Number(billAmount) : null) : undefined,
        notes: notes || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      onClose();
    },
    onMutate: () => setSaveError(""),
    onError: (e: unknown) => setSaveError(parseApiError(e, "Could not save fabric processing.")),
  });

  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Edit Fabric Processing</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Vendor (optional)</label>
          <SearchableSelect clearable
            value={vendorId}
            onChange={setVendorId}
            placeholder="In-house / select vendor"
            accent={INDIGO}
            options={(vendors.data ?? []).filter((v) => v.is_active !== false || v.id === vendorId).map((v) => ({ value: v.id, label: v.name, meta: vendorTypeLabel(v.vendor_type) }))}
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">In Date</label>
            <DatePicker value={inDate} onChange={(v) => setInDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Input (kg)</label>
            <input type="number" min="0" step="0.001" className={inputCls} value={inputKg} onChange={(e) => setInputKg(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Rate per Kg (₹)</label>
          <input type="number" min="0" step="0.01" className={inputCls} value={ratePerKg} onChange={(e) => setRatePerKg(e.target.value)} />
        </div>
        {entry.status === "completed" && (
          <>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-muted-foreground mb-1">Out Date</label>
                <DatePicker value={outDate} onChange={(v) => setOutDate(v)} />
              </div>
              <div>
                <label className="block text-xs font-medium text-muted-foreground mb-1">Output (kg)</label>
                <input type="number" min="0" step="0.001" className={inputCls} value={outputKg} onChange={(e) => setOutputKg(e.target.value)} />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-muted-foreground mb-1">Bill Amount (₹)</label>
              <input type="number" min="0" step="0.01" className={inputCls} value={billAmount} onChange={(e) => setBillAmount(e.target.value)} />
            </div>
          </>
        )}
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {saveError && <p role="alert" className="text-xs text-destructive">{saveError}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Save Changes"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Issue Material Modal (MIS create — one or more line items) ────────────────
const qtyFmt = (v: string | number | null) =>
  v === null || v === "" ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

function useLotMaterials(lotId: string) {
  return useQuery({
    queryKey: ["lot-materials", lotId],
    queryFn: async () => (await api.get(`/production/lots/${lotId}/materials`)).data.data as LotMaterial[],
  });
}

// Adds a material to the lot's list, or edits one already on it.
function LotMaterialModal({ lotId, lotPieces, material, existingProductIds, onClose }: {
  lotId: string; lotPieces: number; material: LotMaterial | null; existingProductIds: string[]; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [productId, setProductId] = useState(material?.product_id ?? "");
  const [plannedQty, setPlannedQty] = useState(material?.planned_qty != null ? String(Number(material.planned_qty)) : "");
  const [perPiece, setPerPiece] = useState(material?.per_piece_qty != null ? String(Number(material.per_piece_qty)) : "");
  const round = (v: number, dp: number) => String(Math.round(v * 10 ** dp) / 10 ** dp);
  // Per piece and planned move together: planned = per piece x the lot's pieces.
  const onPerPiece = (v: string) => {
    setPerPiece(v);
    if (lotPieces > 0) setPlannedQty(v ? round(Number(v) * lotPieces, 4) : "");
  };
  const onPlanned = (v: string) => {
    setPlannedQty(v);
    if (lotPieces > 0) setPerPiece(v ? round(Number(v) / lotPieces, 6) : "");
  };
  const [unitId, setUnitId] = useState(material?.unit_id ?? "");
  const [notes, setNotes] = useState(material?.notes ?? "");
  const [error, setError] = useState("");

  const products = useQuery({
    queryKey: ["products", "all-ref"],
    queryFn: async () => (await api.get("/products", { params: { page_size: 500 } })).data.data as { id: string; name: string; code: string; product_type: string; unit_id: string | null }[],
    enabled: !material,
  });
  const units = useQuery({
    queryKey: ["master-units"],
    queryFn: async () => (await api.get("/master/units")).data.data as { id: string; name: string; abbreviation: string }[],
  });

  const save = useMutation({
    mutationFn: () => {
      const body = {
        planned_qty: plannedQty ? Number(plannedQty) : null,
        per_piece_qty: perPiece ? Number(perPiece) : null,
        unit_id: unitId || null, notes: notes || null,
      };
      return material
        ? api.patch(`/production/lot-materials/${material.id}`, body)
        : api.post(`/production/lots/${lotId}/materials`, { ...body, product_id: productId });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["lot-materials", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Could not save this material.")),
  });

  return (
    <ModalShell maxWidth="max-w-md" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">{material ? `Edit ${material.product_name}` : "Add Material"}</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4">
        {!material && (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Material</label>
            <SearchableSelect
              value={productId}
              onChange={(v) => {
                setProductId(v);
                const unit = (products.data ?? []).find((p) => p.id === v)?.unit_id;
                if (unit) setUnitId(unit);
              }}
              placeholder="Search fabric, trims, packing…"
              accent={INDIGO}
              options={(products.data ?? [])
                .filter((p) => p.product_type !== "finished_good" && p.product_type !== "yarn" && !existingProductIds.includes(p.id))
                .map((p) => ({ value: p.id, label: p.name, meta: `${p.product_type} · ${p.code}` }))}
            />
          </div>
        )}
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Per Piece</label>
            <input type="number" step="0.000001" min="0" className={inputCls} value={perPiece} onChange={(e) => onPerPiece(e.target.value)} placeholder="e.g. 0.25" />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Planned Qty{lotPieces > 0 ? ` (${lotPieces} pcs)` : ""}</label>
            <input type="number" step="0.001" min="0" className={inputCls} value={plannedQty} onChange={(e) => onPlanned(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Unit</label>
            <SearchableSelect
              value={unitId}
              onChange={setUnitId}
              placeholder="Unit"
              accent={INDIGO}
              options={(units.data ?? []).map((u) => ({ value: u.id, label: u.abbreviation || u.name }))}
            />
          </div>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <input className={inputCls} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); save.mutate(); }}
          disabled={save.isPending || (!material && !productId)}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {save.isPending ? "Saving…" : material ? "Save" : "Add to Lot"}
        </button>
      </div>
    </ModalShell>
  );
}

// The materials this lot needs, set at its start. Material is issued
// against this list, and each line shows how much has gone out so far.
function LotMaterialsCard({ lot }: { lot: LotDetail }) {
  const qc = useQueryClient();
  const materials = useLotMaterials(lot.id);
  const [editing, setEditing] = useState<LotMaterial | null>(null);
  const [adding, setAdding] = useState(false);
  const [message, setMessage] = useState("");
  const open = !["completed", "cancelled"].includes(lot.status);

  const fill = useMutation({
    mutationFn: () => api.post(`/production/lots/${lot.id}/materials/fill-from-style`),
    onSuccess: (res) => {
      setMessage(res.data.message ?? "");
      qc.invalidateQueries({ queryKey: ["lot-materials", lot.id] });
    },
    onError: (e: unknown) => setMessage(parseApiError(e, "Could not fill from the style.")),
  });
  const remove = useMutation({
    mutationFn: (materialId: string) => api.delete(`/production/lot-materials/${materialId}`),
    onSuccess: () => {
      setMessage("");
      qc.invalidateQueries({ queryKey: ["lot-materials", lot.id] });
    },
    onError: (e: unknown) => setMessage(parseApiError(e, "Could not remove this material.")),
  });

  const rows = materials.data ?? [];
  return (
    <Card
      title="Materials for this Lot"
      subtitle="Everything this lot needs, planned at the start — Issue Material picks from this list"
      action={open && (
        <Can perm="production.edit">
          <div className="flex items-center gap-3">
            <button onClick={() => fill.mutate()} disabled={fill.isPending}
              title="Adds the style's fabric, trims and packing, and anything already issued to this lot"
              className="text-xs font-semibold text-muted-foreground hover:text-foreground disabled:opacity-50">
              {fill.isPending ? "Filling…" : "Auto-fill"}
            </button>
            <button onClick={() => setAdding(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
              <Plus className="h-3.5 w-3.5" /> Add Material
            </button>
          </div>
        </Can>
      )}
    >
      {message && <p className="mb-3 text-xs text-muted-foreground">{message}</p>}
      {materials.isLoading ? (
        <Empty text="Loading…" />
      ) : rows.length === 0 ? (
        <Empty text="No materials planned yet. Auto-fill brings in the style's fabric, trims and packing plus anything already issued to this lot, or add them one by one." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-muted-foreground border-b border-border">
                <th className="py-2 pr-3 font-medium">Material</th>
                <th className="py-2 px-3 font-medium text-right">Per Piece</th>
                <th className="py-2 px-3 font-medium text-right">Planned</th>
                <th className="py-2 px-3 font-medium text-right">Issued</th>
                <th className="py-2 px-3 font-medium text-right">Balance</th>
                <th className="py-2 pl-3 w-16"></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => {
                const unit = m.unit_abbreviation ?? "";
                const balance = m.balance_qty != null ? Number(m.balance_qty) : null;
                return (
                  <tr key={m.id} className="border-b border-border last:border-0">
                    <td className="py-2 pr-3">
                      <p className="font-medium">{m.product_name}</p>
                      <p className="text-[11px] text-muted-foreground capitalize">{[m.product_type, m.notes].filter(Boolean).join(" · ")}</p>
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-muted-foreground">{m.per_piece_qty != null ? `${Number(m.per_piece_qty).toLocaleString("en-IN", { maximumFractionDigits: 6 })} ${unit}` : "—"}</td>
                    <td className="py-2 px-3 text-right tabular-nums">{qtyFmt(m.planned_qty)} {m.planned_qty != null ? unit : ""}</td>
                    <td className="py-2 px-3 text-right tabular-nums">{qtyFmt(m.issued_qty)} {unit}</td>
                    <td className={`py-2 px-3 text-right tabular-nums font-semibold ${balance != null && balance < 0 ? "text-[#1D0DB0]" : ""}`}>
                      {balance == null ? "—" : balance < 0 ? `${qtyFmt(-balance)} ${unit} over` : `${qtyFmt(balance)} ${unit}`}
                    </td>
                    <td className="py-2 pl-3">
                      {open && (
                        <Can perm="production.edit">
                          <div className="flex justify-end gap-1">
                            <button onClick={() => setEditing(m)} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Edit">
                              <Pencil className="h-3 w-3" />
                            </button>
                            {Number(m.issued_qty) <= 0 && (
                              <button onClick={() => remove.mutate(m.id)} disabled={remove.isPending} aria-label="Remove material"
                                className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Remove">
                                <Trash2 className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                        </Can>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {(adding || editing) && (
        <LotMaterialModal
          lotId={lot.id}
          lotPieces={lot.planned_qty}
          material={editing}
          existingProductIds={rows.map((m) => m.product_id)}
          onClose={() => { setAdding(false); setEditing(null); }}
        />
      )}
    </Card>
  );
}

interface MISItemRow { key: string; productId: string; quantity: string; unitId: string; pieces: string }
let misRowSeq = 0;
function newMisRowId() {
  misRowSeq += 1;
  return `mis-row-${Date.now()}-${misRowSeq}`;
}

function IssueMaterialModal({ lotId, onClose }: { lotId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [warehouseId, setWarehouseId] = useState("");
  const [issueDate, setIssueDate] = useState(today);
  const [notes, setNotes] = useState("");
  const [items, setItems] = useState<MISItemRow[]>([
    { key: newMisRowId(), productId: "", quantity: "", unitId: "", pieces: "" },
  ]);
  const [error, setError] = useState("");
  const idempotencyKey = useRef(crypto.randomUUID()).current;

  const balances = useQuery({
    queryKey: ["inventory-balance", warehouseId],
    queryFn: async () => (await api.get("/inventory/balance", { params: { warehouse_id: warehouseId } })).data.data as { product_id: string; balance: string }[],
    enabled: !!warehouseId,
  });
  const balanceByProduct = new Map((balances.data ?? []).map((b) => [b.product_id, Number(b.balance)]));

  const products = useQuery({
    queryKey: ["products", "all-ref"],
    queryFn: async () => (await api.get("/products", { params: { page_size: 500 } })).data.data as { id: string; name: string; code: string; product_type: string; unit_id: string | null }[],
  });
  const warehouses = useQuery({
    queryKey: ["master-warehouses"],
    queryFn: async () => (await api.get("/master/warehouses")).data.data as { id: string; name: string; material_type: string | null }[],
  });
  const units = useQuery({
    queryKey: ["master-units"],
    queryFn: async () => (await api.get("/master/units")).data.data as { id: string; name: string; abbreviation: string }[],
  });
  // Only what's on the lot's material list can be issued to it.
  const materials = useLotMaterials(lotId);
  const materialByProduct = new Map((materials.data ?? []).map((m) => [m.product_id, m]));
  const selectedWarehouse = (warehouses.data ?? []).find((w) => w.id === warehouseId);
  const availableProducts = (products.data ?? []).filter((p) =>
    materialByProduct.has(p.id) && p.product_type !== "yarn" && (!selectedWarehouse?.material_type || p.product_type === selectedWarehouse.material_type));

  function addItem() {
    setItems((r) => [...r, { key: newMisRowId(), productId: "", quantity: "", unitId: "", pieces: "" }]);
  }
  function updateItem(key: string, patch: Partial<MISItemRow>) {
    setItems((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function removeItem(key: string) {
    setItems((r) => (r.length > 1 ? r.filter((row) => row.key !== key) : r));
  }

  const validItems = items.filter((it) => it.productId && it.quantity && it.unitId);

  const mut = useMutation({
    mutationFn: () =>
      api.post("/production/mis", {
        production_lot_id: lotId,
        warehouse_id: warehouseId,
        issue_date: issueDate,
        notes: notes || undefined,
        idempotency_key: idempotencyKey,
        items: validItems.map((it) => ({
          product_id: it.productId,
          issued_qty: Number(it.quantity) || 0,
          unit_id: it.unitId,
        })),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-mis", "lot", lotId] });
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
      qc.invalidateQueries({ queryKey: ["lot-materials", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to issue material")),
  });

  return (
    <ModalShell maxWidth="max-w-2xl" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Issue Material</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Warehouse</label>
            <SearchableSelect
              value={warehouseId}
              onChange={setWarehouseId}
              placeholder="Select warehouse"
              accent={INDIGO}
              options={(warehouses.data ?? []).map((w) => ({ value: w.id, label: w.name }))}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Issue Date</label>
            <DatePicker value={issueDate} onChange={(v) => setIssueDate(v)} />
          </div>
        </div>

        <div>
          <p className="text-xs font-medium text-muted-foreground mb-2">Items</p>
          {materials.isSuccess && materials.data.length === 0 && (
            <p className="text-xs mb-2 px-3 py-2 rounded-lg" style={{ background: "#8174F518", color: "#6D5FE0" }}>
              This lot has no materials planned yet. Add them under Materials for this Lot first — only materials on that list can be issued.
            </p>
          )}
          <p className="text-[11px] text-muted-foreground mb-2">
            Only materials on this lot&apos;s list are offered, with the quantity still to issue filled in. Rate is costed automatically on save, oldest purchased stock first (FIFO) — if a quantity spans more than one purchase batch, it's split into separate lines at their own rates.
          </p>
          <div className="space-y-2">
            {items.map((it) => (
              <div key={it.key} className="p-3 rounded-xl border border-border bg-background">
                <div className="grid grid-cols-12 gap-2 items-start">
                  <div className="col-span-7">
                    <SearchableSelect
                      value={it.productId}
                      onChange={(v) => {
                        const picked = availableProducts.find((p) => p.id === v);
                        const planned = materialByProduct.get(v);
                        const balance = planned?.balance_qty != null ? Number(planned.balance_qty) : 0;
                        updateItem(it.key, {
                          productId: v,
                          unitId: planned?.unit_id || picked?.unit_id || it.unitId,
                          quantity: it.quantity || (balance > 0 ? String(balance) : ""),
                        });
                      }}
                      placeholder={selectedWarehouse?.material_type ? `Select ${selectedWarehouse.material_type}` : "Select material"}
                      accent={INDIGO}
                      options={availableProducts.map((p) => {
                        const m = materialByProduct.get(p.id)!;
                        const unit = m.unit_abbreviation ? ` ${m.unit_abbreviation}` : "";
                        return {
                          value: p.id, label: p.name,
                          meta: (m.product_code ? `SKU ${m.product_code} · ` : "") + (m.planned_qty != null
                            ? `Planned ${qtyFmt(m.planned_qty)}${unit} · Issued ${qtyFmt(m.issued_qty)} · Balance ${qtyFmt(m.balance_qty)}${unit}`
                            : `${p.product_type} · Issued ${qtyFmt(m.issued_qty)}${unit}`),
                        };
                      })}
                    />
                  </div>
                  <div className="col-span-2">
                    <input type="number" min="0" step="0.0001" className={inputCls} placeholder="Qty" value={it.quantity} onChange={(e) => updateItem(it.key, { quantity: e.target.value })} />
                  </div>
                  <div className="col-span-2">
                    <SearchableSelect
                      value={it.unitId}
                      onChange={(v) => updateItem(it.key, { unitId: v })}
                      placeholder="Unit"
                      accent={INDIGO}
                      options={(units.data ?? []).map((u) => ({ value: u.id, label: u.abbreviation || u.name }))}
                    />
                  </div>
                  <div className="col-span-1 flex justify-end">
                    <button type="button" onClick={() => removeItem(it.key)} aria-label="Remove line" className="p-1.5 rounded-md text-muted-foreground hover:text-[#1D0DB0] hover:bg-[#1D0DB0]/10 transition-colors">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                {(() => {
                  // Quantity for a number of pieces, from what one piece takes.
                  const m = it.productId ? materialByProduct.get(it.productId) : undefined;
                  if (!m || m.per_piece_qty == null) return null;
                  const per = Number(m.per_piece_qty);
                  const unit = m.unit_abbreviation ?? "";
                  const pcs = Number(it.pieces) || 0;
                  return (
                    <div className="mt-2 flex items-center gap-2 text-[11px] text-muted-foreground">
                      <span>For</span>
                      <input
                        type="number" min="0" placeholder="pieces"
                        className="w-24 rounded border border-input bg-background px-2 py-1 text-xs"
                        value={it.pieces}
                        onChange={(e) => {
                          const n = Number(e.target.value) || 0;
                          updateItem(it.key, {
                            pieces: e.target.value,
                            quantity: n > 0 ? String(Math.round(per * n * 10000) / 10000) : it.quantity,
                          });
                        }}
                      />
                      <span>
                        pieces{" "}
                        {pcs > 0
                          ? `→ ${per.toLocaleString("en-IN", { maximumFractionDigits: 6 })} ${unit}/pc × ${pcs.toLocaleString("en-IN")} = ${qtyFmt(per * pcs)} ${unit} needed`
                          : `(${per.toLocaleString("en-IN", { maximumFractionDigits: 6 })} ${unit} per piece)`}
                      </span>
                    </div>
                  );
                })()}
                {it.productId && warehouseId && (() => {
                  const available = balanceByProduct.get(it.productId);
                  const requested = Number(it.quantity) || 0;
                  const short = available != null && requested > available;
                  return (
                    <p className={`mt-1.5 text-[11px] ${short ? "text-[#1D0DB0] font-medium" : "text-muted-foreground"}`}>
                      {available != null
                        ? short
                          ? `Only ${available.toLocaleString("en-IN")} available in this warehouse — short by ${(requested - available).toLocaleString("en-IN")}`
                          : `${available.toLocaleString("en-IN")} available in this warehouse`
                        : "No stock on record in this warehouse"}
                    </p>
                  );
                })()}
              </div>
            ))}
          </div>
          <button
            type="button"
            onClick={addItem}
            className="mt-2 flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-dashed border-border text-muted-foreground hover:text-foreground hover:border-foreground/40 transition-colors"
          >
            <Plus className="h-3.5 w-3.5" /> Add Item
          </button>
        </div>

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
          <textarea className={`${inputCls} resize-none`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending || !warehouseId || validItems.length === 0}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Issuing…" : "Issue Material"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Mistake Log Modal ──────────────────────────────────────────────────────
const PROBLEM_TYPES = ["Wrong Measurement", "Fabric Defect", "Stitching Error", "Wrong Colour", "Damage", "Delay", "Other"];

function AddMistakeLogModal({ lotId, stages, onClose }: { lotId: string; stages: Stage[]; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [stageId, setStageId] = useState("");
  const [processName, setProcessName] = useState("");
  const [staffId, setStaffId] = useState("");
  const [staffName, setStaffName] = useState("");
  const [mistakeDate, setMistakeDate] = useState(today);
  const [description, setDescription] = useState("");
  const [problemType, setProblemType] = useState("");
  const [actionTaken, setActionTaken] = useState("");
  const [error, setError] = useState("");

  const createWorker = useCreateMaster("worker");
  const workers = useQuery({
    queryKey: ["production-workers"],
    queryFn: async () => (await api.get("/production/workers")).data.data as { id: string; name: string; role_title: string | null }[],
  });

  const mut = useMutation({
    mutationFn: () =>
      api.post(`/production/lots/${lotId}/mistake-logs`, {
        stage_id: stageId || undefined,
        process_name: stageId ? undefined : (processName || undefined),
        staff_id: staffId || undefined,
        staff_name: staffId ? undefined : (staffName || undefined),
        mistake_date: mistakeDate,
        description,
        problem_type: problemType || undefined,
        action_taken: actionTaken || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-mistake-logs", lotId] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to log mistake")),
  });

  return (
    <ModalShell maxWidth="max-w-lg" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <h2 className="text-lg font-semibold">Log Mistake</h2>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Process (this lot's stages)</label>
            <SearchableSelect
              value={stageId}
              onChange={setStageId}
              placeholder="— Not listed below —"
              accent={INDIGO}
              options={[
                { value: "", label: "— Not listed below —" },
                ...stages.map((s) => ({ value: s.id, label: s.stage_name })),
              ]}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Date</label>
            <DatePicker value={mistakeDate} onChange={setMistakeDate} />
          </div>
        </div>
        {!stageId && (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Process (if not listed above)</label>
            <input className={inputCls} placeholder="e.g. Cutting" maxLength={100} value={processName} onChange={(e) => setProcessName(e.target.value)} />
          </div>
        )}

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Staff / Operator</label>
            <SearchableSelect
              value={staffId}
              onChange={setStaffId}
              placeholder="— Not listed below —"
              accent={INDIGO}
              onCreate={createWorker}
              createNoun="worker"
              options={[
                { value: "", label: "— Not listed below —" },
                ...(workers.data ?? []).map((w) => ({ value: w.id, label: w.name, meta: w.role_title ?? undefined })),
              ]}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Problem Type</label>
            <SearchableSelect
              value={problemType}
              onChange={setProblemType}
              placeholder="— Select —"
              accent={INDIGO}
              options={PROBLEM_TYPES.map((p) => ({ value: p, label: p }))}
            />
          </div>
        </div>
        {!staffId && (
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Staff / operator name (if not listed above)</label>
            <input className={inputCls} placeholder="Name" maxLength={200} value={staffName} onChange={(e) => setStaffName(e.target.value)} />
          </div>
        )}

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Description *</label>
          <textarea className={`${inputCls} resize-none`} rows={3} placeholder="What happened?" value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Action Taken</label>
          <textarea className={`${inputCls} resize-none`} rows={2} placeholder="Corrective action taken, if any" value={actionTaken} onChange={(e) => setActionTaken(e.target.value)} />
        </div>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending || !description.trim()}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : "Log Mistake"}
        </button>
      </div>
    </ModalShell>
  );
}

// ── Record Output Modal: one row per SKU (size / colour) ─────────────────────
interface FGVariant { id: string; sku: string; size_id: string | null; size_name: string | null; colour_id: string | null; colour_name: string | null; is_active?: boolean }
interface FGProduct { id: string; name: string; code: string; unit_id: string | null; variants: FGVariant[] }

function RecordOutputModal({ lot, sizeById, onClose }: { lot: LotDetail; sizeById: Map<string, string>; onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [productId, setProductId] = useState(lot.style_product_id ?? "");
  const [warehouseId, setWarehouseId] = useState("");
  const [unitId, setUnitId] = useState("");
  const [outputDate, setOutputDate] = useState(today);
  const [qty, setQty] = useState<Record<string, { good: string; rejected: string }>>({});
  const [unitCost, setUnitCost] = useState("");   // blank = lot cost per piece
  const [showAll, setShowAll] = useState(false);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");

  const products = useQuery({
    queryKey: ["products", "finished_good"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "finished_good", page_size: 200 } })).data.data as FGProduct[],
  });
  const warehouses = useQuery({
    queryKey: ["master-warehouses"],
    queryFn: async () => (await api.get("/master/warehouses")).data.data as { id: string; name: string }[],
  });
  const units = useQuery({
    queryKey: ["master-units"],
    queryFn: async () => (await api.get("/master/units")).data.data as { id: string; name: string; abbreviation: string }[],
  });

  const product = (products.data ?? []).find((p) => p.id === productId);
  // Sensible defaults: the only warehouse; the product's unit, else pieces.
  useEffect(() => {
    if (!warehouseId && warehouses.data?.length === 1) setWarehouseId(warehouses.data[0].id);
  }, [warehouses.data, warehouseId]);
  useEffect(() => {
    if (unitId || !units.data) return;
    const pcs = units.data.find((u) => u.id === product?.unit_id)
      ?? units.data.find((u) => /^(pcs|pc|nos|pieces?)$/i.test(u.abbreviation || u.name) || /^pieces?$/i.test(u.name));
    if (pcs) setUnitId(pcs.id);
  }, [units.data, product?.unit_id, unitId]);

  // The lot's own colours and sizes, and the planned pieces per colour x size
  // (a garment's parts are cut to the same count, so take the largest part).
  const lotColours = new Set(lot.part_colours.map((pc) => pc.colour_id).filter(Boolean) as string[]);
  const lotSizes = new Set(lot.sizes.map((z) => z.size_id));
  const planned = new Map<string, number>();
  for (const pc of lot.part_colours) {
    for (const z of pc.sizes) {
      const k = `${pc.colour_id ?? ""}|${z.size_id}`;
      planned.set(k, Math.max(planned.get(k) ?? 0, Number(z.planned_qty) || 0));
    }
  }
  const sizeRank = new Map([...sizeById.keys()].map((id, i) => [id, i]));
  const variants = (product?.variants ?? []).filter((v) => v.is_active !== false);
  // A lot planned by size only (no part colours): the size's plan belongs to
  // its SKU when only one SKU has that size; with several colours it can't be
  // split, so none is shown rather than counting it twice.
  const sizePlan = new Map(planned.size === 0 ? lot.sizes.map((z) => [z.size_id, Number(z.planned_qty) || 0] as const) : []);
  const skusPerSize = new Map<string, number>();
  for (const v of variants) if (v.size_id) skusPerSize.set(v.size_id, (skusPerSize.get(v.size_id) ?? 0) + 1);
  const plannedFor = (v: FGVariant) =>
    planned.get(`${v.colour_id ?? ""}|${v.size_id ?? ""}`)
    ?? (v.size_id && skusPerSize.get(v.size_id) === 1 ? sizePlan.get(v.size_id) : undefined);
  const inLot = (v: FGVariant) =>
    (lotColours.size === 0 || !v.colour_id || lotColours.has(v.colour_id))
    && (lotSizes.size === 0 || !v.size_id || lotSizes.has(v.size_id));
  const canNarrow = variants.some(inLot) && variants.some((v) => !inLot(v));
  const term = search.trim().toLowerCase();
  const rows: FGVariant[] = variants.length === 0 && product
    ? [{ id: "", sku: product.code, size_id: null, size_name: null, colour_id: null, colour_name: null }]
    : variants
      .filter((v) => showAll || !canNarrow || inLot(v) || qty[v.id])
      .filter((v) => !term || [v.sku, v.size_name, v.colour_name].some((x) => x?.toLowerCase().includes(term)))
      .sort((a, b) =>
        (a.colour_name ?? "").localeCompare(b.colour_name ?? "")
        || (sizeRank.get(a.size_id ?? "") ?? 9999) - (sizeRank.get(b.size_id ?? "") ?? 9999)
        || a.sku.localeCompare(b.sku));

  const num = (x: string | undefined) => (x == null || x === "" ? 0 : Number(x));
  const entered = Object.entries(qty).filter(([, q]) => num(q.good) > 0 || num(q.rejected) > 0);
  const totalGood = entered.reduce((t, [, q]) => t + num(q.good), 0);
  const totalRejected = entered.reduce((t, [, q]) => t + num(q.rejected), 0);
  const badQty = Object.values(qty).some((q) => num(q.good) < 0 || num(q.rejected) < 0 || Number.isNaN(num(q.good)) || Number.isNaN(num(q.rejected)));
  const setRow = (id: string, field: "good" | "rejected", value: string) =>
    setQty((p) => ({ ...p, [id]: { good: p[id]?.good ?? "", rejected: p[id]?.rejected ?? "", [field]: value } }));
  const fillPlanned = () => {
    const next: Record<string, { good: string; rejected: string }> = {};
    for (const v of rows) {
      const n = plannedFor(v);
      if (n) next[v.id] = { good: String(n), rejected: qty[v.id]?.rejected ?? "" };
    }
    setQty((p) => ({ ...p, ...next }));
  };
  const hasPlanned = rows.some((v) => plannedFor(v));

  const mut = useMutation({
    mutationFn: () =>
      api.post("/production/outputs/batch", {
        production_lot_id: lot.id,
        warehouse_id: warehouseId,
        output_date: outputDate,
        product_id: productId,
        unit_id: unitId,
        unit_cost: unitCost.trim() === "" ? undefined : Number(unitCost),
        lines: entered.map(([id, q]) => ({
          variant_id: id || null,
          quantity: num(q.good),
          rejected_qty: q.rejected === "" ? undefined : num(q.rejected),
        })),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", lot.id] });
      qc.invalidateQueries({ queryKey: ["production-outputs", "lot", lot.id] });
      onClose();
    },
    onError: (e) => setError(parseApiError(e, "Couldn't record the output.")),
  });

  const lotTotal = Number(lot.cost_summary.total_actual) || 0;
  const piecesAfter = Number(lot.cost_summary.first_quality_qty || 0) + totalGood;

  // A warning only (H7): finished pieces received (good + rejected) going past
  // the good pieces of the last stage that recorded any. Lots that record no
  // stages have nothing to compare with.
  const lotOutputs = useQuery({
    queryKey: ["production-outputs", "lot", lot.id],
    queryFn: async () => (await api.get("/production/outputs", { params: { lot_id: lot.id, page_size: 200 } })).data.data as OutputRow[],
  });
  const lastMade = [...lot.stages].reverse().find((s) => (s.output_qty || 0) + (s.received_qty || 0) > 0);
  const madeQty = lastMade ? (lastMade.output_qty || 0) + (lastMade.received_qty || 0) : 0;
  const receivedBefore = (lotOutputs.data ?? []).reduce((t, o) => t + Number(o.quantity || 0) + Number(o.rejected_qty || 0), 0);
  const receivedAfter = receivedBefore + totalGood + totalRejected;
  const overMade = lastMade && totalGood + totalRejected > 0 && receivedAfter > madeQty
    ? `This brings the lot to ${receivedAfter} finished pieces, more than the ${madeQty} good pieces recorded at ${lastMade.stage_name}. You can still save.`
    : "";

  return (
    <ModalShell maxWidth="max-w-3xl" onClose={onClose}>
      <div className="flex items-center justify-between p-6 border-b">
        <div>
          <h2 className="text-lg font-semibold">Record Output</h2>
          <p className="text-xs text-muted-foreground mt-0.5">Enter the pieces received for each SKU. Leave a row blank if none came in.</p>
        </div>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-muted transition-colors">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="p-6 space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Product</label>
            <SearchableSelect
              value={productId}
              onChange={(v) => { setProductId(v); setQty({}); setShowAll(false); setSearch(""); }}
              placeholder="Select finished good"
              accent={INDIGO}
              options={(products.data ?? []).map((p) => ({ value: p.id, label: p.name, meta: p.code }))}
            />
            {lot.style_product_id && productId === lot.style_product_id && (
              <p className="text-[11px] text-muted-foreground mt-1">The style&apos;s product.</p>
            )}
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Output Date</label>
            <DatePicker value={outputDate} onChange={(v) => setOutputDate(v)} />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Warehouse</label>
            <SearchableSelect
              value={warehouseId}
              onChange={setWarehouseId}
              placeholder="Select warehouse"
              accent={INDIGO}
              options={(warehouses.data ?? []).map((w) => ({ value: w.id, label: w.name }))}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1">Unit</label>
            <SearchableSelect
              value={unitId}
              onChange={setUnitId}
              placeholder="Select unit"
              accent={INDIGO}
              options={(units.data ?? []).map((u) => ({ value: u.id, label: u.abbreviation || u.name, meta: u.abbreviation ? u.name : undefined }))}
            />
          </div>
        </div>

        {product && (
          <div>
            <div className="flex items-center gap-2 flex-wrap mb-2">
              {variants.length > 0 && (
                <input
                  className={`${inputCls} max-w-[220px]`} placeholder="Search SKU, size, colour"
                  value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search SKUs"
                />
              )}
              {canNarrow && (
                <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
                  Show all {variants.length} SKUs (not only this lot&apos;s colours and sizes)
                </label>
              )}
              {hasPlanned && (
                <button type="button" onClick={fillPlanned} className="ml-auto text-xs font-semibold hover:opacity-80" style={{ color: INDIGO }}>
                  Fill planned quantities
                </button>
              )}
            </div>
            <div className="border border-border rounded-xl overflow-hidden">
              <table className="w-full text-sm" aria-label="Output by SKU">
                <thead className="bg-muted/50 text-xs text-muted-foreground">
                  <tr>
                    <th className="text-left font-medium px-3 py-2">SKU</th>
                    <th className="text-left font-medium px-3 py-2">Colour</th>
                    <th className="text-left font-medium px-3 py-2">Size</th>
                    <th className="text-right font-medium px-3 py-2">Planned</th>
                    <th className="text-right font-medium px-3 py-2 w-32">First quality</th>
                    <th className="text-right font-medium px-3 py-2 w-28">Rejected</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.length === 0 ? (
                    <tr><td colSpan={6} className="px-3 py-4 text-center text-xs text-muted-foreground">No SKU matches.</td></tr>
                  ) : rows.map((v) => {
                    const p = plannedFor(v);
                    return (
                      <tr key={v.id || "product"} className="border-t border-border">
                        <td className="px-3 py-1.5 font-medium">{v.sku}</td>
                        <td className="px-3 py-1.5 text-muted-foreground">{v.colour_name ?? "—"}</td>
                        <td className="px-3 py-1.5 text-muted-foreground">{v.size_name ?? "—"}</td>
                        <td className="px-3 py-1.5 text-right text-muted-foreground">{p ?? "—"}</td>
                        <td className="px-3 py-1.5">
                          <input type="number" min={0} inputMode="numeric" aria-label={`First quality ${v.sku}`}
                            className={`${inputCls} text-right`} value={qty[v.id]?.good ?? ""}
                            onChange={(e) => setRow(v.id, "good", e.target.value)} />
                        </td>
                        <td className="px-3 py-1.5">
                          <input type="number" min={0} inputMode="numeric" aria-label={`Rejected ${v.sku}`}
                            className={`${inputCls} text-right`} value={qty[v.id]?.rejected ?? ""}
                            onChange={(e) => setRow(v.id, "rejected", e.target.value)} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot className="bg-muted/30 font-semibold">
                  <tr className="border-t border-border">
                    <td className="px-3 py-2" colSpan={4}>Total · {entered.length} SKU{entered.length === 1 ? "" : "s"}</td>
                    <td className="px-3 py-2 text-right">{totalGood}</td>
                    <td className="px-3 py-2 text-right">{totalRejected}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>
        )}

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Unit Cost (₹) — optional</label>
          <input type="number" min={0} step="0.01" className={`${inputCls} max-w-[200px]`} value={unitCost}
            placeholder="Lot cost per piece" onChange={(e) => setUnitCost(e.target.value)} />
          <p className="text-[11px] text-muted-foreground mt-1">
            Leave blank: every SKU is valued at the lot&apos;s actual cost ÷ all first-quality pieces recorded for the lot
            {totalGood > 0 && lotTotal > 0 && piecesAfter > 0 && <> (now {INR(lotTotal)} ÷ {piecesAfter} = {INR(lotTotal / piecesAfter)} a piece)</>}.
            Earlier outputs still in stock are re-valued the same way. Only first-quality pieces go into sellable stock.
          </p>
        </div>
        {overMade && <p className="text-sm text-amber-700" role="status" aria-label="Over-receipt warning">{overMade}</p>}
        {error && <p className="text-sm text-red-600" role="alert">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 p-6 border-t">
        <button onClick={onClose} className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
          Cancel
        </button>
        <button
          onClick={() => { setError(""); mut.mutate(); }}
          disabled={mut.isPending || !productId || !warehouseId || !unitId || entered.length === 0 || badQty}
          className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-all hover:opacity-90 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          {mut.isPending ? "Saving…" : `Record ${totalGood} pcs`}
        </button>
      </div>
    </ModalShell>
  );
}

async function downloadDeliveryChallanPdf(challanId: string, challanNumber: string) {
  const res = await api.get(`/production/stages/challans/${challanId}/delivery-challan.pdf`, {
    responseType: "blob",
  });
  const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = `DeliveryChallan_${challanNumber.replace(/\//g, "-")}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

// ── Job Work Challan Row ────────────────────────────────────────────────────────
function ChallanRow({ challan, lotId, assigneeName, onReceive }: { challan: StageChallan; lotId: string; assigneeName: string; onReceive: () => void }) {
  const qc = useQueryClient();
  const isWorker = !!challan.worker_id;
  const [billErr, setBillErr] = useState<string | null>(null);
  const billMut = useMutation({
    mutationFn: () =>
      api.patch(`/production/stages/challans/${challan.id}/bill`, {
        bill_received: true,
        bill_received_date: todayString(),
      }),
    onMutate: () => setBillErr(null),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["production-lot", lotId] }),
    onError: (e: unknown) => setBillErr(parseApiError(e, "Could not mark the bill received.")),
  });

  return (
    <div className="flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-muted/30 flex-wrap gap-2">
      {billErr && <p role="alert" className="w-full text-[11px] text-destructive order-last">{billErr}</p>}
      <div className="flex items-center gap-2">
        <span className="font-mono">{challan.challan_number}</span>
        <span className="text-muted-foreground">{assigneeName}</span>
      </div>
      <div className="flex items-center gap-2">
        <span className="text-muted-foreground">OUT {challan.out_qty} · {challan.out_date}</span>
        {challan.status === "out" ? (
          <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#A096F718", color: "#A096F7" }}>
            Out at {isWorker ? "Worker" : "Vendor"}
          </span>
        ) : (
          <span className="text-muted-foreground">
            IN {challan.in_qty} · {challan.in_date}
            {(challan.rejected_qty ?? 0) > 0 && <> · Rej {challan.rejected_qty}</>}
            {(challan.missing_qty ?? 0) > 0 && <> · Missing {challan.missing_qty}</>}
            {challan.pending_qty > 0 && <> · Pending {challan.pending_qty}</>}
          </span>
        )}
      </div>
      <div className="flex items-center gap-2">
        {challan.bill_amount != null && <span className="text-muted-foreground">{isWorker ? "Cost" : "Bill"} {INR(Number(challan.bill_amount))}</span>}
        {!isWorker && challan.status !== "out" && (
          challan.bill_received ? (
            <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#0F78FF18", color: "#0F78FF" }}>
              Bill Received
            </span>
          ) : (
            <Can perm="production.edit"><button
              onClick={() => billMut.mutate()}
              disabled={billMut.isPending}
              className="text-[11px] font-semibold hover:opacity-80 transition-opacity disabled:opacity-50"
              style={{ color: INDIGO }}
            >
              {billMut.isPending ? "Saving…" : "Mark Bill Received"}
            </button></Can>
          )
        )}
        {(challan.status === "out" || challan.status === "partial") && (
          <button onClick={onReceive} className="text-[11px] font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
            Receive
          </button>
        )}
        <button
          onClick={() => downloadDeliveryChallanPdf(challan.id, challan.challan_number)}
          className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors"
          title="Download Delivery Challan"
        >
          <Download className="h-3 w-3" />
        </button>
      </div>
    </div>
  );
}

// ── Stage Card ────────────────────────────────────────────────────────────────
function StageCard({
  stage, idx, lotId, vendorById, workerById, onEditRate, onAddEntry, onSendToVendor, onReceiveChallan, sizeById,
  isCurrent, canReopen, nextStageName, trims, onRecordTrim, lotOpen,
}: {
  stage: Stage; idx: number; lotId: string; vendorById: Map<string, string>; workerById: Map<string, string>;
  onEditRate: () => void; onAddEntry: () => void; onSendToVendor: () => void;
  onReceiveChallan: (challan: StageChallan) => void;
  sizeById: Map<string, string>;
  isCurrent: boolean; canReopen: boolean; nextStageName: string | null;
  trims: LotTrim[]; onRecordTrim: (trim: LotTrim) => void; lotOpen: boolean;
}) {
  const qc = useQueryClient();
  const [sizeDraft, setSizeDraft] = useState<Record<string, { accepted_qty: string; rejected_qty: string; rework_qty: string; defect_reason: string }>>({});
  const [sizeError, setSizeError] = useState<string | null>(null);
  // Sizes in the Size master's order (S, M, L, XL…), so rows don't move after a save.
  const sizeRank = new Map([...sizeById.keys()].map((id, i) => [id, i]));
  const sizeOrder = (id: string) => sizeRank.get(id) ?? Number.MAX_SAFE_INTEGER;
  const updateStageSizeMut = useMutation({
    mutationFn: ({ sizeId, body }: { sizeId: string; body: Record<string, unknown> }) =>
      api.patch(`/production/stages/${stage.id}/sizes/${sizeId}`, body),
    onSuccess: (res, { sizeId }) => {
      // Keep what was typed until the save is confirmed, then show the saved
      // row straight from the reply: reloading the whole lot takes seconds on
      // the live server, and until then the row would fall back to the old
      // numbers and look unsaved.
      const saved = res.data?.data as StageSize | undefined;
      if (saved) {
        qc.setQueryData<LotDetail>(["production-lot", lotId], (old) => old && {
          ...old,
          stages: old.stages.map((st) => st.id !== stage.id ? st : {
            ...st, sizes: st.sizes.map((z) => z.size_id === sizeId ? { ...z, ...saved } : z),
          }),
        });
      }
      setSizeError(null);
      setSizeDraft((p) => { const n = { ...p }; delete n[sizeId]; return n; });
      // Returned so the save stays "pending" until the lot (stage totals,
      // completion warnings, the next stage's sizes) has reloaded.
      return qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
    },
    onError: (e: unknown) => setSizeError(parseApiError(e, "Could not save this size.")),
  });
  const [confirmComplete, setConfirmComplete] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [skipping, setSkipping] = useState(false);
  const [skipReason, setSkipReason] = useState("");
  const statusMut = useMutation({
    mutationFn: (status: "completed" | "in_progress" | "pending" | "skipped") =>
      api.patch(`/production/stages/${stage.id}`, status === "skipped" ? { status, skip_reason: skipReason.trim() || null } : { status }),
    onSuccess: () => {
      setConfirmComplete(false);
      setSkipping(false);
      setStatusError(null);
      qc.invalidateQueries({ queryKey: ["production-lot", lotId] });
    },
    onError: (e: unknown) => setStatusError(parseApiError(e, "Could not update the stage.")),
  });
  // Only a stage nobody has worked on can be bypassed.
  const untouched = stage.input_qty === 0 && stage.sent_qty === 0 && stage.output_qty === 0;
  // Completion warnings come from the server, so don't judge them while a
  // size save or a reload of the lot is still on its way.
  const lotReloading = useIsFetching({ queryKey: ["production-lot", lotId], exact: true }) > 0;
  const sizesSettling = updateStageSizeMut.isPending || lotReloading;
  const onMarkComplete = () => {
    setStatusError(null);
    if (stage.completion_warnings.length > 0) setConfirmComplete(true);
    else statusMut.mutate("completed");
  };
  const sortedEntries = [...stage.entries].sort((a, b) => a.entry_date.localeCompare(b.entry_date));
  const sortedChallans = [...stage.challans].sort((a, b) => a.out_date.localeCompare(b.out_date));
  const isAssigned = !!stage.assignment_type;
  const showChallans = isAssigned || sortedChallans.length > 0;
  const pending = stage.sent_qty - stage.received_qty - stage.rejected_qty - (stage.challans ?? []).reduce((n, c) => n + (c.missing_qty ?? 0), 0);
  const pendingChallan = [...sortedChallans].reverse().find((c) => c.status === "out" || c.status === "partial");
  if (stage.status === "skipped") {
    return (
      <div className="rounded-xl border border-dashed border-border px-4 py-2.5 flex items-center gap-3 text-sm">
        <span className="text-xs font-mono text-muted-foreground">{idx + 1}</span>
        <span className="font-semibold line-through text-muted-foreground">{stage.stage_name}</span>
        <span className="text-xs text-muted-foreground flex-1 truncate">
          {stage.skip_reason ? `Skipped — ${stage.skip_reason}` : "Skipped"}
          {stage.planned_qty != null && ` · ${stage.planned_qty} pcs passed straight on`}
        </span>
        {canReopen && (
          <Can perm="production.edit">
            <button
              onClick={() => statusMut.mutate("pending")}
              disabled={statusMut.isPending}
              className="text-[11px] font-semibold text-muted-foreground hover:text-foreground hover:underline disabled:opacity-40"
            >
              Un-skip
            </button>
          </Can>
        )}
        <StatusBadge status="skipped" />
        {statusError && <span className="text-xs" style={{ color: "#1D0DB0" }}>{statusError}</span>}
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-border overflow-hidden">
      <div className="flex items-center gap-3 px-4 py-2.5 bg-muted/30 border-b border-border">
        <span className="text-xs font-mono text-muted-foreground">{idx + 1}</span>
        <span className="text-sm font-semibold flex-1">{stage.stage_name}</span>
        {isCurrent && (
          <Can perm="production.edit">
            <button
              onClick={onMarkComplete}
              disabled={statusMut.isPending || confirmComplete || sizesSettling}
              className="px-2 py-0.5 rounded text-[11px] font-semibold text-white disabled:opacity-40"
              style={{ background: INDIGO }}
              title={nextStageName ? `Complete this stage and move on to ${nextStageName}` : "Complete the final stage"}
            >
              {nextStageName ? `Complete & Move to ${nextStageName}` : "Mark Complete"}
            </button>
          </Can>
        )}
        {isCurrent && untouched && !skipping && (
          <Can perm="production.edit">
            <button
              onClick={() => { setStatusError(null); setSkipping(true); }}
              className="text-[11px] font-semibold text-muted-foreground hover:text-foreground hover:underline"
              title="Bypass this stage — its planned pieces pass straight to the next one"
            >
              Skip stage
            </button>
          </Can>
        )}
        {canReopen && (
          <Can perm="production.edit">
            <button
              onClick={() => statusMut.mutate("in_progress")}
              disabled={statusMut.isPending}
              className="text-[11px] font-semibold text-muted-foreground hover:text-foreground underline-offset-2 hover:underline disabled:opacity-40"
              title="Reopen this stage to correct its entries"
            >
              Reopen
            </button>
          </Can>
        )}
        <StatusBadge status={stage.status} />
      </div>
      {confirmComplete && stage.completion_warnings.length > 0 && (
        <div className="px-4 py-3 border-b border-border text-xs" style={{ background: "#F59E0B14" }}>
          <p className="font-semibold" style={{ color: "#B45309" }}>
            Some details for {stage.stage_name} look incomplete:
          </p>
          <ul className="list-disc ml-4 mt-1.5 space-y-0.5" style={{ color: "#92400E" }}>
            {stage.completion_warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
          <div className="flex items-center gap-2 mt-3">
            <button
              onClick={() => statusMut.mutate("completed")}
              disabled={statusMut.isPending || sizesSettling}
              className="px-3 py-1 rounded text-[11px] font-semibold text-white disabled:opacity-40"
              style={{ background: "#B45309" }}
            >
              {statusMut.isPending ? "Completing…" : "Complete anyway"}
            </button>
            <button
              onClick={() => setConfirmComplete(false)}
              className="px-3 py-1 rounded text-[11px] font-semibold border border-border hover:bg-muted"
            >
              Go back and fill them in
            </button>
          </div>
        </div>
      )}
      {skipping && (
        <div className="px-4 py-3 border-b border-border text-xs bg-muted/30">
          <p className="font-semibold">Skip {stage.stage_name}?</p>
          <p className="text-muted-foreground mt-0.5">
            Its {stage.planned_qty ?? "planned"} pieces go straight to {nextStageName ?? "the end of the lot"}. You can un-skip it until a later stage is completed.
          </p>
          <div className="flex items-center gap-2 mt-2">
            <input
              className={`${inputCls} max-w-xs`}
              placeholder="Reason, e.g. Not needed for this order"
              value={skipReason}
              onChange={(e) => setSkipReason(e.target.value)}
              autoFocus
            />
            <button
              onClick={() => statusMut.mutate("skipped")}
              disabled={statusMut.isPending}
              className="px-3 py-1.5 rounded text-[11px] font-semibold text-white disabled:opacity-40"
              style={{ background: INDIGO }}
            >
              {statusMut.isPending ? "Skipping…" : "Skip stage"}
            </button>
            <button onClick={() => setSkipping(false)} className="px-3 py-1.5 rounded text-[11px] font-semibold border border-border hover:bg-muted">
              Cancel
            </button>
          </div>
        </div>
      )}
      {statusError && (
        <div className="px-4 py-2 border-b border-border text-xs" style={{ background: "#1D0DB012", color: "#1D0DB0" }}>
          {statusError}
        </div>
      )}
      <div className="px-4 py-3 grid grid-cols-4 gap-3 text-xs border-b border-border">
        <div><p className="text-muted-foreground">Tolerance</p><p className="font-medium mt-0.5">{stage.tolerance_pct != null ? `${Number(stage.tolerance_pct)}%` : "—"}</p></div>
        <div><p className="text-muted-foreground">Input / Output Unit</p><p className="font-medium mt-0.5">{stage.input_unit ?? "—"} / {stage.output_unit ?? "—"}</p></div>
        <div><p className="text-muted-foreground">Planned Rate</p><p className="font-medium mt-0.5">{stage.planned_rate != null ? INR(Number(stage.planned_rate)) : "—"}</p></div>
        <div className="flex items-start justify-between">
          <div>
            <p className="text-muted-foreground">Rate / Pc</p>
            <p className="font-medium mt-0.5">{stage.rate_per_pc != null ? INR(Number(stage.rate_per_pc)) : "—"}</p>
          </div>
          <Can perm="production.edit"><button onClick={onEditRate} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Edit rate">
            <Pencil className="h-3 w-3" />
          </button></Can>
        </div>
      </div>
      {stage.input_weight_kg != null && (
        <div className="px-4 py-3 grid grid-cols-5 gap-3 text-xs border-b border-border">
          <div><p className="text-muted-foreground">Input Weight</p><p className="font-medium mt-0.5">{Number(stage.input_weight_kg)} kg</p></div>
          <div><p className="text-muted-foreground">Output Weight</p><p className="font-medium mt-0.5">{stage.output_weight_kg != null ? `${Number(stage.output_weight_kg)} kg` : "—"}</p></div>
          <div>
            <p className="text-muted-foreground">Variance</p>
            {stage.within_tolerance != null ? (
              <span
                className="inline-block mt-0.5 px-2 py-0.5 rounded text-[11px] font-bold"
                style={stage.within_tolerance ? { background: "#0F78FF18", color: "#0F78FF" } : { background: "#1D0DB018", color: "#1D0DB0" }}
              >
                {Number(stage.variance_kg).toFixed(2)} kg · {stage.within_tolerance ? "Within Tolerance" : "Above Tolerance"}
              </span>
            ) : <p className="font-medium mt-0.5">—</p>}
          </div>
          <div><p className="text-muted-foreground">Weight / Piece</p><p className="font-medium mt-0.5">{stage.weight_per_piece != null ? `${Number(stage.weight_per_piece)} kg` : "—"}</p></div>
          <div><p className="text-muted-foreground">Rate / Kg</p><p className="font-medium mt-0.5">{stage.effective_rate_per_kg != null ? INR(Number(stage.effective_rate_per_kg)) : "—"}</p></div>
        </div>
      )}
      <div className="px-4 py-3 grid grid-cols-5 gap-3 text-xs border-b border-border bg-muted/10">
        <div>
          <p className="text-muted-foreground">Planned Qty</p>
          <p className="font-medium mt-0.5">{stage.planned_qty ?? "—"}</p>
        </div>
        {isAssigned ? (
          <>
            <div><p className="text-muted-foreground">Sent OUT</p><p className="font-medium mt-0.5">{stage.sent_qty}</p></div>
            <div>
              <p className="text-muted-foreground">First Quality</p>
              <p className="font-medium mt-0.5">
                {stage.received_qty}
                {pending > 0 && <span className="ml-1.5 text-[11px]" style={{ color: "#A096F7" }}>({pending} pending)</span>}
              </p>
            </div>
          </>
        ) : (
          <>
            <div><p className="text-muted-foreground">Input</p><p className="font-medium mt-0.5">{stage.input_qty}</p></div>
            <div><p className="text-muted-foreground">Output</p><p className="font-medium mt-0.5">{stage.output_qty}</p></div>
          </>
        )}
        <div>
          <p className="text-muted-foreground">Rejected</p>
          <p className="font-medium mt-0.5 text-[#1D0DB0]">{stage.rejected_qty}</p>
          {stage.missing_qty > 0 && <p className="text-[11px] mt-0.5" style={{ color: "#B45309" }}>Missing {stage.missing_qty}</p>}
        </div>
        <div><p className="text-muted-foreground">Bill Amount</p><p className="font-semibold mt-0.5" style={{ color: INDIGO }}>{stage.bill_amount != null ? INR(Number(stage.bill_amount)) : "—"}</p></div>
      </div>
      <StageSubProcesses
        stageId={stage.id} lotId={lotId} subProcesses={stage.sub_processes ?? []} editable={lotOpen}
        acceptedQty={stage.accepted_qty} rateFromSubProcesses={stage.rate_from_sub_processes}
      />
      {!stage.rate_from_sub_processes && stage.operations.some((op) => op.estimated_cost_share != null) && (
        <div className="px-4 py-3 border-b border-border">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-2">
            Operations <span className="normal-case font-normal">(estimated split of the Bill Amount above — not a separate charge)</span>
          </p>
          <div className="flex gap-4 flex-wrap text-xs">
            {stage.operations.map((op) => (
              <div key={op.name}>
                <span className="font-medium">{op.name}</span>
                <span className="text-muted-foreground ml-1.5">
                  {op.planned_rate != null ? `₹${op.planned_rate}/pc` : "no rate"}
                  {op.estimated_cost_share != null && ` · ~${INR(Number(op.estimated_cost_share))}`}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
      {stage.sizes.length > 0 && (
        <div className="px-4 py-3 border-b border-border">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-2">Size-wise</p>
          {sizeError && <p className="text-xs text-destructive mb-2">{sizeError}</p>}
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="py-1 pr-3">Size</th>
                  <th className="py-1 pr-3 text-right">In</th>
                  <th className="py-1 pr-3 text-right">Accepted</th>
                  <th className="py-1 pr-3 text-right">Rejected</th>
                  <th className="py-1 pr-3 text-right">Rework</th>
                  <th className="py-1 pr-3 text-right">Pending</th>
                  <th className="py-1 pr-3">Defect Reason</th>
                  <th className="py-1"></th>
                </tr>
              </thead>
              <tbody>
                {[...stage.sizes].sort((a, b) => sizeOrder(a.size_id) - sizeOrder(b.size_id)).map((sz) => {
                  const draft = sizeDraft[sz.size_id] ?? {
                    accepted_qty: String(sz.accepted_qty), rejected_qty: String(sz.rejected_qty),
                    rework_qty: String(sz.rework_qty), defect_reason: sz.defect_reason ?? "",
                  };
                  const dirty = sizeDraft[sz.size_id] !== undefined;
                  return (
                    <tr key={sz.id} className="border-t border-border">
                      <td className="py-1.5 pr-3 font-medium">{sizeById.get(sz.size_id) ?? "—"}</td>
                      <td className="py-1.5 pr-3 text-right">{sz.input_qty}</td>
                      <td className="py-1.5 pr-3 text-right">
                        <input type="number" min="0" className="w-16 rounded border border-input bg-background px-1.5 py-0.5 text-right" value={draft.accepted_qty}
                          onChange={(e) => setSizeDraft((p) => ({ ...p, [sz.size_id]: { ...draft, accepted_qty: e.target.value } }))} />
                      </td>
                      <td className="py-1.5 pr-3 text-right">
                        <input type="number" min="0" className="w-16 rounded border border-input bg-background px-1.5 py-0.5 text-right" value={draft.rejected_qty}
                          onChange={(e) => setSizeDraft((p) => ({ ...p, [sz.size_id]: { ...draft, rejected_qty: e.target.value } }))} />
                      </td>
                      <td className="py-1.5 pr-3 text-right">
                        <input type="number" min="0" className="w-16 rounded border border-input bg-background px-1.5 py-0.5 text-right" value={draft.rework_qty}
                          onChange={(e) => setSizeDraft((p) => ({ ...p, [sz.size_id]: { ...draft, rework_qty: e.target.value } }))} />
                      </td>
                      <td className="py-1.5 pr-3 text-right text-muted-foreground">{sz.pending_qty}</td>
                      <td className="py-1.5 pr-3">
                        <input className="w-32 rounded border border-input bg-background px-1.5 py-0.5" maxLength={200} value={draft.defect_reason}
                          onChange={(e) => setSizeDraft((p) => ({ ...p, [sz.size_id]: { ...draft, defect_reason: e.target.value } }))} />
                      </td>
                      <td className="py-1.5">
                        <Can perm="production.edit">
                          <button
                            disabled={!dirty || updateStageSizeMut.isPending}
                            onClick={() => {
                              updateStageSizeMut.mutate({
                                sizeId: sz.size_id,
                                body: {
                                  accepted_qty: Number(draft.accepted_qty) || 0,
                                  rejected_qty: Number(draft.rejected_qty) || 0,
                                  rework_qty: Number(draft.rework_qty) || 0,
                                  defect_reason: draft.defect_reason || null,
                                },
                              });
                            }}
                            className="px-2 py-0.5 rounded text-[11px] font-semibold text-white disabled:opacity-40"
                            style={{ background: INDIGO }}
                          >
                            Save
                          </button>
                        </Can>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {trims.length > 0 && (
        <div className="px-4 py-3 border-b border-border">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-2">Trims for this stage</p>
          <div className="space-y-1.5">
            {trims.map((t) => (
              <div key={t.id} className="flex items-center justify-between gap-3 text-xs px-3 py-1.5 rounded-lg bg-muted/30">
                <div className="flex items-center gap-2 min-w-0">
                  {t.trim_type && <span className="text-[11px] px-1.5 py-0.5 rounded flex-shrink-0" style={{ background: `${INDIGO}14`, color: INDIGO }}>{t.trim_type}</span>}
                  <span className="font-medium truncate">{t.trim_name}</span>
                </div>
                <div className="flex items-center gap-3 flex-shrink-0">
                  <span className="text-muted-foreground">
                    Planned {t.planned_qty != null ? `${Number(t.planned_qty).toLocaleString("en-IN")} ${t.unit ?? ""}` : "—"}
                  </span>
                  <span className="font-medium">
                    Used {t.actual_qty != null ? `${Number(t.actual_qty).toLocaleString("en-IN")} ${t.unit ?? ""}` : "—"}
                  </span>
                  <Can perm="production.edit"><button onClick={() => onRecordTrim(t)} className="p-1 rounded hover:bg-muted text-muted-foreground" title="Record what was used">
                    <Pencil className="h-3 w-3" />
                  </button></Can>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="px-4 py-3 border-b border-border">
        <div className="flex items-center justify-between mb-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Entries</p>
          <div className="flex items-center gap-3">
            {pendingChallan ? (
              <Can perm="production.edit"><button onClick={() => onReceiveChallan(pendingChallan)} className="flex items-center gap-1 text-[11px] font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
                <Inbox className="h-3 w-3" /> Receive
              </button></Can>
            ) : (
              <Can perm="production.edit"><button onClick={onSendToVendor} className="flex items-center gap-1 text-[11px] font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
                <Truck className="h-3 w-3" /> Send
              </button></Can>
            )}
            <Can perm="production.edit"><button onClick={onAddEntry} className="flex items-center gap-1 text-[11px] font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
              <Plus className="h-3 w-3" /> Log Entry
            </button></Can>
          </div>
        </div>
        {sortedEntries.length === 0 ? (
          <p className="text-xs text-muted-foreground">No entries logged yet.</p>
        ) : (
          <div className="space-y-1.5">
            {sortedEntries.map((e) => (
              <div key={e.id} className="flex items-center justify-between text-xs px-3 py-1.5 rounded-lg bg-muted/30">
                <span className="text-muted-foreground">{e.entry_date}</span>
                <span>
                  {stage.stage_type === "cutting"
                    ? `${e.input_weight_kg != null ? `Fabric ${Number(e.input_weight_kg)} kg · ` : ""}Out ${e.pieces_out}${e.balance_kg != null ? ` · Left ${Number(e.balance_kg)} kg ${e.balance_action === "return" ? "returned" : "wasted"}` : ""}`
                    : `In ${e.pieces_in} · Out ${e.pieces_out}`}
                  {" · "}Rej {e.rejected}
                  {e.missing > 0 && <>{" · "}<span style={{ color: "#B45309" }}>Missing {e.missing}</span></>}
                </span>
                <span className="text-muted-foreground">{[e.operator, e.machine].filter(Boolean).join(" · ") || "—"}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      {showChallans && (
        <div className="px-4 py-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-2">Job Work / Assignments</p>
          {sortedChallans.length === 0 ? (
            <p className="text-xs text-muted-foreground">No assignments sent yet.</p>
          ) : (
            <div className="space-y-1.5">
              {sortedChallans.map((c) => (
                <ChallanRow
                  key={c.id} challan={c} lotId={lotId}
                  assigneeName={(c.worker_id ? workerById.get(c.worker_id) : c.vendor_id ? vendorById.get(c.vendor_id) : null) ?? "—"}
                  onReceive={() => onReceiveChallan(c)}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function LotDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();

  const [showEdit, setShowEdit] = useState(false);
  const [rateStage, setRateStage] = useState<Stage | null>(null);
  const [entryStage, setEntryStage] = useState<Stage | null>(null);
  const [actualCost, setActualCost] = useState<LotAdditionalCost | null>(null);
  const [actualTrim, setActualTrim] = useState<LotTrim | null>(null);
  const [actualPacking, setActualPacking] = useState<LotPackingMaterial | null>(null);
  const [misReturnItem, setMisReturnItem] = useState<MISItem | null>(null);
  const [showAddCost, setShowAddCost] = useState(false);
  const [vendorStage, setVendorStage] = useState<Stage | null>(null);
  const [receiveChallan, setReceiveChallan] = useState<StageChallan | null>(null);
  const [showAddStage, setShowAddStage] = useState(false);
  const [showCloseEarly, setShowCloseEarly] = useState(false);
  const [skipUpcomingId, setSkipUpcomingId] = useState<string | null>(null);
  const [upcomingReason, setUpcomingReason] = useState("");
  const [upcomingError, setUpcomingError] = useState<string | null>(null);
  const [showIssueMaterial, setShowIssueMaterial] = useState(false);
  const [showStartFabric, setShowStartFabric] = useState(false);
  const [completeFabricEntry, setCompleteFabricEntry] = useState<FabricProcessing | null>(null);
  const [editFabricEntry, setEditFabricEntry] = useState<FabricProcessing | null>(null);
  const [showRecordOutput, setShowRecordOutput] = useState(false);
  const [showSendEarly, setShowSendEarly] = useState(false);
  const [showAddMistake, setShowAddMistake] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [showEditPrice, setShowEditPrice] = useState(false);
  const [deleteErr, setDeleteErr] = useState<string | null>(null);
  const [reportBusy, setReportBusy] = useState<"download" | "preview" | null>(null);
  const [reportErr, setReportErr] = useState<string | null>(null);

  const { data: lot, isLoading, isError, error: lotError, refetch: refetchLot, isFetching: lotFetching } = useQuery({
    queryKey: ["production-lot", id],
    queryFn: async () => (await api.get(`/production/lots/${id}`)).data.data as LotDetail,
    enabled: !!id,
    // A missing lot, another company's lot or no access won't fix itself on retry.
    retry: (count, e) => {
      const st = (e as { response?: { status?: number } })?.response?.status;
      return !(st === 403 || st === 404 || st === 422) && count < 2;
    },
  });

  const sizes = useQuery({
    queryKey: ["master-sizes"],
    queryFn: async () => (await api.get("/master/sizes")).data.data as Size[],
  });

  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string; hex_code: string | null }[],
  });

  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string }[],
  });

  const workers = useQuery({
    queryKey: ["production-workers"],
    queryFn: async () => (await api.get("/production/workers")).data.data as Worker[],
  });

  const misQuery = useQuery({
    queryKey: ["production-mis", "lot", id],
    queryFn: async () => (await api.get("/production/mis", { params: { lot_id: id, page_size: 200 } })).data.data as MISRow[],
    enabled: !!id,
  });

  const outputsQuery = useQuery({
    queryKey: ["production-outputs", "lot", id],
    queryFn: async () => (await api.get("/production/outputs", { params: { lot_id: id, page_size: 200 } })).data.data as OutputRow[],
    enabled: !!id,
  });

  const mistakeLogsQuery = useQuery({
    queryKey: ["production-mistake-logs", id],
    queryFn: async () => (await api.get(`/production/lots/${id}/mistake-logs`)).data.data as MistakeLog[],
    enabled: !!id,
  });
  const bomQuery = useQuery({
    queryKey: ["production-lot", id, "bom"],
    queryFn: async () => (await api.get(`/production/lots/${id}/bom`)).data.data as LotBom,
    enabled: !!id,
  });
  const auditQuery = useQuery({
    queryKey: ["production-lot", id, "audit"],
    queryFn: async () => (await api.get(`/production/lots/${id}/audit-log`)).data.data as AuditEntry[],
    enabled: !!id,
  });
  const summaryQuery = useQuery({
    queryKey: ["production-lot", id, "summary"],
    queryFn: async () => (await api.get(`/production/lots/${id}/summary`)).data.data as LotProductionSummary,
    enabled: !!id,
  });
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [confirmMistakeId, setConfirmMistakeId] = useState<string | null>(null);
  const deleteMistakeLogMut = useMutation({
    mutationFn: (logId: string) => api.delete(`/production/lots/mistake-logs/${logId}`),
    onMutate: () => setActionErr(null),
    onSuccess: () => {
      setConfirmMistakeId(null);
      qc.invalidateQueries({ queryKey: ["production-mistake-logs", id] });
    },
    onError: (e: unknown) => {
      setConfirmMistakeId(null);
      setActionErr(parseApiError(e, "Could not delete this mistake log."));
    },
  });

  const [stageGateMsg, setStageGateMsg] = useState<string | null>(null);
  const statusMut = useMutation({
    mutationFn: (status: string) => api.post(`/production/lots/${id}/status`, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", id] });
      qc.invalidateQueries({ queryKey: ["production-lots"] });
    },
    onError: (e: unknown) => {
      setStageGateMsg(parseApiError(e, "This lot isn't ready to advance yet."));
    },
  });

  const reopenMut = useMutation({
    mutationFn: () => api.post(`/production/lots/${id}/reopen`),
    onMutate: () => setActionErr(null),
    onError: (e: unknown) => setActionErr(parseApiError(e, "Could not reopen this lot.")),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lot", id] });
      qc.invalidateQueries({ queryKey: ["production-lots"] });
    },
  });

  const upcomingStatusMut = useMutation({
    mutationFn: ({ stageId, status }: { stageId: string; status: "skipped" | "pending" }) =>
      api.patch(`/production/stages/${stageId}`, status === "skipped" ? { status, skip_reason: upcomingReason.trim() || null } : { status }),
    onSuccess: () => {
      setSkipUpcomingId(null);
      setUpcomingReason("");
      setUpcomingError(null);
      qc.invalidateQueries({ queryKey: ["production-lot", id] });
    },
    onError: (e: unknown) => setUpcomingError(parseApiError(e, "Could not update that stage.")),
  });

  const deleteMut = useMutation({
    mutationFn: () => api.delete(`/production/lots/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lots"] });
      router.push("/production/lots");
    },
    onError: (e: unknown) => setDeleteErr(parseApiError(e, "Failed to delete lot")),
  });

  async function handleReport(mode: "download" | "preview") {
    if (!lot) return;
    setReportBusy(mode);
    setReportErr(null);
    try {
      const res = await api.get(`/production/lots/${lot.id}/report.pdf`, {
        params: { preview: mode === "preview" },
        responseType: "blob",
      });
      const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
      if (mode === "preview") {
        window.open(blobUrl, "_blank");
      } else {
        const disposition = res.headers["content-disposition"] as string | undefined;
        const match = disposition?.match(/filename="?([^"]+)"?/);
        const filename = match?.[1] ?? `Production_Report_${lot.lot_number.replace(/\//g, "-")}.pdf`;
        const a = document.createElement("a");
        a.href = blobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
    } catch {
      setReportErr("Failed to generate the report. Please try again.");
    } finally {
      setReportBusy(null);
    }
  }

  if (isError && !lot) {
    const st = (lotError as { response?: { status?: number } })?.response?.status;
    const title = st === 404 || st === 422 ? "Lot not found" : st === 403 ? "No access" : "Could not load this lot";
    const body = st === 404 || st === 422
      ? "This lot doesn't exist or has been deleted."
      : st === 403
        ? "You don't have permission to view production lots."
        : parseApiError(lotError, "Something went wrong while loading this lot.");
    return (
      <div className="p-8 max-w-xl space-y-3" role="alert">
        <h1 className="text-lg font-semibold">{title}</h1>
        <p className="text-sm text-muted-foreground">{body}</p>
        <div className="flex gap-2">
          <button onClick={() => router.push("/production/lots")}
            className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors">
            Back to lots
          </button>
          {st !== 404 && st !== 422 && st !== 403 && (
            <button onClick={() => refetchLot()} disabled={lotFetching}
              className="px-4 py-2 text-sm rounded-xl text-white font-semibold disabled:opacity-50" style={{ background: INDIGO }}>
              {lotFetching ? "Trying…" : "Try again"}
            </button>
          )}
        </div>
      </div>
    );
  }

  if (isLoading || !lot) {
    return <div className="p-8"><p className="text-sm text-muted-foreground">Loading lot…</p></div>;
  }

  const sizeById = new Map((sizes.data ?? []).map((s) => [s.id, s.name]));
  const vendorById = new Map((vendors.data ?? []).map((v) => [v.id, v.name]));
  const workerById = new Map((workers.data ?? []).map((w) => [w.id, w.name]));
  const colourById = new Map((colours.data ?? []).map((c) => [c.id, c.name]));
  const nextStatus = STATUS_FLOW[lot.status];

  // Stages unlock one at a time: everything already completed plus the first
  // open stage is shown; later stages are listed as upcoming until then.
  const lotOpen = !["completed", "cancelled"].includes(lot.status);
  const firstOpenIdx = lot.stages.findIndex((s) => !stageDone(s));
  const currentStageIdx = firstOpenIdx === -1 ? -1 : firstOpenIdx;
  const visibleStages = firstOpenIdx === -1 ? lot.stages : lot.stages.slice(0, firstOpenIdx + 1);
  const upcomingStages = firstOpenIdx === -1 ? [] : lot.stages.slice(firstOpenIdx + 1);
  const lastCompletedIdx = firstOpenIdx === -1 ? lot.stages.length - 1 : firstOpenIdx - 1;

  const cs = lot.cost_summary;
  // Trims show on their stage; only those without one get a card of their own.
  const unlinkedTrims = lot.trims.filter((t) => !t.stage_id || !lot.stages.some((st) => st.id === t.stage_id));

  return (
    <div className="p-8 space-y-8 max-w-6xl">
      <div className="flex items-start gap-4">
        <button onClick={() => router.push("/production/lots")} aria-label="Back to lots" className="mt-1 p-2 rounded-lg hover:bg-muted text-muted-foreground transition-colors">
          <ArrowLeft className="h-4 w-4" />
        </button>
        <div className="flex-1 flex items-start justify-between gap-4 flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / LOTS</p>
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="text-2xl font-bold tracking-tight">{lot.lot_number}</h1>
              <StatusBadge status={lot.status} />
            </div>
            <div className="flex gap-2 flex-wrap mt-3">
              {lot.style_name && (
                <span className="text-xs px-2.5 py-1 rounded" style={{ background: `${INDIGO}18`, color: INDIGO }}>
                  {styleLabel(lot.style_name, lot.style_code)}{lot.style_version ? ` v${lot.style_version}` : ""}
                </span>
              )}
              {lot.order_ref && <span className="text-xs px-2.5 py-1 rounded bg-muted">Order: {lot.order_ref}</span>}
              {lot.season && <span className="text-xs px-2.5 py-1 rounded bg-muted">{lot.season}</span>}
              {lot.delivery_date && <span className="text-xs px-2.5 py-1 rounded bg-muted">Delivery: {fmtDate(lot.delivery_date)}</span>}
              {lot.final_output_unit && <span className="text-xs px-2.5 py-1 rounded bg-muted">Unit: {lot.final_output_unit}</span>}
              {lot.colour_id && (
                <span className="text-xs px-2.5 py-1 rounded bg-muted">
                  Colour: {colourById.get(lot.colour_id) ?? "—"}
                </span>
              )}
              {lot.planned_weight_kg != null && (
                <span className="text-xs px-2.5 py-1 rounded bg-muted">
                  {lot.actual_weight_kg != null ? `${lot.actual_weight_kg} / ` : ""}{lot.planned_weight_kg} kg
                </span>
              )}
            </div>
            {lot.notes && <p className="text-sm text-muted-foreground mt-3">{lot.notes}</p>}
          </div>
          <div className="flex items-center gap-2 flex-shrink-0 flex-wrap justify-end">
            <button
              onClick={() => handleReport("preview")}
              disabled={reportBusy !== null}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted transition-colors disabled:opacity-50"
            >
              <FileText className="h-4 w-4" /> {reportBusy === "preview" ? "Generating…" : "Preview Report"}
            </button>
            <button
              onClick={() => handleReport("download")}
              disabled={reportBusy !== null}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-50"
              style={{ background: INDIGO }}
            >
              <Download className="h-4 w-4" /> {reportBusy === "download" ? "Generating…" : "Download Production Report"}
            </button>
            {nextStatus && lot.status !== "cancelled" && (
              <Can perm="production.edit"><button
                onClick={() => statusMut.mutate(nextStatus)}
                disabled={statusMut.isPending}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 disabled:opacity-50"
                style={{ background: STATUS_HEX[nextStatus] }}
              >
                {statusMut.isPending ? "Updating…" : <>Advance to {nextStatus.replace(/_/g, " ")} <ChevronRight className="h-4 w-4" /></>}
              </button></Can>
            )}
            {lotOpen && (
              <Can perm="production.edit"><button
                onClick={() => setShowCloseEarly(true)}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-sm font-semibold border transition-colors hover:bg-muted"
                style={{ color: "#B45309", borderColor: "#B453094D" }}
                title="Close this lot now without finishing every stage"
              >
                <Flag className="h-4 w-4" /> Close early
              </button></Can>
            )}
            {(lot.status === "cancelled" || lot.status === "completed") && (
              <Can perm="production.edit"><button
                onClick={() => reopenMut.mutate()}
                disabled={reopenMut.isPending}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 disabled:opacity-50"
                style={{ background: INDIGO }}
              >
                <RotateCcw className="h-4 w-4" /> {reopenMut.isPending ? "Reopening…" : "Reopen"}
              </button></Can>
            )}
            <Can perm="production.edit"><button
              onClick={() => setShowEdit(true)}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted transition-colors"
            >
              <Pencil className="h-4 w-4" /> Edit
            </button></Can>
            <Can perm="production.delete"><button
              onClick={() => { setDeleteErr(null); setConfirmDelete(true); }}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border transition-colors"
              style={{ color: "#1D0DB0", borderColor: "#1D0DB04D" }}
            >
              <Trash2 className="h-4 w-4" /> Delete
            </button></Can>
          </div>
        </div>
      </div>
      {reportErr && (
        <p className="text-xs px-3 py-2 rounded-lg -mt-4" style={{ background: "#1D0DB00D", color: "#1D0DB0" }}>
          {reportErr}
        </p>
      )}
      {actionErr && (
        <div role="alert" className="flex items-center justify-between gap-3 text-xs px-3 py-2 rounded-lg -mt-4" style={{ background: "#1D0DB00D", color: "#1D0DB0" }}>
          <span>{actionErr}</span>
          <button onClick={() => setActionErr(null)} aria-label="Dismiss" className="p-0.5 rounded hover:bg-muted"><X className="h-3 w-3" /></button>
        </div>
      )}

      {lot.closed_early_reason && (
        <div className="flex items-start gap-2 rounded-xl px-4 py-3 text-sm -mt-4" style={{ background: "#B4530914", color: "#92400E" }}>
          <Flag className="h-4 w-4 mt-0.5 flex-shrink-0" />
          <p>
            <span className="font-semibold">Closed early</span>
            {lot.closed_at && ` on ${new Date(lot.closed_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}`}
            {" — "}{lot.closed_early_reason}
          </p>
        </div>
      )}

      {/* Profitability — actual production economics */}
      <Card
        title="Profitability"
        subtitle="Actual cost, selling price and margin per saleable piece"
        action={
          <span
            className="text-[11px] font-bold px-2.5 py-1 rounded whitespace-nowrap"
            style={cs.is_final ? { background: "#0F78FF18", color: "#0F78FF" } : { background: "#A096F718", color: "#A096F7" }}
          >
            {cs.is_final ? "Final" : "Estimated — production in progress"}
          </span>
        }
      >
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">First Quality Pieces</p>
            <p className="text-2xl font-bold mt-1">{Number(cs.first_quality_qty).toLocaleString("en-IN")}</p>
            {boxesLabel(Number(cs.first_quality_qty), lot.pieces_per_box) && (
              <p className="text-[11px] text-muted-foreground mt-0.5">{boxesLabel(Number(cs.first_quality_qty), lot.pieces_per_box)}</p>
            )}
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Cost / Piece</p>
            <p className="text-2xl font-bold mt-1" style={{ color: INDIGO }}>
              {cs.cost_per_first_quality_piece != null ? INR(Number(cs.cost_per_first_quality_piece)) : "—"}
            </p>
            {cs.first_quality_qty === 0 && <p className="text-[11px] text-muted-foreground mt-0.5">No saleable output yet</p>}
          </div>
          <div>
            <div className="flex items-center gap-1.5">
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Selling Price / Piece</p>
              <Can perm="production.edit"><button onClick={() => setShowEditPrice(true)} className="p-0.5 rounded hover:bg-muted text-muted-foreground transition-colors" title="Set selling price">
                <Pencil className="h-3 w-3" />
              </button></Can>
            </div>
            {cs.actual_selling_price_per_piece != null ? (
              <>
                <p className="text-2xl font-bold mt-1">{INR(Number(cs.actual_selling_price_per_piece))}</p>
                {cs.selling_price_source && <p className="text-[11px] text-muted-foreground mt-0.5">{cs.selling_price_source}</p>}
                {Number(cs.dispatched_qty) > 0 && (
                  <p className="text-[11px] text-muted-foreground mt-0.5" data-testid="roi-sent-early">
                    Sent early: {Number(cs.dispatched_qty)} pcs · {INR(Number(cs.dispatched_revenue))}
                  </p>
                )}
              </>
            ) : (
              <>
                <p className="text-lg font-semibold mt-1.5 text-muted-foreground">Not configured</p>
                <p className="text-[11px] text-muted-foreground mt-0.5">No sales order or product MRP</p>
              </>
            )}
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Profit / Piece</p>
            <p className="text-2xl font-bold mt-1" style={{ color: cs.profit_per_piece == null ? undefined : Number(cs.profit_per_piece) >= 0 ? "#0F78FF" : "#1D0DB0" }}>
              {cs.profit_per_piece != null ? INR(Number(cs.profit_per_piece)) : "—"}
            </p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Gross Margin</p>
            <p className="text-2xl font-bold mt-1" style={{ color: cs.gross_margin_pct == null ? undefined : Number(cs.gross_margin_pct) >= 0 ? "#0F78FF" : "#1D0DB0" }}>
              {cs.gross_margin_pct != null ? `${Number(cs.gross_margin_pct).toFixed(2)}%` : "—"}
            </p>
          </div>
        </div>
        <div className="grid grid-cols-3 gap-4 mt-5 pt-5 border-t border-border">
          <div>
            <p className="text-xs text-muted-foreground">Total Revenue</p>
            <p className="text-lg font-semibold mt-1">{cs.actual_revenue != null ? INR(Number(cs.actual_revenue)) : "—"}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Total Actual Cost</p>
            <p className="text-lg font-semibold mt-1">{INR(Number(cs.total_actual))}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Total Profit</p>
            <p className="text-lg font-semibold mt-1" style={{ color: cs.actual_profit == null ? undefined : Number(cs.actual_profit) >= 0 ? "#0F78FF" : "#1D0DB0" }}>
              {cs.actual_profit != null ? INR(Number(cs.actual_profit)) : "—"}
            </p>
          </div>
        </div>
      </Card>

      {/* Planned / Target — comparison reference, kept separate from actuals */}
      <div className="bg-muted/20 border border-border rounded-2xl p-5">
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-4">Planned / Target</p>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 text-sm">
          <div>
            <p className="text-muted-foreground text-xs">Planned Qty</p>
            <p className="text-lg font-semibold mt-1">{lot.planned_qty.toLocaleString("en-IN")}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Target Selling Price / Pc</p>
            <p className="text-lg font-semibold mt-1">{lot.target_sp != null ? INR(Number(lot.target_sp)) : "—"}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Target Revenue</p>
            <p className="text-lg font-semibold mt-1">{cs.target_revenue != null ? INR(Number(cs.target_revenue)) : "—"}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Planned Cost</p>
            <p className="text-lg font-semibold mt-1">{cs.total_planned != null ? INR(Number(cs.total_planned)) : "—"}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Expected Margin</p>
            <p className="text-lg font-semibold mt-1">{cs.expected_margin_pct != null ? `${Number(cs.expected_margin_pct).toFixed(2)}%` : "—"}</p>
          </div>
        </div>
      </div>

      {/* Production yield */}
      <Card title="Production Yield" subtitle="How much of what was produced is actually saleable">
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 text-sm">
          <div>
            <p className="text-muted-foreground text-xs">Planned Qty</p>
            <p className="text-xl font-bold mt-1">{lot.planned_qty.toLocaleString("en-IN")}</p>
            {boxesLabel(lot.planned_qty, lot.pieces_per_box) && <p className="text-[11px] text-muted-foreground mt-0.5">{boxesLabel(lot.planned_qty, lot.pieces_per_box)}</p>}
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Total Output</p>
            <p className="text-xl font-bold mt-1">{Number(cs.total_output_qty).toLocaleString("en-IN")}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">First Quality</p>
            <p className="text-xl font-bold mt-1" style={{ color: "#0F78FF" }}>{Number(cs.first_quality_qty).toLocaleString("en-IN")}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Rejected</p>
            <p className="text-xl font-bold mt-1 text-[#1D0DB0]">{Number(cs.rejected_qty).toLocaleString("en-IN")}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs">Yield</p>
            <p className="text-xl font-bold mt-1">{cs.yield_pct != null ? `${Number(cs.yield_pct).toFixed(1)}%` : "—"}</p>
          </div>
        </div>
      </Card>

      <Card title="Cost Breakdown" subtitle="Every production cost component — planned vs actual, dynamically from this lot's stages">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                <th className="py-2 pr-4">Component</th>
                <th className="py-2 pr-4">Planned</th>
                <th className="py-2 pr-4">Actual</th>
                <th className="py-2 pr-4">Variance</th>
                <th className="py-2 pr-4">Variance %</th>
                <th className="py-2 pr-4">₹ / First Quality Pc</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {cs.components.map((c) => <CostRow key={c.name} c={c} firstQualityQty={Number(cs.first_quality_qty)} />)}
              <tr className="font-semibold">
                <td className="py-2 pr-4">Total Cost</td>
                <td className="py-2 pr-4">{cs.total_planned != null ? INR(Number(cs.total_planned)) : "—"}</td>
                <td className="py-2 pr-4">{INR(Number(cs.total_actual))}</td>
                <td className="py-2 pr-4">
                  {cs.total_planned != null && (
                    <span style={{ color: Number(cs.total_actual) > Number(cs.total_planned) ? "#1D0DB0" : "#0F78FF" }}>
                      {Number(cs.total_actual) > Number(cs.total_planned) ? "+" : ""}
                      {INR(Number(cs.total_actual) - Number(cs.total_planned))}
                    </span>
                  )}
                </td>
                <td className="py-2 pr-4">
                  {cs.total_planned != null && Number(cs.total_planned) !== 0 ? (
                    <span style={{ color: Number(cs.total_actual) > Number(cs.total_planned) ? "#1D0DB0" : "#0F78FF" }}>
                      {(((Number(cs.total_actual) - Number(cs.total_planned)) / Number(cs.total_planned)) * 100).toFixed(1)}%
                    </span>
                  ) : "—"}
                </td>
                <td className="py-2 pr-4 text-muted-foreground">
                  {cs.cost_per_first_quality_piece != null ? INR(Number(cs.cost_per_first_quality_piece)) : "—"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        {cs.missing_rate_warnings.length > 0 && (
          <div className="mt-4 space-y-1.5">
            {cs.missing_rate_warnings.map((w, i) => (
              <p key={i} className="text-xs px-3 py-2 rounded-lg" style={{ background: "#A096F718", color: "#A096F7" }}>
                {w}
              </p>
            ))}
          </div>
        )}
      </Card>

      {lot.sizes.length > 0 && (
        <Card title="Size Breakdown">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                  <th className="py-2 pr-4">Size</th>
                  <th className="py-2 pr-4">Planned</th>
                  <th className="py-2 pr-4">Cut</th>
                  <th className="py-2 pr-4">Sewn</th>
                  <th className="py-2 pr-4">Finished</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {lot.sizes.map((s) => (
                  <tr key={s.id}>
                    <td className="py-2 pr-4 font-medium">{sizeById.get(s.size_id) ?? "—"}</td>
                    <td className="py-2 pr-4">{s.planned_qty}</td>
                    <td className="py-2 pr-4">{s.cut_qty}</td>
                    <td className="py-2 pr-4">{s.sewn_qty}</td>
                    <td className="py-2 pr-4">{s.finished_qty}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {lot.part_colours.length > 0 && (
        <Card title="Style Parts — weight needed" subtitle="Grams per piece from the Style × this lot's pieces in each size">
          <div className="space-y-3">
            {lot.part_colours.map((pc) => {
              const totalG = pc.sizes.reduce((sum, s) => sum + (Number(s.weight_g) || 0) * s.planned_qty, 0);
              return (
                <div key={pc.id} className="p-3 rounded-xl border border-border">
                  <div className="flex items-baseline justify-between gap-3 mb-2">
                    <p className="text-sm font-medium">{[pc.style_part_name, pc.colour_name].filter(Boolean).join(" · ") || "—"}</p>
                    {totalG > 0 && <p className="text-sm font-semibold tabular-nums">{fmtWeight(totalG)}</p>}
                  </div>
                  <div className="flex gap-x-5 gap-y-1 flex-wrap text-xs">
                    {pc.sizes.map((s) => (
                      <div key={s.size_id}>
                        <span className="text-muted-foreground">{sizeById.get(s.size_id) ?? "—"}:</span>{" "}
                        {s.weight_g != null ? (
                          <span className="font-medium tabular-nums">
                            {Number(s.weight_g)} g × {s.planned_qty} pcs = {fmtWeight(Number(s.weight_g) * s.planned_qty)}
                          </span>
                        ) : (
                          <span className="font-medium">{s.planned_qty} pcs</span>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      <LotMaterialsCard lot={lot} />
      <LotFabricAllocation lotId={lot.id} closed={["completed", "cancelled"].includes(lot.status)} />

      <Card
        title="Material Issues"
        subtitle="Raw material issued from warehouse to this lot"
        action={
          !["completed", "cancelled"].includes(lot.status) && (
            <Can perm="production.create"><button onClick={() => setShowIssueMaterial(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
              <Plus className="h-3.5 w-3.5" /> Issue Material
            </button></Can>
          )
        }
      >
        {(misQuery.data ?? []).length === 0 ? (
          <Empty text="No material issued yet." />
        ) : (
          <div className="space-y-3">
            {(misQuery.data ?? []).map((m) => {
              const hasExcess = m.items.some((it) => it.excess_qty != null && Number(it.excess_qty) > 0);
              return (
                <div key={m.id} className="rounded-xl border border-border overflow-hidden">
                  <div className="flex items-center justify-between px-4 py-2.5 bg-muted/30 text-sm">
                    <span className="font-medium">{m.issue_number}</span>
                    <span className="text-muted-foreground">{m.issue_date}</span>
                    <StatusBadge status={m.status} />
                    {hasExcess && (
                      <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#A096F718", color: "#A096F7" }}>
                        Excess
                      </span>
                    )}
                    <span className="font-medium">{INR(m.items.reduce((s, it) => s + Number(it.total_cost ?? 0), 0))}</span>
                  </div>
                  <div className="divide-y divide-border">
                    {m.items.map((it) => (
                      <div key={it.id} className="flex items-center justify-between px-4 py-2 text-xs flex-wrap gap-2">
                        <span className="font-medium">{it.product_name ?? "—"}</span>
                        <span className="text-muted-foreground">
                          Issued {it.issued_qty} {it.unit_abbreviation ?? ""}
                          {it.used_qty != null && <> · Used {it.used_qty}</>}
                          {it.returned_qty != null && <> · Returned {it.returned_qty}</>}
                          {it.wastage_qty != null && <> · Wastage {it.wastage_qty}</>}
                        </span>
                        <Can perm="production.edit"><button
                          onClick={() => setMisReturnItem(it)}
                          className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors"
                          title="Record Return"
                        >
                          <Pencil className="h-3 w-3" />
                        </button></Can>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card
        title="Fabric Processing"
        subtitle="Dyeing / printing — precedes cutting; a weight gain or loss is expected, not an error"
        action={
          <Can perm="production.edit"><button onClick={() => setShowStartFabric(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
            <Plus className="h-3.5 w-3.5" /> Start Processing
          </button></Can>
        }
      >
        {lot.fabric_processing.length === 0 ? (
          <Empty text="No fabric processing recorded yet." />
        ) : (
          <div className="space-y-2">
            {lot.fabric_processing.map((f) => {
              const gain = f.gain_loss_kg != null && f.gain_loss_kg > 0;
              const loss = f.gain_loss_kg != null && f.gain_loss_kg < 0;
              return (
                <div key={f.id} className="flex items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm flex-wrap gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] px-2 py-0.5 rounded bg-muted capitalize">{f.process_type}</span>
                    {f.vendor_id && <span className="text-muted-foreground text-xs">{vendorById.get(f.vendor_id) ?? "—"}</span>}
                  </div>
                  <div className="flex items-center gap-3 text-xs">
                    <span className="text-muted-foreground">In {Number(f.input_kg)}kg · {f.in_date}</span>
                    {f.status === "in_process" ? (
                      <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#A096F718", color: "#A096F7" }}>
                        In Process
                      </span>
                    ) : (
                      <>
                        <span className="text-muted-foreground">Out {Number(f.output_kg)}kg · {f.out_date}</span>
                        <span className="font-semibold" style={{ color: gain ? "#0F78FF" : loss ? "#1D0DB0" : undefined }}>
                          {gain ? "+" : ""}{f.gain_loss_kg}kg
                        </span>
                      </>
                    )}
                    {f.rate_per_kg != null && <span className="text-muted-foreground">{INR(Number(f.rate_per_kg))}/kg</span>}
                    {f.bill_amount != null && <span className="text-muted-foreground">{INR(Number(f.bill_amount))}</span>}
                    {f.status === "in_process" && (
                      <Can perm="production.edit"><button onClick={() => setCompleteFabricEntry(f)} className="font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
                        Complete
                      </button></Can>
                    )}
                    <Can perm="production.edit"><button onClick={() => setEditFabricEntry(f)} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Edit">
                      <Pencil className="h-3 w-3" />
                    </button></Can>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card
        title="Production Stages"
        subtitle="Snapshotted from the Style at creation — editing the Style will not change these"
        action={
          !["completed", "cancelled"].includes(lot.status) && (
            <Can perm="production.edit"><button
              onClick={() => setShowAddStage(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90"
              style={{ background: INDIGO }}
            >
              <Plus className="h-3.5 w-3.5" /> Add Stage
            </button></Can>
          )
        }
      >
        {lot.fabric_blockers.length > 0 && !["completed", "cancelled"].includes(lot.status) && (
          <div className="mb-3 px-4 py-2.5 rounded-xl text-xs" style={{ background: "#8174F518", color: "#6D5FE0" }}>
            <p className="font-semibold">Fabric not ready — garment work can't start yet (§33)</p>
            <ul className="list-disc ml-4 mt-1">
              {lot.fabric_blockers.map((b) => <li key={b}>{b}</li>)}
            </ul>
          </div>
        )}
        {lot.stages.length === 0 ? (
          <Empty text="No stages on this lot." />
        ) : (
          <div className="space-y-3">
            {visibleStages.map((s, idx) => (
              <StageCard
                key={s.id}
                stage={s}
                idx={idx}
                lotId={lot.id}
                vendorById={vendorById}
                workerById={workerById}
                onEditRate={() => setRateStage(s)}
                onAddEntry={() => setEntryStage(s)}
                onSendToVendor={() => setVendorStage(s)}
                onReceiveChallan={(c) => setReceiveChallan(c)}
                sizeById={sizeById}
                isCurrent={lotOpen && idx === currentStageIdx}
                canReopen={lotOpen && idx === lastCompletedIdx}
                nextStageName={lot.stages.slice(idx + 1).find((n) => n.status !== "skipped")?.stage_name ?? null}
                trims={lot.trims.filter((t) => t.stage_id === s.id)}
                onRecordTrim={(t) => setActualTrim(t)}
                lotOpen={lotOpen}
              />
            ))}
            {upcomingStages.length > 0 && (
              <div className="rounded-xl border border-dashed border-border px-4 py-3 text-xs text-muted-foreground">
                <p className="font-semibold uppercase tracking-wide text-[11px] mb-1.5">Upcoming stages</p>
                <div className="flex flex-wrap items-center gap-y-1.5">
                  {upcomingStages.map((s, i) => (
                    <span key={s.id} className="inline-flex items-center">
                      {i > 0 && <span className="mx-1.5">→</span>}
                      <span className={`font-medium ${s.status === "skipped" ? "line-through text-muted-foreground" : "text-foreground/70"}`}>
                        {visibleStages.length + i + 1}. {s.stage_name}
                      </span>
                      {(() => {
                        const n = lot.trims.filter((t) => t.stage_id === s.id);
                        return n.length > 0 && (
                          <span className="ml-1 text-[11px]" title={n.map((t) => t.trim_name).join(", ")}>
                            ({n.length} trim{n.length > 1 ? "s" : ""})
                          </span>
                        );
                      })()}
                      <Can perm="production.edit">
                        {s.status === "skipped" ? (
                          <button onClick={() => upcomingStatusMut.mutate({ stageId: s.id, status: "pending" })}
                            disabled={upcomingStatusMut.isPending}
                            className="ml-1.5 text-[11px] font-semibold hover:underline disabled:opacity-40" style={{ color: INDIGO }}>
                            Undo skip
                          </button>
                        ) : (
                          <button onClick={() => { setUpcomingError(null); setUpcomingReason(""); setSkipUpcomingId(s.id); }}
                            className="ml-1.5 text-[11px] font-semibold text-muted-foreground hover:text-foreground hover:underline">
                            Skip
                          </button>
                        )}
                      </Can>
                    </span>
                  ))}
                </div>
                {skipUpcomingId && (
                  <div className="flex items-center gap-2 mt-2.5">
                    <span className="font-medium text-foreground">Skip {lot.stages.find((x) => x.id === skipUpcomingId)?.stage_name}:</span>
                    <input className={`${inputCls} max-w-xs`} placeholder="Reason (optional)" value={upcomingReason}
                      onChange={(e) => setUpcomingReason(e.target.value)} autoFocus />
                    <button onClick={() => upcomingStatusMut.mutate({ stageId: skipUpcomingId, status: "skipped" })}
                      disabled={upcomingStatusMut.isPending}
                      className="px-3 py-1.5 rounded text-[11px] font-semibold text-white disabled:opacity-40" style={{ background: INDIGO }}>
                      Skip stage
                    </button>
                    <button onClick={() => setSkipUpcomingId(null)} className="px-3 py-1.5 rounded text-[11px] font-semibold border border-border hover:bg-muted">
                      Cancel
                    </button>
                  </div>
                )}
                {upcomingError && <p className="mt-1.5" style={{ color: "#1D0DB0" }}>{upcomingError}</p>}
                <p className="mt-1.5">Unlocks once {lot.stages[currentStageIdx]?.stage_name} is completed.</p>
              </div>
            )}
          </div>
        )}
      </Card>

      <Card
        title="Additional Costs & Agent Commission"
        subtitle="Optional per-lot costs — record the actual amount as it's incurred"
        action={
          <Can perm="production.edit"><button onClick={() => setShowAddCost(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80" style={{ color: INDIGO }}>
            <Plus className="h-3.5 w-3.5" /> Add Cost
          </button></Can>
        }
      >
        {lot.additional_costs.length === 0 ? (
          <Empty text="No additional costs on this lot." />
        ) : (
          <div className="space-y-2">
            {lot.additional_costs.map((a) => (
              <div key={a.id} className="flex items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] px-2 py-0.5 rounded bg-muted">
                    {a.cost_type === "agent_commission" ? "Agent Commission" : "Additional"}
                  </span>
                  <span className="font-medium">{a.description}</span>
                  {a.rate != null && a.basis !== "lumpsum" && (
                    <span className="text-[11px] text-muted-foreground">{basisText(a.basis, a.rate)}</span>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-muted-foreground text-xs">
                    Planned {a.planned_amount != null ? INR(Number(a.planned_amount)) : "—"}
                  </span>
                  <span className="font-medium">
                    Actual {a.actual_amount != null ? INR(Number(a.actual_amount)) : "—"}
                  </span>
                  {Number(a.tds_pct) > 0 && (a.actual_amount != null || a.planned_amount != null) && (
                    <span className="text-[11px] text-muted-foreground" title="Paid to the party after TDS; the TDS goes to the Govt. The lot cost stays the full amount.">
                      {tdsSplit(Number(a.actual_amount ?? a.planned_amount), a.tds_pct)}
                    </span>
                  )}
                  <Can perm="production.edit"><button onClick={() => setActualCost(a)} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Record actual">
                    <Pencil className="h-3 w-3" />
                  </button></Can>
                  <Can perm="production.edit"><button
                    onClick={async () => { await api.delete(`/production/lots/additional-costs/${a.id}`); qc.invalidateQueries({ queryKey: ["production-lot", lot.id] }); }}
                    className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Remove"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button></Can>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card
        title="Bill of Materials"
        subtitle="Consolidated Fabric / Trims / Packing requirements for this lot, with available stock where a specific batch is linked"
        action={
          bomQuery.data && bomQuery.data.shortage_lines > 0 && (
            <span className="text-xs px-2.5 py-1 rounded font-semibold" style={{ background: "#1D0DB018", color: "#1D0DB0" }}>
              {bomQuery.data.shortage_lines} short
            </span>
          )
        }
      >
        {!bomQuery.data || bomQuery.data.total_lines === 0 ? (
          <Empty text="No material requirements on this lot yet." />
        ) : (
          <div className="space-y-5">
            {([
              ["Fabric Required", bomQuery.data.fabric],
              ["Trims & Accessories Required", bomQuery.data.trims],
              ["Packing Materials Required", bomQuery.data.packing_materials],
            ] as [string, BomLine[]][]).filter(([, lines]) => lines.length > 0).map(([heading, lines]) => (
              <div key={heading}>
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">{heading}</p>
                <div className="rounded-xl border border-border overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/50">
                      <tr>
                        <th className="text-left px-3 py-2 font-medium">Material</th>
                        <th className="text-left px-3 py-2 font-medium">Part / Colour</th>
                        <th className="text-right px-3 py-2 font-medium">Required</th>
                        <th className="text-right px-3 py-2 font-medium">Available</th>
                        <th className="text-right px-3 py-2 font-medium">Shortage</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lines.map((l) => (
                        <tr key={l.id} className={`border-t border-border ${l.is_informational ? "opacity-50" : ""}`}>
                          <td className="px-3 py-2 font-medium">
                            {l.name}
                            {l.is_informational && <span className="ml-2 text-[10px] font-normal text-muted-foreground">{l.notes}</span>}
                          </td>
                          <td className="px-3 py-2 text-muted-foreground">
                            {[l.style_part_name, l.colour_name].filter(Boolean).join(" · ") || "—"}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {l.required_qty != null ? `${Number(l.required_qty).toLocaleString("en-IN")} ${l.unit ?? ""}` : "—"}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {l.available_qty != null ? Number(l.available_qty).toLocaleString("en-IN") : "—"}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums font-semibold" style={{ color: l.shortage_qty && l.shortage_qty > 0 ? "#1D0DB0" : undefined }}>
                            {l.shortage_qty != null ? Number(l.shortage_qty).toLocaleString("en-IN") : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Audit History" subtitle="Lot status changes and stage corrections — who changed what, and when">
        {!auditQuery.data || auditQuery.data.length === 0 ? (
          <Empty text="No status changes or corrections recorded yet." />
        ) : (
          <div className="rounded-xl border border-border overflow-hidden">
            <table className="w-full text-xs">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left px-3 py-2 font-medium">When</th>
                  <th className="text-left px-3 py-2 font-medium">What</th>
                  <th className="text-left px-3 py-2 font-medium">Change</th>
                  <th className="text-left px-3 py-2 font-medium">By</th>
                </tr>
              </thead>
              <tbody>
                {auditQuery.data.map((a) => (
                  <tr key={a.id} className="border-t border-border">
                    <td className="px-3 py-2 text-muted-foreground whitespace-nowrap">{new Date(a.changed_at).toLocaleString("en-IN")}</td>
                    <td className="px-3 py-2 font-medium">{a.field_name ?? a.action}</td>
                    <td className="px-3 py-2">
                      <span className="text-muted-foreground">{a.old_value ?? "—"}</span> → <span className="font-semibold">{a.new_value ?? "—"}</span>
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">{a.changed_by_name ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card
        title="Completed / Consolidated"
        subtitle="Rollup of cutting → checking → packing, derived from stage size-wise transactions — not a separately maintained total"
      >
        {!summaryQuery.data ? (
          <Empty text="No production recorded on this lot yet." />
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {([
                ["Cut", summaryQuery.data.cut_qty],
                ["Checked", summaryQuery.data.checked_qty],
                ["Accepted", summaryQuery.data.accepted_qty],
                ["Packed", summaryQuery.data.packed_qty],
                ["Rejected", summaryQuery.data.rejected_qty],
                ["Rework", summaryQuery.data.rework_qty],
                ["Planned", summaryQuery.data.planned_qty],
                ["Remaining", summaryQuery.data.remaining_qty],
              ] as [string, number][]).map(([label, val]) => (
                <div key={label} className="rounded-xl border border-border px-4 py-3">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</p>
                  <p className="text-lg font-semibold tabular-nums mt-0.5">{val.toLocaleString("en-IN")}</p>
                </div>
              ))}
            </div>
            {summaryQuery.data.buckets.length > 0 && (
              <div className="rounded-xl border border-border overflow-hidden">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-3 py-2 font-medium">Stage</th>
                      <th className="text-right px-3 py-2 font-medium">Input</th>
                      <th className="text-right px-3 py-2 font-medium">Accepted</th>
                      <th className="text-right px-3 py-2 font-medium">Rejected</th>
                      <th className="text-right px-3 py-2 font-medium">Rework</th>
                      <th className="text-right px-3 py-2 font-medium">Pending</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summaryQuery.data.buckets.map((b) => (
                      <tr key={b.stage_type} className="border-t border-border">
                        <td className="px-3 py-2 font-medium">{b.label}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.input_qty.toLocaleString("en-IN")}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.accepted_qty.toLocaleString("en-IN")}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.rejected_qty.toLocaleString("en-IN")}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.rework_qty.toLocaleString("en-IN")}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{b.pending_qty.toLocaleString("en-IN")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </Card>

      {unlinkedTrims.length > 0 && (
      <Card
        title="Trims not linked to a stage"
        subtitle="Trims are shown on the stage they're used in — these have no process set on the Style"
      >
          <div className="space-y-2">
            {unlinkedTrims.map((t) => (
              <div key={t.id} className="flex items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center gap-2">
                  {t.trim_type && <span className="text-[11px] px-2 py-0.5 rounded" style={{ background: `${INDIGO}14`, color: INDIGO }}>{t.trim_type}</span>}
                  <span className="font-medium">{t.trim_name}</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-muted-foreground text-xs">
                    Planned {t.planned_qty != null ? `${Number(t.planned_qty).toLocaleString("en-IN")} ${t.unit ?? ""}` : "—"}
                  </span>
                  <span className="font-medium">
                    Actual {t.actual_qty != null ? `${Number(t.actual_qty).toLocaleString("en-IN")} ${t.unit ?? ""}` : "—"}
                  </span>
                  <Can perm="production.edit"><button onClick={() => setActualTrim(t)} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Record actual">
                    <Pencil className="h-3 w-3" />
                  </button></Can>
                </div>
              </div>
            ))}
          </div>
      </Card>
      )}

      <Card
        title="Packing Materials"
        subtitle="Auto-fetched from the Style at LOT creation (§22/§23)"
        action={
          lot.boxes_required != null && (
            <span className="text-xs px-2.5 py-1 rounded bg-muted font-medium">
              Boxes Required: {lot.boxes_required.toLocaleString("en-IN")}
            </span>
          )
        }
      >
        {lot.packing_materials.length === 0 ? (
          <Empty text="No packing materials configured on the Style." />
        ) : (
          <div className="space-y-2">
            {lot.packing_materials.map((p) => (
              <div key={p.id} className="flex items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center gap-2">
                  {p.consumption_stage && <span className="text-[11px] px-2 py-0.5 rounded bg-muted">{p.consumption_stage}</span>}
                  <span className="font-medium">{p.product_name ?? p.material_name}</span>
                  {p.size_name && <span className="text-[11px] px-2 py-0.5 rounded border border-border">Size {p.size_name}</span>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-muted-foreground text-xs">
                    Total Required {p.planned_qty != null ? `${Number(p.planned_qty).toLocaleString("en-IN")} ${p.unit ?? ""}` : "—"}
                  </span>
                  <span className="font-medium">
                    Actual {p.actual_qty != null ? `${Number(p.actual_qty).toLocaleString("en-IN")} ${p.unit ?? ""}` : "—"}
                  </span>
                  <Can perm="production.edit"><button onClick={() => setActualPacking(p)} className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Record actual">
                    <Pencil className="h-3 w-3" />
                  </button></Can>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card
        title="Mistake Log"
        subtitle="Staff / operator, process, what happened, and the action taken — kept for future reference"
        action={
          <Can perm="production.create"><button onClick={() => setShowAddMistake(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
            <Plus className="h-3.5 w-3.5" /> Log Mistake
          </button></Can>
        }
      >
        {!mistakeLogsQuery.data || mistakeLogsQuery.data.length === 0 ? (
          <Empty text="No mistakes logged for this lot." />
        ) : (
          <div className="space-y-2">
            {mistakeLogsQuery.data.map((m) => (
              <div key={m.id} className="p-3 rounded-xl border border-border text-sm space-y-1">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs text-muted-foreground">{m.mistake_date}</span>
                    {(m.stage_name || m.process_name) && (
                      <span className="text-[11px] px-2 py-0.5 rounded bg-muted">{m.stage_name ?? m.process_name}</span>
                    )}
                    {m.problem_type && (
                      <span className="text-[11px] px-2 py-0.5 rounded font-semibold" style={{ background: "#1D0DB018", color: "#1D0DB0" }}>{m.problem_type}</span>
                    )}
                    {(m.resolved_staff_name) && (
                      <span className="text-xs text-muted-foreground">— {m.resolved_staff_name}</span>
                    )}
                  </div>
                  <Can perm="production.edit">
                    {confirmMistakeId === m.id ? (
                      <span className="flex items-center gap-2 text-xs">
                        <span className="text-muted-foreground">Delete?</span>
                        <button onClick={() => deleteMistakeLogMut.mutate(m.id)} disabled={deleteMistakeLogMut.isPending}
                          className="font-semibold text-[#1D0DB0] hover:opacity-80 disabled:opacity-50">
                          {deleteMistakeLogMut.isPending ? "Deleting…" : "Yes"}
                        </button>
                        <button onClick={() => setConfirmMistakeId(null)} className="font-semibold text-muted-foreground hover:opacity-80">No</button>
                      </span>
                    ) : (
                      <button onClick={() => setConfirmMistakeId(m.id)} aria-label="Delete mistake log" className="p-1 rounded hover:bg-muted text-muted-foreground transition-colors" title="Delete">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </Can>
                </div>
                <p>{m.description}</p>
                {m.action_taken && <p className="text-xs text-muted-foreground"><span className="font-medium">Action taken:</span> {m.action_taken}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card
        title="Production Outputs"
        subtitle="Finished goods received into the warehouse from this lot"
        action={
          <Can perm="production.create"><button onClick={() => setShowRecordOutput(true)} className="flex items-center gap-1 text-xs font-semibold hover:opacity-80 transition-opacity" style={{ color: INDIGO }}>
            <Plus className="h-3.5 w-3.5" /> Record Output
          </button></Can>
        }
      >
        {(outputsQuery.data ?? []).length === 0 ? (
          <Empty text="No output received yet." />
        ) : (
          <div className="space-y-2">
            {(outputsQuery.data ?? []).map((o) => (
              <div key={o.id} className="flex items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm flex-wrap gap-1">
                <span className="font-medium">{o.output_number}</span>
                <span className="font-medium" title={o.product_name ?? undefined}>{o.sku ?? o.product_name ?? "—"}</span>
                <span className="text-muted-foreground">{o.output_date}</span>
                <span>{Number(o.quantity)} @ {INR(Number(o.unit_cost))}</span>
                {o.rejected_qty != null && Number(o.rejected_qty) > 0 && (
                  <span className="text-[#1D0DB0] text-xs">Rejected: {Number(o.rejected_qty)}</span>
                )}
                <span className="font-medium">{INR(Number(o.total_cost))}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card
        title="Sent early"
        subtitle="Pieces sent to a customer before the whole lot is finished, with the price each sold at."
        action={lotOpen && (
          <Can perm="production.create"><button
            onClick={() => setShowSendEarly(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold text-white transition-all hover:opacity-90"
            style={{ background: INDIGO }}
          >
            <Truck className="h-3.5 w-3.5" /> Send early
          </button></Can>
        )}
      >
        <LotDispatchList lotId={lot.id} />
      </Card>

      <Card title="SKU progress" subtitle="Planned pieces per SKU against what has been received and sent early.">
        <SkuProgressTable lotId={lot.id} />
      </Card>

      {showEdit && <EditLotModal lot={lot} onClose={() => setShowEdit(false)} />}
      {showSendEarly && <SendEarlyModal lot={lot} onClose={() => setShowSendEarly(false)} />}
      {showEditPrice && <EditSellingPriceModal lot={lot} onClose={() => setShowEditPrice(false)} />}
      {rateStage && <EditStageModal stage={rateStage} lotId={lot.id} onClose={() => setRateStage(null)} />}
      {entryStage && (
        <AddEntryModal
          stage={entryStage}
          prevStage={prevWorkedStage(lot.stages, lot.stages.findIndex((s) => s.id === entryStage.id))}
          lotId={lot.id}
          onClose={() => setEntryStage(null)}
        />
      )}
      {showAddCost && (
        <AddLotCostModal lotId={lot.id} pieces={lot.planned_qty}
          sellingPrice={lot.target_sp != null ? Number(lot.target_sp) || null : null}
          onClose={() => setShowAddCost(false)} />
      )}
      {actualCost && <RecordActualCostModal cost={actualCost} lotId={lot.id} onClose={() => setActualCost(null)} />}
      {actualTrim && (
        <RecordActualQtyModal
          title={actualTrim.trim_name} endpoint={`/production/lots/trims/${actualTrim.id}`}
          item={actualTrim} lotId={lot.id} onClose={() => setActualTrim(null)}
        />
      )}
      {actualPacking && (
        <RecordActualQtyModal
          title={actualPacking.material_name} endpoint={`/production/lots/packing/${actualPacking.id}`}
          item={actualPacking} lotId={lot.id} onClose={() => setActualPacking(null)}
        />
      )}
      {misReturnItem && <RecordMISReturnModal item={misReturnItem} lotId={lot.id} onClose={() => setMisReturnItem(null)} />}
      {vendorStage && <SendToVendorModal stage={vendorStage} lotId={lot.id} onClose={() => setVendorStage(null)} />}
      {receiveChallan && <ReceiveChallanModal challan={receiveChallan} lotId={lot.id} onClose={() => setReceiveChallan(null)} />}
      {showAddStage && <AddStageModal lotId={lot.id} stages={lot.stages} onClose={() => setShowAddStage(false)} />}
      {showCloseEarly && <CloseEarlyModal lot={lot} onClose={() => setShowCloseEarly(false)} />}
      {showIssueMaterial && <IssueMaterialModal lotId={lot.id} onClose={() => setShowIssueMaterial(false)} />}
      {showAddMistake && <AddMistakeLogModal lotId={lot.id} stages={lot.stages} onClose={() => setShowAddMistake(false)} />}
      {showStartFabric && <StartFabricProcessingModal lotId={lot.id} onClose={() => setShowStartFabric(false)} />}
      {showRecordOutput && (
        <RecordOutputModal
          lot={lot}
          sizeById={sizeById}
          onClose={() => setShowRecordOutput(false)}
        />
      )}
      {completeFabricEntry && <CompleteFabricProcessingModal entry={completeFabricEntry} lotId={lot.id} onClose={() => setCompleteFabricEntry(null)} />}
      {stageGateMsg && (
        <ModalShell onClose={() => setStageGateMsg(null)} maxWidth="max-w-md">
          <div className="flex items-center justify-between px-5 py-4 border-b">
            <h2 className="font-semibold text-base">Not ready to advance yet</h2>
          </div>
          <div className="p-5 space-y-4">
            <p className="text-sm">{stageGateMsg}</p>
            <div className="flex justify-end">
              <button
                onClick={() => setStageGateMsg(null)}
                className="px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90"
                style={{ background: INDIGO }}
              >
                Got it
              </button>
            </div>
          </div>
        </ModalShell>
      )}
      {editFabricEntry && <EditFabricProcessingModal entry={editFabricEntry} lotId={lot.id} onClose={() => setEditFabricEntry(null)} />}
      {confirmDelete && (
        <ModalShell maxWidth="max-w-xs" onClose={() => setConfirmDelete(false)}>
          <div className="p-6">
            <p className="text-sm font-medium mb-1">Delete {lot.lot_number}?</p>
            <p className="text-xs text-muted-foreground mb-5">
              This action cannot be undone. Lots with recorded Material Issues or Production Output can't be deleted — cancel them instead.
            </p>
            {deleteErr && <p className="text-xs text-[#1D0DB0] mb-3">{deleteErr}</p>}
            <div className="flex justify-end gap-3">
              <button
                onClick={() => setConfirmDelete(false)}
                className="px-4 py-2 text-sm rounded-xl border border-input hover:bg-muted transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => { setDeleteErr(null); deleteMut.mutate(); }}
                disabled={deleteMut.isPending}
                className="px-4 py-2 text-sm rounded-xl text-white font-semibold transition-colors disabled:opacity-50 hover:opacity-90"
                style={{ background: "#1D0DB0" }}
              >
                {deleteMut.isPending ? "Deleting…" : "Delete"}
              </button>
            </div>
          </div>
        </ModalShell>
      )}
    </div>
  );
}

/** A cost breakdown row; Fabric / Trims / Packing open up to list what was issued. */
function CostRow({ c, firstQualityQty }: { c: LotCostComponent; firstQualityQty: number }) {
  const [open, setOpen] = useState(false);
  const details = c.details ?? [];
  const planned = c.planned_amount != null ? Number(c.planned_amount) : null;
  const actual = c.actual_amount != null ? Number(c.actual_amount) : null;
  const variance = c.variance_amount != null ? Number(c.variance_amount) : null;
  const variancePct = c.variance_pct != null ? Number(c.variance_pct) : null;
  const perPiece = actual != null && firstQualityQty > 0 ? actual / firstQualityQty : null;
  return (
    <>
    <tr className={details.length ? "cursor-pointer hover:bg-muted/30" : undefined} onClick={details.length ? () => setOpen((o) => !o) : undefined}>
      <td className="py-2 pr-4 font-medium">
        <span className="inline-flex items-center gap-1">
          {details.length > 0 && <ChevronRight className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-90" : ""}`} />}
          {c.name}
          {details.length > 0 && <span className="text-[11px] font-normal text-muted-foreground">({details.length} item{details.length > 1 ? "s" : ""})</span>}
        </span>
        {c.note && <p className="text-[11px] text-muted-foreground font-normal mt-0.5">{c.note}</p>}
      </td>
      <td className="py-2 pr-4">{planned != null ? INR(planned) : "—"}</td>
      <td className="py-2 pr-4">{actual != null ? INR(actual) : "—"}</td>
      <td className="py-2 pr-4">
        {variance != null ? (
          <span style={{ color: variance > 0 ? "#1D0DB0" : variance < 0 ? "#0F78FF" : undefined }}>
            {variance > 0 ? "+" : ""}{INR(variance)}
          </span>
        ) : "—"}
      </td>
      <td className="py-2 pr-4">
        {variancePct != null ? (
          <span style={{ color: variancePct > 0 ? "#1D0DB0" : variancePct < 0 ? "#0F78FF" : undefined }}>
            {variancePct > 0 ? "+" : ""}{variancePct.toFixed(1)}%
          </span>
        ) : "—"}
      </td>
      <td className="py-2 pr-4 text-muted-foreground">{perPiece != null ? INR(perPiece) : "—"}</td>
    </tr>
    {open && details.length > 0 && (
      <tr>
        <td colSpan={6} className="pb-3 pr-4">
          <table className="w-full text-xs bg-muted/30 rounded-lg">
            <thead><tr className="text-left text-[10px] uppercase tracking-wide text-muted-foreground">
              <th className="py-1.5 px-3">Material</th><th className="py-1.5 px-3 text-right">Qty</th>
              <th className="py-1.5 px-3 text-right">Rate</th><th className="py-1.5 px-3 text-right">Amount</th><th className="py-1.5 px-3 text-right">₹ / First Quality Pc</th>
            </tr></thead>
            <tbody>
              {details.map((d, i) => (
                <tr key={i} className="border-t border-border/60">
                  <td className="py-1.5 px-3">{d.name}{d.sku && <span className="ml-1 font-mono text-[10px] text-muted-foreground">{d.sku}</span>}</td>
                  <td className="py-1.5 px-3 text-right tabular-nums">{Number(d.quantity).toLocaleString("en-IN", { maximumFractionDigits: 3 })} {d.unit ?? ""}</td>
                  <td className="py-1.5 px-3 text-right tabular-nums">{d.unit_cost != null ? INR(Number(d.unit_cost)) : "—"}</td>
                  <td className="py-1.5 px-3 text-right tabular-nums">{INR(Number(d.amount))}</td>
                  <td className="py-1.5 px-3 text-right tabular-nums text-muted-foreground">{firstQualityQty > 0 ? INR(Number(d.amount) / firstQualityQty) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </td>
      </tr>
    )}
    </>
  );
}
