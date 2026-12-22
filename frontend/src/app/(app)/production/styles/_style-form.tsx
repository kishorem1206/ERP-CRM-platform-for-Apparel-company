"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, GripVertical, X } from "lucide-react";
import api from "@/lib/api";
import { Field, Input, Textarea, SegControl } from "@/components/create/ModalShell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { CostBasisPicker, asBasis, basisPreview, rateLabel } from "@/components/production/cost-basis";
import { useCreateMaster } from "@/lib/use-create-master";
import { usePermissions } from "@/lib/permissions";
import { PendingImage, StyleImages, styleImagesKey, uploadPendingImages } from "@/components/production/style-images";
import { parseApiError } from "@/lib/api-error";
import { TRIM_TYPES, guessTrimType } from "@/lib/trim-types";

const INDIGO = "#0049A7";
const FINAL_OUTPUT_UNITS = ["Pieces", "Dozen", "Sets", "Boxes"];
const FABRIC_UNITS = [{ value: "kg", label: "Kg" }, { value: "g", label: "Gram" }, { value: "m", label: "Metre" }];
const TRIM_CATEGORIES = ["Sizable", "Non-Sizable"];

let rowSeq = 0;
function newId() {
  rowSeq += 1;
  return `row-${Date.now()}-${rowSeq}`;
}

// ── Row shapes ──────────────────────────────────────────────────────────────
interface YarnRow { key: string; yarn_name: string; lot_id: string; fabricKey: string; colour_id: string; counts: string; consumption_pct: string; quantity: string; unit: string; notes: string }
interface FabricRow {
  key: string; fabric_name: string; product_id: string; lot_id: string; style_part_id: string; colour_id: string; source_type: string;
  knit_dia: string; finish_dia: string; consumption: string; unit: string; excess_pct: string; gsm: string;
  dyeing_rate: string; printing_rate: string; notes: string; size_breakdown: Record<string, string>;
}
interface SubProcessRow { key: string; name: string; min_rate: string; max_rate: string; planned_rate: string; notes: string }
interface ProcessRow {
  key: string; process_name: string; process_master_id: string; style_part_id: string; is_enabled: boolean;
  tolerance_pct: string; input_unit: string; output_unit: string; conversion_rule: string;
  min_rate: string; max_rate: string; planned_rate: string; notes: string;
  sub_processes: SubProcessRow[];
}
interface TrimRow { key: string; process_key: string; trim_name: string; trim_type: string; lot_id: string; style_part_id: string; colour_id: string; quantity: string; unit: string; category: string; excess_pct: string; notes: string; size_breakdown: Record<string, string>; same_qty?: boolean; same_value?: string }
interface PartColourRow { key: string; style_part_id: string; colour_id: string; sizeQty: Record<string, string> }
interface PackingRow {
  key: string; material_name: string; product_id: string; quantity: string; unit: string; excess_pct: string; consumption_stage: string; notes: string;
  /** Sizable: a different material for each size (e.g. a cover per size); Non-Sizable: one material for all sizes. */
  category: string; size_materials: Record<string, string>;
}
interface AdditionalCostRow { key: string; cost_type: "additional" | "agent_commission"; description: string; amount: string; basis: string; tds_pct: string; party_vendor_id: string; notes: string }
const GENDER_OPTIONS = ["Men's", "Women's", "Kids", "Newborn Baby"];

// ── Section shell ────────────────────────────────────────────────────────────
function Section({ n, title, subtitle, children }: { n: number; title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <section className="bg-card border border-border rounded-2xl overflow-hidden">
      <div className="px-6 py-4 border-b border-border flex items-start gap-3">
        <span
          className="flex-shrink-0 w-6 h-6 rounded-full text-[11px] font-bold flex items-center justify-center"
          style={{ background: `${INDIGO}18`, color: INDIGO }}
        >
          {n}
        </span>
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>
        </div>
      </div>
      <div className="p-6 space-y-4">{children}</div>
    </section>
  );
}

function AddRowButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-dashed border-border text-muted-foreground hover:text-foreground hover:border-foreground/40 transition-colors"
    >
      <Plus className="h-3.5 w-3.5" /> {label}
    </button>
  );
}

/** "5000", "1/40" or "2.5" as a number; NaN when it isn't one. */
function parseQty(v: string): number {
  const t = v.trim();
  const frac = /^(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)$/.exec(t);
  if (frac) return Number(frac[2]) ? Number(frac[1]) / Number(frac[2]) : NaN;
  return t === "" ? NaN : Number(t);
}

/** Pack-ratio calculator, opened right next to the ƒ button it belongs to. */
function FactorCalcModal({ anchor, onApply, onClose }: { anchor: DOMRect; onApply: (qty: number) => void; onClose: () => void }) {
  const [perPack, setPerPack] = useState("");
  const [perPc, setPerPc] = useState("");
  const pack = parseQty(perPack), pc = parseQty(perPc);
  const result = pack > 0 && pc > 0 ? +(pack / pc).toFixed(6) : null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onClose, true);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("scroll", onClose, true); };
  }, [onClose]);

  // Below the button, or above it when there isn't room; kept on screen.
  const W = 320, H = 300, gap = 8;
  const below = anchor.bottom + gap + H <= window.innerHeight;
  const top = below ? anchor.bottom + gap : Math.max(gap, anchor.top - gap - H);
  const left = Math.min(Math.max(gap, anchor.left), window.innerWidth - W - gap);

  return createPortal(
    <div className="fixed inset-0 z-[9999]" onMouseDown={onClose}>
      <div className="absolute bg-card border border-border rounded-2xl shadow-2xl p-4 space-y-3" style={{ top, left, width: W }}
        onMouseDown={(e) => e.stopPropagation()}>
        <h3 className="font-semibold text-sm">Factor Calculation</h3>
        <Field label="Per Pack Qty" hint="Number or fraction, e.g. 1/40">
          <Input autoFocus value={perPack} onChange={(e) => setPerPack(e.target.value)} placeholder="e.g. 5000" />
        </Field>
        <Field label="Per Pc Qty">
          <Input value={perPc} onChange={(e) => setPerPc(e.target.value)} placeholder="e.g. 25"
            onKeyDown={(e) => { if (e.key === "Enter" && result != null) { onApply(result); onClose(); } }} />
        </Field>
        <p className="text-sm">Qty / Pc: <span className="font-semibold">{result ?? "—"}</span>
          {(perPack && !(pack > 0)) || (perPc && !(pc > 0)) ? <span className="text-xs text-destructive"> · enter numbers like 5000 or 1/40</span> : null}
        </p>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="px-3 py-1.5 rounded-lg border border-border text-sm hover:bg-muted">Cancel</button>
          <button type="button" disabled={result == null} onClick={() => { if (result != null) onApply(result); onClose(); }}
            className="px-3 py-1.5 rounded-lg text-sm font-semibold text-white disabled:opacity-50" style={{ background: INDIGO }}>
            Apply
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

function RemoveRowButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="p-1.5 rounded-md text-muted-foreground hover:text-[#1D0DB0] hover:bg-[#1D0DB0]/10 transition-colors flex-shrink-0"
    >
      <Trash2 className="h-3.5 w-3.5" />
    </button>
  );
}

export function StyleForm({ styleId }: { styleId?: string }) {
  const isEdit = !!styleId;
  const router = useRouter();
  const qc = useQueryClient();
  const { can } = usePermissions();
  const hydrated = useRef(false);
  const [pendingImages, setPendingImages] = useState<PendingImage[]>([]);

  // ── Section 1: Basic Information ──────────────────────────────────────────
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [garmentType, setGarmentType] = useState("");
  const [gender, setGender] = useState("");
  const [brandId, setBrandId] = useState("");
  const [piecesPerBox, setPiecesPerBox] = useState("");
  const [fabricSource, setFabricSource] = useState<"yarn" | "purchased">("yarn");
  const [season, setSeason] = useState("");
  const [finalOutputUnit, setFinalOutputUnit] = useState("Pieces");
  const [targetPrice, setTargetPrice] = useState("");
  const [productId, setProductId] = useState("");
  const [linkedProduct, setLinkedProduct] = useState<{ code: string | null; gst_rate: number | null } | null>(null);

  // ── Section 2 & 3: Sizes / Colours / SKU ──────────────────────────────────
  const [sizeIds, setSizeIds] = useState<string[]>([]);
  const [colourIds, setColourIds] = useState<string[]>([]);
  const [rangeFrom, setRangeFrom] = useState("");
  const [rangeTo, setRangeTo] = useState("");
  const [rangeStep, setRangeStep] = useState("1");
  const [addingSizes, setAddingSizes] = useState(false);
  const [sizeQuantities, setSizeQuantities] = useState<Record<string, string>>({});
  const [sizeChartBySize, setSizeChartBySize] = useState<Record<string, string>>({});
  const [loadChartId, setLoadChartId] = useState("");
  const [partColours, setPartColours] = useState<PartColourRow[]>([]);
  const [factorCalc, setFactorCalc] = useState<{ key: string; anchor: DOMRect } | null>(null);
  const [newColourName, setNewColourName] = useState("");
  const [newColourError, setNewColourError] = useState("");
  const [addingColour, setAddingColour] = useState(false);

  // ── Section 4 & 5: Yarn / Fabric ───────────────────────────────────────────
  const [yarns, setYarns] = useState<YarnRow[]>([]);
  const [fabrics, setFabrics] = useState<FabricRow[]>([]);

  // ── Section 6 & 7: Workflow / Process configuration ───────────────────────
  const [processes, setProcesses] = useState<ProcessRow[]>([]);

  // ── Section 8: Trim Planning ────────────────────────────────────────────
  const [trims, setTrims] = useState<TrimRow[]>([]);

  // ── Section 9: Packing Material Planning ──────────────────────────────────
  const [packingMaterials, setPackingMaterials] = useState<PackingRow[]>([]);

  // ── Section 10: Additional Costs & Agent Commission ────────────────────────
  const [additionalCosts, setAdditionalCosts] = useState<AdditionalCostRow[]>([]);

  const [err, setErr] = useState<string | null>(null);

  // ── Reference data ─────────────────────────────────────────────────────────
  const sizes = useQuery({
    queryKey: ["master-sizes"],
    queryFn: async () => (await api.get("/master/sizes")).data.data as { id: string; name: string }[],
  });
  const createStylePart = useCreateMaster("stylePart");
  const styleParts = useQuery({
    queryKey: ["master-style-parts"],
    queryFn: async () => (await api.get("/master/style-parts")).data.data as { id: string; name: string }[],
  });
  const createBrand = useCreateMaster("brand");
  const brands = useQuery({
    queryKey: ["master-brands"],
    queryFn: async () => (await api.get("/master/brands")).data.data as { id: string; name: string }[],
  });
  const createColour = useCreateMaster("colour");
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string; hex_code: string | null }[],
  });
  const yarnLots = useQuery({
    queryKey: ["material-lots", "yarn", "ref"],
    queryFn: async () => (await api.get("/materials/lots", { params: { material_type: "yarn", page_size: 200 } })).data.data as { id: string; lot_number: string; yarn_count: string | null; product_name: string | null }[],
  });
  const yarnProducts = useQuery({
    queryKey: ["products", "yarn", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "yarn", page_size: 200 } })).data.data as { id: string; name: string; code?: string }[],
  });
  const fabricLots = useQuery({
    queryKey: ["material-lots", "fabric", "ref"],
    queryFn: async () => (await api.get("/materials/lots", { params: { material_type: "fabric", page_size: 200 } })).data.data as { id: string; lot_number: string; construction: string | null; colour: string | null; product_name: string | null }[],
  });
  const fabricProducts = useQuery({
    queryKey: ["products", "fabric", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "fabric", page_size: 200 } })).data.data as { id: string; name: string; code: string; gsm: string | null }[],
  });
  const trimLots = useQuery({
    queryKey: ["material-lots", "trim", "ref"],
    queryFn: async () => (await api.get("/materials/lots", { params: { material_type: "trim", page_size: 200 } })).data.data as { id: string; lot_number: string; trim_type: string | null; colour: string | null }[],
  });
  const trimProducts = useQuery({
    queryKey: ["products", "trim", "ref"],
    queryFn: async () => (await api.get("/products", { params: { product_type: "trim", page_size: 200 } })).data.data as { id: string; name: string; code: string; category_id: string | null; category_name: string | null }[],
  });
  const categories = useQuery({
    queryKey: ["master-categories"],
    queryFn: async () => (await api.get("/master/categories")).data.data as { id: string; name: string; product_type: string | null }[],
  });
  const vendors = useQuery({
    queryKey: ["vendors", "ref"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { page_size: 200 } })).data.data as { id: string; name: string; vendor_type: string }[],
  });
  const products = useQuery({
    queryKey: ["products", "ref"],
    queryFn: async () => (await api.get("/products", { params: { page_size: 200 } })).data.data as { id: string; name: string; code: string; product_type: string }[],
  });
  const packingProducts = useQuery({
    queryKey: ["products", "packing", "ref"],
    queryFn: async () => (await api.get("/products", { params: { page_size: 200, product_type: "packing" } })).data.data as { id: string; name: string; code: string }[],
  });
  const processMasters = useQuery({
    queryKey: ["master-processes", "garment"],
    queryFn: async () => (await api.get("/master/processes", { params: { used_for: "garment" } })).data.data as {
      id: string; name: string; default_unit: string | null; default_tolerance_pct: number | null;
      default_min_rate: number | null; default_max_rate: number | null; default_planned_rate: number | null;
    }[],
  });
  const sizeCharts = useQuery({
    queryKey: ["size-charts"],
    queryFn: async () => (await api.get("/production/size-charts")).data.data as {
      id: string; name: string; items: { size_id: string; quantity: number | null }[];
    }[],
  });

  // ── Existing style (edit mode only) ─────────────────────────────────────────
  interface StyleDetail {
    name: string; code: string | null; description: string | null;
    garment_type: string | null; gender: string | null; season: string | null;
    brand_id: string | null;
    final_output_unit: string | null;
    pieces_per_box: number | null; fabric_source: string;
    target_price: number | null;
    product_id: string | null; product_code: string | null; gst_rate: number | null;
    sizes: { size_id: string; sort_order: number; quantity: number | null; size_chart_id: string | null }[];
    colours: { colour_id: string; sort_order: number }[];
    part_colours: { style_part_id: string; colour_id: string | null; sort_order: number; sizes: { size_id: string; quantity: number | null }[] }[];
    yarns: {
      yarn_name: string; lot_id: string | null; style_fabric_id: string | null; colour_id: string | null;
      counts: string | null; consumption_pct: number | null; quantity: number | null; unit: string | null; notes: string | null;
    }[];
    fabrics: {
      id: string; fabric_name: string; product_id: string | null; lot_id: string | null; style_part_id: string | null; colour_id: string | null; source_type: string | null;
      knit_dia: number | null; finish_dia: number | null; consumption: number | null; unit: string | null; excess_pct: number | null;
      gsm: number | null; dyeing_rate: number | null; printing_rate: number | null; notes: string | null;
      size_breakdown: { size_id: string; quantity: number }[];
    }[];
    processes: {
      seq: number; process_name: string; process_master_id: string | null; style_part_id: string | null; is_enabled: boolean; tolerance_pct: number | null;
      input_unit: string | null; output_unit: string | null; conversion_rule: string | null;
      min_rate: number | null; max_rate: number | null; planned_rate: number | null; notes: string | null;
      sub_processes: { seq: number; name: string; min_rate: number | null; max_rate: number | null; planned_rate: number | null; notes: string | null }[];
    }[];
    trims: { process_seq: number | null; trim_name: string; trim_type: string | null; lot_id: string | null; style_part_id: string | null; colour_id: string | null; quantity: number | null; unit: string | null; category: string | null; excess_pct: number | null; notes: string | null; size_breakdown: { size_id: string; quantity: number }[] }[];
    packing_materials: { material_name: string; product_id: string | null; quantity: number | null; unit: string | null; excess_pct: number | null; consumption_stage: string | null; notes: string | null;
      category: string | null; size_materials: { size_id: string; material_name: string; product_id: string | null }[] }[];
    additional_costs: { cost_type: string; description: string; amount: number | null; basis: string | null; tds_pct: number | null; party_vendor_id: string | null; notes: string | null }[];
  }
  const styleStatus = (e: unknown) => (e as { response?: { status?: number } })?.response?.status ?? 0;
  const styleQuery = useQuery({
    queryKey: ["style-detail", styleId],
    queryFn: async () => (await api.get(`/production/styles/${styleId}`)).data.data as StyleDetail,
    enabled: isEdit,
    retry: (n, e) => ![403, 404, 422].includes(styleStatus(e)) && n < 2,
  });

  useEffect(() => {
    const d = styleQuery.data;
    if (!d || hydrated.current) return;
    hydrated.current = true;
    setName(d.name);
    setCode(d.code ?? "");
    setDescription(d.description ?? "");
    setGarmentType(d.garment_type ?? "");
    setGender(d.gender ?? "");
    setBrandId(d.brand_id ?? "");
    setPiecesPerBox(d.pieces_per_box != null ? String(d.pieces_per_box) : "");
    setFabricSource(d.fabric_source === "purchased" ? "purchased" : "yarn");
    setSeason(d.season ?? "");
    setFinalOutputUnit(d.final_output_unit ?? "Pieces");
    setTargetPrice(d.target_price != null ? String(d.target_price) : "");
    setProductId(d.product_id ?? "");
    setLinkedProduct(d.product_id ? { code: d.product_code, gst_rate: d.gst_rate } : null);
    setSizeIds([...d.sizes].sort((a, b) => a.sort_order - b.sort_order).map((s) => s.size_id));
    setSizeQuantities(Object.fromEntries(d.sizes.map((s) => [s.size_id, s.quantity != null ? String(s.quantity) : ""])));
    setSizeChartBySize(Object.fromEntries(d.sizes.filter((s) => s.size_chart_id).map((s) => [s.size_id, s.size_chart_id as string])));
    setColourIds([...d.colours].sort((a, b) => a.sort_order - b.sort_order).map((c) => c.colour_id));
    setPartColours([...d.part_colours].sort((a, b) => a.sort_order - b.sort_order).map((pc) => ({
      key: newId(), style_part_id: pc.style_part_id, colour_id: pc.colour_id ?? "",
      sizeQty: Object.fromEntries(pc.sizes.map((s) => [s.size_id, s.quantity != null ? String(Number(s.quantity)) : ""])),
    })));
    const fabricKeyById = new Map(d.fabrics.map((f) => [f.id, newId()]));
    setFabrics(d.fabrics.map((f) => ({
      key: fabricKeyById.get(f.id)!, fabric_name: f.fabric_name, product_id: f.product_id ?? "", lot_id: f.lot_id ?? "",
      style_part_id: f.style_part_id ?? "", colour_id: f.colour_id ?? "", source_type: f.source_type ?? "",
      knit_dia: f.knit_dia != null ? String(f.knit_dia) : "", finish_dia: f.finish_dia != null ? String(f.finish_dia) : "",
      consumption: f.consumption != null ? String(f.consumption) : "", unit: f.unit ?? "",
      excess_pct: f.excess_pct != null ? String(f.excess_pct) : "",
      gsm: f.gsm != null ? String(f.gsm) : "",
      dyeing_rate: f.dyeing_rate != null ? String(f.dyeing_rate) : "",
      printing_rate: f.printing_rate != null ? String(f.printing_rate) : "",
      notes: f.notes ?? "",
      size_breakdown: Object.fromEntries(f.size_breakdown.map((s) => [s.size_id, String(s.quantity)])),
    })));
    setYarns(d.yarns.map((y) => ({
      key: newId(), yarn_name: y.yarn_name, lot_id: y.lot_id ?? "",
      fabricKey: (y.style_fabric_id && fabricKeyById.get(y.style_fabric_id)) || "",
      colour_id: y.colour_id ?? "", counts: y.counts ?? "", consumption_pct: y.consumption_pct != null ? String(y.consumption_pct) : "",
      quantity: y.quantity != null ? String(y.quantity) : "", unit: y.unit ?? "", notes: y.notes ?? "",
    })));
    const loadedProcesses = [...d.processes].sort((a, b) => a.seq - b.seq).map((p) => ({
      seq: p.seq, row: {
      key: newId(), process_name: p.process_name, process_master_id: p.process_master_id ?? "", style_part_id: p.style_part_id ?? "", is_enabled: p.is_enabled,
      tolerance_pct: p.tolerance_pct != null ? String(p.tolerance_pct) : "",
      input_unit: p.input_unit ?? "", output_unit: p.output_unit ?? "", conversion_rule: p.conversion_rule ?? "",
      min_rate: p.min_rate != null ? String(p.min_rate) : "", max_rate: p.max_rate != null ? String(p.max_rate) : "",
      planned_rate: p.planned_rate != null ? String(p.planned_rate) : "", notes: p.notes ?? "",
      sub_processes: [...p.sub_processes].sort((a, b) => a.seq - b.seq).map((sp) => ({
        key: newId(), name: sp.name,
        min_rate: sp.min_rate != null ? String(sp.min_rate) : "",
        max_rate: sp.max_rate != null ? String(sp.max_rate) : "",
        planned_rate: sp.planned_rate != null ? String(sp.planned_rate) : "",
        notes: sp.notes ?? "",
      })),
    } as ProcessRow }));
    setProcesses(loadedProcesses.map((lp) => lp.row));
    setTrims(d.trims.map((t) => ({
      key: newId(), process_key: loadedProcesses.find((lp) => lp.seq === t.process_seq)?.row.key ?? "", trim_name: t.trim_name, trim_type: t.trim_type ?? "", lot_id: t.lot_id ?? "",
      style_part_id: t.style_part_id ?? "", colour_id: t.colour_id ?? "",
      quantity: t.quantity != null ? String(t.quantity) : "", unit: t.unit ?? "",
      category: t.category ?? "Sizable", excess_pct: t.excess_pct != null ? String(t.excess_pct) : "", notes: t.notes ?? "",
      size_breakdown: Object.fromEntries(t.size_breakdown.map((sb) => [sb.size_id, String(sb.quantity)])),
      ...(() => {
        const vals = t.size_breakdown.map((sb) => Number(sb.quantity));
        const same = vals.length > 1 && vals.length === d.sizes.length && vals.every((v) => v === vals[0]);
        return same ? { same_qty: true, same_value: String(vals[0]) } : {};
      })(),
    })));
    setPackingMaterials(d.packing_materials.map((p) => ({
      key: newId(), material_name: p.material_name, product_id: p.product_id ?? "",
      quantity: p.quantity != null ? String(p.quantity) : "", unit: p.unit ?? "",
      excess_pct: p.excess_pct != null ? String(p.excess_pct) : "", consumption_stage: p.consumption_stage ?? "", notes: p.notes ?? "",
      category: p.category ?? "Non-Sizable",
      size_materials: Object.fromEntries((p.size_materials ?? []).filter((m) => m.product_id).map((m) => [m.size_id, m.product_id as string])),
    })));
    setAdditionalCosts(d.additional_costs.map((a) => ({
      key: newId(), cost_type: a.cost_type === "agent_commission" ? "agent_commission" : "additional",
      description: a.description, amount: a.amount != null ? String(a.amount) : "",
      basis: asBasis(a.basis), tds_pct: a.tds_pct != null ? String(Number(a.tds_pct)) : "",
      party_vendor_id: a.party_vendor_id ?? "", notes: a.notes ?? "",
    })));
  }, [styleQuery.data]);

  const sizeById = useMemo(() => new Map((sizes.data ?? []).map((s) => [s.id, s.name])), [sizes.data]);
  const colourById = useMemo(() => new Map((colours.data ?? []).map((c) => [c.id, c.name])), [colours.data]);
  const totalTolerancePct = useMemo(
    () => processes.filter((p) => p.is_enabled && p.tolerance_pct).reduce((sum, p) => sum + Number(p.tolerance_pct), 0),
    [processes]
  );
  const yarnCompositionByFabric = useMemo(() => {
    const totals = new Map<string, number>();
    for (const y of yarns) {
      if (!y.fabricKey || !y.consumption_pct) continue;
      totals.set(y.fabricKey, (totals.get(y.fabricKey) ?? 0) + Number(y.consumption_pct));
    }
    return totals;
  }, [yarns]);
  const agentVendors = useMemo(() => (vendors.data ?? []).filter((v) => v.vendor_type === "agent"), [vendors.data]);

  function toggleSize(id: string) {
    setSizeIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }
  function toggleColour(id: string) {
    setColourIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }
  // Saves a new colour to the Colour Master and ticks it for this style.
  async function addColour() {
    const name = newColourName.trim();
    if (!name || !createColour || addingColour) return;
    const existing = (colours.data ?? []).find((c) => c.name.trim().toLowerCase() === name.toLowerCase());
    if (existing) {
      setColourIds((prev) => (prev.includes(existing.id) ? prev : [...prev, existing.id]));
      setNewColourName("");
      return;
    }
    setAddingColour(true);
    setNewColourError("");
    try {
      const id = await createColour(name);
      setColourIds((prev) => [...prev, id]);
      setNewColourName("");
    } catch (e) {
      setNewColourError(parseApiError(e, "Could not add this colour."));
    } finally {
      setAddingColour(false);
    }
  }
  function addPartColour() {
    setPartColours((r) => [...r, { key: newId(), style_part_id: "", colour_id: "", sizeQty: {} }]);
  }
  function updatePartColour(key: string, patch: Partial<PartColourRow>) {
    setPartColours((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function removePartColour(key: string) {
    setPartColours((r) => r.filter((row) => row.key !== key));
  }
  function updatePartSizeQty(key: string, sizeId: string, qty: string) {
    setPartColours((r) => r.map((row) => (row.key === key ? { ...row, sizeQty: { ...row.sizeQty, [sizeId]: qty } } : row)));
  }
  function loadSizeChart(chartId: string) {
    setLoadChartId(chartId);
    const chart = (sizeCharts.data ?? []).find((c) => c.id === chartId);
    if (!chart) return;
    const newIds = chart.items.map((i) => i.size_id);
    setSizeIds((prev) => Array.from(new Set([...prev, ...newIds])));
    setSizeQuantities((prev) => {
      const next = { ...prev };
      for (const i of chart.items) next[i.size_id] = i.quantity != null ? String(i.quantity) : "";
      return next;
    });
    setSizeChartBySize((prev) => {
      const next = { ...prev };
      for (const i of chart.items) next[i.size_id] = chartId;
      return next;
    });
  }

  async function addSizeRange() {
    const fromStr = rangeFrom.trim();
    if (!fromStr) return;
    const toStr = rangeTo.trim();
    const isPlainNumber = (s: string) => /^-?\d+(\.\d+)?$/.test(s);

    let values: string[];
    if (toStr) {
      // A "To" bound only makes sense as a numeric run (e.g. 75 to 100 step 5).
      if (!isPlainNumber(fromStr) || !isPlainNumber(toStr)) {
        setErr('A size range needs plain numbers in "From" and "To", e.g. 75 to 100. For a text size like "0-3M" or "XL", leave "To" blank.');
        return;
      }
      const from = parseFloat(fromStr);
      const to = parseFloat(toStr);
      const step = parseFloat(rangeStep) || 1;
      if (to < from || step <= 0) {
        setErr('"To" must be greater than or equal to "From", and step must be positive.');
        return;
      }
      values = [];
      for (let v = from; v <= to + 1e-9; v += step) values.push(String(Math.round(v * 100) / 100));
    } else {
      // No range end — add "From" as a single literal size name, numeric or
      // text alike (e.g. "0-3M", "XL", "Free Size").
      values = [fromStr];
    }
    setErr("");
    setAddingSizes(true);
    try {
      const newIds: string[] = [];
      for (const v of values) {
        const res = await api.post("/master/sizes", { name: v });
        newIds.push(res.data.data.id);
      }
      await qc.invalidateQueries({ queryKey: ["master-sizes"] });
      setSizeIds((prev) => Array.from(new Set([...prev, ...newIds])));
      setRangeFrom("");
      setRangeTo("");
      setRangeStep("1");
    } catch (e) {
      setErr(parseApiError(e, "Failed to add size(s). Please try again."));
    } finally {
      setAddingSizes(false);
    }
  }

  // Same shape the server gives each SKU: name-size-colour, or name-size
  // when the style is packed in boxes (IC-298-XL-White / IC-332-45).
  const skuPreview = useMemo(() => {
    if (!sizeIds.length) return [];
    const slug = (v: string) => v.trim().replace(/\s+/g, "-");
    const base = slug(name) || "STYLE";
    const boxed = finalOutputUnit === "Boxes";
    const rows: { sku: string; size: string; colour: string }[] = [];
    if (boxed || !colourIds.length) {
      for (const sId of sizeIds) {
        const sizeName = sizeById.get(sId) ?? "";
        rows.push({ sku: `${base}-${slug(sizeName)}`, size: sizeName, colour: "" });
      }
    } else {
      for (const cId of colourIds) {
        for (const sId of sizeIds) {
          const sizeName = sizeById.get(sId) ?? "";
          const colourName = colourById.get(cId) ?? "";
          rows.push({ sku: `${base}-${slug(sizeName)}-${slug(colourName)}`, size: sizeName, colour: colourName });
        }
      }
    }
    return rows;
  }, [sizeIds, colourIds, sizeById, colourById, name, finalOutputUnit]);

  // ── Yarn rows ────────────────────────────────────────────────────────────
  function addYarn() {
    setYarns((r) => [...r, {
      key: newId(), yarn_name: "", lot_id: "", fabricKey: "", colour_id: "", counts: "", consumption_pct: "",
      quantity: "", unit: "kg", notes: "",
    }]);
  }
  function updateYarn(key: string, patch: Partial<YarnRow>) {
    setYarns((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function linkedYarnLots(yarnName: string) {
    return (yarnLots.data ?? []).filter((l) => l.product_name === yarnName);
  }
  // Batches to offer for a yarn: its own, or — when none are linked to it —
  // batches not linked to any yarn yet (older batches have no link).
  function yarnBatchOptions(y: YarnRow) {
    const own = linkedYarnLots(y.yarn_name);
    const pool = own.length ? own : (yarnLots.data ?? []).filter((l) => !l.product_name);
    const lots = pool.some((l) => l.id === y.lot_id) || !y.lot_id
      ? pool
      : [...pool, ...(yarnLots.data ?? []).filter((l) => l.id === y.lot_id)];
    return lots;
  }
  /** One linked batch is chosen for you; the picker shows only when there's a choice to make. */
  function showYarnBatchPicker(y: YarnRow) {
    if (!y.yarn_name) return false;
    const own = linkedYarnLots(y.yarn_name);
    if (own.length === 1 && (!y.lot_id || y.lot_id === own[0].id)) return false;
    return yarnBatchOptions(y).length > 0;
  }
  // Choosing a yarn links its batch when it has just one, and takes the
  // yarn count from it; with several batches a batch picker appears.
  function selectYarn(key: string, yarnName: string) {
    const linked = linkedYarnLots(yarnName);
    setYarns((r) => r.map((row) => {
      if (row.key !== key) return row;
      const lot = linked.length === 1 ? linked[0] : null;
      return { ...row, yarn_name: yarnName, lot_id: lot ? lot.id : "", counts: row.counts || lot?.yarn_count || "" };
    }));
  }
  function removeYarn(key: string) {
    setYarns((r) => r.filter((row) => row.key !== key));
  }

  // ── Fabric rows ──────────────────────────────────────────────────────────
  function addFabric() {
    setFabrics((r) => [...r, {
      key: newId(), fabric_name: "", product_id: "", lot_id: "", style_part_id: "", colour_id: "", source_type: "",
      knit_dia: "", finish_dia: "", consumption: "", unit: "kg", excess_pct: "", gsm: "",
      dyeing_rate: "", printing_rate: "", notes: "", size_breakdown: {},
    }]);
  }
  function updateFabric(key: string, patch: Partial<FabricRow>) {
    setFabrics((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function linkedFabricLots(fabricName: string) {
    return (fabricLots.data ?? []).filter((l) => l.product_name === fabricName);
  }
  // Choosing a fabric drops any lot from the previous fabric; a fabric with a
  // single linked lot has nothing to choose, so that lot is picked for you.
  // The fabric is chosen by its code in the Fabric master (not a batch / SKU);
  // a row saved before that keeps its name until a code is picked.
  function selectFabric(key: string, value: string) {
    const product = (fabricProducts.data ?? []).find((p) => p.id === value);
    const fabricName = product ? product.name : value;
    const linked = linkedFabricLots(fabricName);
    setFabrics((r) => r.map((row) => (row.key === key ? {
      ...row, product_id: product?.id ?? "", fabric_name: fabricName,
      lot_id: linked.length === 1 ? linked[0].id : "",
      gsm: row.gsm || (product?.gsm != null ? String(Number(product.gsm)) : ""),
    } : row)));
  }
  /** The fabric picker's value: the product, else a matching name, else the bare saved name. */
  function fabricPick(f: FabricRow) {
    if (f.product_id) return f.product_id;
    const byName = (fabricProducts.data ?? []).filter((p) => p.name === f.fabric_name);
    return byName.length === 1 ? byName[0].id : f.fabric_name;
  }
  function fabricLotOptions(f: FabricRow) {
    if (!f.fabric_name) return [];
    // A name from before the fabric dropdown has no link to go by, so it keeps
    // the full list. The saved lot stays listed even if it isn't linked.
    const inMaster = (fabricProducts.data ?? []).some((p) => p.name === f.fabric_name);
    const lots = !fabricProducts.data || inMaster
      ? (fabricLots.data ?? []).filter((l) => l.product_name === f.fabric_name || l.id === f.lot_id)
      : fabricLots.data ?? [];
    return lots.map((l) => ({ value: l.id, label: l.lot_number, meta: [l.construction, l.colour].filter(Boolean).join(" · ") || undefined }));
  }
  function removeFabric(key: string) {
    setFabrics((r) => r.filter((row) => row.key !== key));
  }
  function updateFabricSizeQty(key: string, sizeId: string, qty: string) {
    setFabrics((r) => r.map((row) => (row.key === key ? { ...row, size_breakdown: { ...row.size_breakdown, [sizeId]: qty } } : row)));
  }

  // ── Process rows ─────────────────────────────────────────────────────────
  function addProcess() {
    setProcesses((r) => [...r, {
      key: newId(), process_name: "", process_master_id: "", style_part_id: "", is_enabled: true,
      tolerance_pct: "", input_unit: "", output_unit: "", conversion_rule: "",
      min_rate: "", max_rate: "", planned_rate: "", notes: "", sub_processes: [],
    }]);
  }
  function updateProcess(key: string, patch: Partial<ProcessRow>) {
    setProcesses((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function selectProcessMaster(key: string, masterId: string) {
    const master = (processMasters.data ?? []).find((m) => m.id === masterId);
    setProcesses((r) => r.map((row) => {
      if (row.key !== key) return row;
      if (!master) return { ...row, process_master_id: "" };
      return {
        ...row,
        process_master_id: masterId,
        process_name: row.process_name.trim() ? row.process_name : master.name,
        tolerance_pct: row.tolerance_pct || (master.default_tolerance_pct != null ? String(master.default_tolerance_pct) : ""),
        input_unit: row.input_unit || master.default_unit || "",
        output_unit: row.output_unit || master.default_unit || "",
        min_rate: row.min_rate || (master.default_min_rate != null ? String(master.default_min_rate) : ""),
        max_rate: row.max_rate || (master.default_max_rate != null ? String(master.default_max_rate) : ""),
        planned_rate: row.planned_rate || (master.default_planned_rate != null ? String(master.default_planned_rate) : ""),
      };
    }));
  }
  /** One dropdown names the process: a saved process ("m:<id>") fills the
   *  blank fields below from its defaults; "c:<name>" is a name kept on
   *  this style only (older styles). */
  function pickProcess(key: string, v: string) {
    if (!v) { updateProcess(key, { process_master_id: "", process_name: "" }); return; }
    if (v.startsWith("c:")) { updateProcess(key, { process_master_id: "", process_name: v.slice(2) }); return; }
    const id = v.slice(2);
    const master = (processMasters.data ?? []).find((m) => m.id === id);
    if (!master) { updateProcess(key, { process_master_id: id }); return; }
    updateProcess(key, { process_name: master.name });
    selectProcessMaster(key, id);
  }
  /** A process typed in the dropdown is saved to the Process master so the
   *  next style can pick it too; without that permission it stays on this style. */
  async function createProcess(key: string, name: string): Promise<string> {
    const clean = name.trim();
    if (!can("master_data.create")) {
      updateProcess(key, { process_master_id: "", process_name: clean });
      return `c:${clean}`;
    }
    const res = await api.post("/master/processes", { name: clean, used_for: "garment" });
    await qc.invalidateQueries({ queryKey: ["master-processes"] });
    const id = res.data.data.id as string;
    updateProcess(key, { process_master_id: id, process_name: clean });
    return `m:${id}`;
  }
  function removeProcess(key: string) {
    setProcesses((r) => r.filter((row) => row.key !== key));
    setTrims((r) => r.map((t) => (t.process_key === key ? { ...t, process_key: "" } : t)));
  }
  function moveProcess(key: string, dir: -1 | 1) {
    setProcesses((r) => {
      const idx = r.findIndex((row) => row.key === key);
      const swapWith = idx + dir;
      if (idx === -1 || swapWith < 0 || swapWith >= r.length) return r;
      const copy = [...r];
      [copy[idx], copy[swapWith]] = [copy[swapWith], copy[idx]];
      return copy;
    });
  }
  function addSubProcess(processKey: string) {
    setProcesses((r) => r.map((row) => row.key === processKey
      ? { ...row, sub_processes: [...row.sub_processes, { key: newId(), name: "", min_rate: "", max_rate: "", planned_rate: "", notes: "" }] }
      : row));
  }
  function updateSubProcess(processKey: string, subKey: string, patch: Partial<SubProcessRow>) {
    setProcesses((r) => r.map((row) => row.key === processKey
      ? { ...row, sub_processes: row.sub_processes.map((sp) => (sp.key === subKey ? { ...sp, ...patch } : sp)) }
      : row));
  }
  function removeSubProcess(processKey: string, subKey: string) {
    setProcesses((r) => r.map((row) => row.key === processKey
      ? { ...row, sub_processes: row.sub_processes.filter((sp) => sp.key !== subKey) }
      : row));
  }

  // ── Trim rows ────────────────────────────────────────────────────────────
  function addTrim(processKey = "") {
    setTrims((r) => [...r, { key: newId(), process_key: processKey, trim_name: "", trim_type: "", lot_id: "", style_part_id: "", colour_id: "", quantity: "", unit: "Nos", category: "Sizable", excess_pct: "", notes: "", size_breakdown: {} }]);
  }
  // Trims come from the Trims master (Inventory > Products), grouped by type:
  // the trim type is the trim's sub-category there.
  const isGeneric = (name: string) => /^trims?$/i.test(name.trim());
  const trimCategories = (categories.data ?? []).filter((c) => c.product_type === "trim" && !isGeneric(c.name));
  const trimTypeOptions = Array.from(new Set<string>([...TRIM_TYPES, ...trimCategories.map((c) => c.name)]));
  /** A trim's type: its sub-category, or a guess from its name when it only sits under a plain "Trim" one. */
  const trimTypeOf = (p: { name: string; category_name: string | null }) =>
    p.category_name && !isGeneric(p.category_name) ? p.category_name : guessTrimType(p.name);
  function trimValue(t: TrimRow): string {
    const match = (trimProducts.data ?? []).find((p) => p.name === t.trim_name);
    return match ? `p:${match.id}` : t.trim_name ? `c:${t.trim_name}` : "";
  }
  function trimOptions(t: TrimRow) {
    const all = trimProducts.data ?? [];
    const ofType = t.trim_type ? all.filter((p) => trimTypeOf(p) === t.trim_type) : all;
    const opts: { value: string; label: string; meta?: string }[] = ofType.map((p) => ({ value: `p:${p.id}`, label: p.name, meta: [p.code && `SKU ${p.code}`, trimTypeOf(p)].filter(Boolean).join(" · ") || undefined }));
    if (t.trim_name && !all.some((p) => p.name === t.trim_name)) opts.push({ value: `c:${t.trim_name}`, label: t.trim_name, meta: "not in the Trims master" });
    return opts;
  }
  function pickTrim(key: string, v: string) {
    if (v.startsWith("c:")) { updateTrim(key, { trim_name: v.slice(2) }); return; }
    const product = (trimProducts.data ?? []).find((p) => `p:${p.id}` === v);
    if (!product) return;   // just created: createTrim already filled the row
    setTrims((r) => r.map((row) => row.key !== key ? row : {
      ...row, trim_name: product.name,
      trim_type: row.trim_type || trimTypeOf(product),
    }));
  }
  /** A trim typed in the dropdown is added to the Trims master (under its
   *  type) so it can be stocked and picked again; without that permission
   *  the name stays on this style only. */
  async function createTrim(t: TrimRow, name: string): Promise<string> {
    const clean = name.trim();
    const type = t.trim_type || guessTrimType(clean);
    if (!can("master_data.create")) {
      updateTrim(t.key, { trim_name: clean, trim_type: type });
      return `c:${clean}`;
    }
    const base = "TRM-" + (clean.toUpperCase().replace(/[^A-Z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 30) || "TRIM");
    const category = trimCategories.find((c) => c.name === type);
    let res;
    try {
      res = await api.post("/products", { code: base, name: clean, product_type: "trim", category_id: category?.id });
    } catch {
      res = await api.post("/products", { code: `${base}-${Math.floor(100 + Math.random() * 900)}`, name: clean, product_type: "trim", category_id: category?.id });
    }
    await qc.invalidateQueries({ queryKey: ["products", "trim", "ref"] });
    updateTrim(t.key, { trim_name: clean, trim_type: type });
    return `p:${res.data.data.id}`;
  }
  function updateTrim(key: string, patch: Partial<TrimRow>) {
    setTrims((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  /** The per-size quantities a trim row really has: one value for every
   *  size when "Same for every size" is on, else what was typed per size. */
  function trimSizes(t: TrimRow): Record<string, string> {
    if (t.category !== "Sizable") return {};
    if (t.same_qty) return t.same_value ? Object.fromEntries(sizeIds.map((id) => [id, t.same_value as string])) : {};
    return Object.fromEntries(sizeIds.filter((id) => t.size_breakdown[id]).map((id) => [id, t.size_breakdown[id]]));
  }
  const trimHasSizes = (t: TrimRow) => Object.values(trimSizes(t)).some((v) => Number(v) > 0);
  /** Qty per piece from the sizes: "4" when every size has 4, "2–4" when they
   *  differ (a lot works out the real total from its pieces per size). */
  function trimPerPiece(t: TrimRow): { text: string; same: number | null } {
    const vals = Object.values(trimSizes(t)).map(Number).filter((v) => v > 0);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const allSizes = vals.length === sizeIds.length;
    if (lo === hi) return { text: allSizes ? String(lo) : `${lo} (some sizes none)`, same: allSizes ? lo : null };
    return { text: `${lo}–${hi}`, same: null };
  }
  function updateTrimSizeQty(key: string, sizeId: string, qty: string) {
    setTrims((r) => r.map((row) => (row.key === key ? { ...row, size_breakdown: { ...row.size_breakdown, [sizeId]: qty } } : row)));
  }
  function removeTrim(key: string) {
    setTrims((r) => r.filter((row) => row.key !== key));
  }

  // ── Packing material rows ──────────────────────────────────────────────────
  function addPacking() {
    setPackingMaterials((r) => [...r, { key: newId(), material_name: "", product_id: "", quantity: "", unit: "Nos", excess_pct: "", consumption_stage: "", notes: "", category: "Non-Sizable", size_materials: {} }]);
  }
  function updatePacking(key: string, patch: Partial<PackingRow>) {
    setPackingMaterials((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function removePacking(key: string) {
    setPackingMaterials((r) => r.filter((row) => row.key !== key));
  }

  // ── Additional cost rows ─────────────────────────────────────────────────
  function addAdditionalCost() {
    setAdditionalCosts((r) => [...r, { key: newId(), cost_type: "additional", description: "", amount: "", basis: "lumpsum", tds_pct: "", party_vendor_id: "", notes: "" }]);
  }
  function updateAdditionalCost(key: string, patch: Partial<AdditionalCostRow>) {
    setAdditionalCosts((r) => r.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }
  function removeAdditionalCost(key: string) {
    setAdditionalCosts((r) => r.filter((row) => row.key !== key));
  }

  const mut = useMutation({
    mutationFn: async () => {
      // Saving replaces every section, so an edit must start from the loaded style.
      if (isEdit && !hydrated.current) throw new Error("The style hasn't loaded yet, so it can't be saved. Reload the page and try again.");
      // A trim row with a type but no trim picked is kept under its type
      // (e.g. "Thread / Cone"); one with neither can't be saved, so say so
      // instead of dropping it.
      const trimName = (t: TrimRow) => t.trim_name.trim() || t.trim_type.trim();
      const nameless = trims.find((t) => !trimName(t) && (t.quantity || t.colour_id || t.lot_id || t.notes || t.excess_pct));
      if (nameless) {
        const proc = processes.find((p) => p.key === nameless.process_key)?.process_name;
        throw new Error(`Pick the trim for the row${proc ? ` in ${proc}` : ""} (or remove that row) before saving.`);
      }
      const submittedFabricIndexByKey = new Map(
        fabrics.filter((f) => f.fabric_name.trim()).map((f, i) => [f.key, i])
      );
      const payload = {
        name: name.trim(),
        code: code.trim() || undefined,
        description: description.trim() || undefined,
        garment_type: garmentType.trim() || undefined,
        gender: gender.trim() || undefined,
        brand_id: brandId || undefined,
        pieces_per_box: piecesPerBox ? Number(piecesPerBox) : undefined,
        fabric_source: fabricSource,
        season: season.trim() || undefined,
        final_output_unit: finalOutputUnit || undefined,
        target_price: targetPrice ? Number(targetPrice) : undefined,
        product_id: productId || undefined,
        sizes: sizeIds.map((size_id, i) => ({
          size_id, sort_order: i,
          quantity: sizeQuantities[size_id] ? Number(sizeQuantities[size_id]) : undefined,
          size_chart_id: sizeChartBySize[size_id] || undefined,
        })),
        colours: colourIds.map((colour_id, i) => ({ colour_id, sort_order: i })),
        part_colours: partColours.filter((p) => p.style_part_id).map((p, i) => ({
          style_part_id: p.style_part_id,
          colour_id: p.colour_id || undefined,
          sort_order: i,
          sizes: Object.entries(p.sizeQty)
            .filter(([, v]) => v)
            .map(([size_id, qty], j) => ({ size_id, quantity: Number(qty), sort_order: j })),
        })),
        yarns: (fabricSource === "yarn" ? yarns : []).filter((y) => y.yarn_name.trim()).map((y) => ({
          yarn_name: y.yarn_name.trim(),
          lot_id: y.lot_id || undefined,
          fabric_index: y.fabricKey ? submittedFabricIndexByKey.get(y.fabricKey) : undefined,
          colour_id: y.colour_id || undefined,
          counts: y.counts.trim() || undefined,
          consumption_pct: y.consumption_pct ? Number(y.consumption_pct) : undefined,
          quantity: y.quantity ? Number(y.quantity) : undefined,
          unit: y.unit || undefined,
          notes: y.notes || undefined,
        })),
        fabrics: fabrics.filter((f) => f.fabric_name.trim()).map((f) => ({
          fabric_name: f.fabric_name.trim(),
          product_id: f.product_id || undefined,
          lot_id: f.lot_id || undefined,
          style_part_id: f.style_part_id || undefined,
          colour_id: f.colour_id || undefined,
          source_type: f.source_type || undefined,
          knit_dia: f.knit_dia ? Number(f.knit_dia) : undefined,
          finish_dia: f.finish_dia ? Number(f.finish_dia) : undefined,
          consumption: f.consumption ? Number(f.consumption) : undefined,
          unit: f.unit || undefined,
          excess_pct: f.excess_pct ? Number(f.excess_pct) : undefined,
          gsm: f.gsm ? Number(f.gsm) : undefined,
          dyeing_rate: f.dyeing_rate ? Number(f.dyeing_rate) : undefined,
          printing_rate: f.printing_rate ? Number(f.printing_rate) : undefined,
          notes: f.notes || undefined,
          size_breakdown: Object.entries(f.size_breakdown).filter(([, v]) => v).map(([size_id, qty]) => ({ size_id, quantity: Number(qty) })),
        })),
        processes: processes.filter((p) => p.process_name.trim()).map((p, i) => ({
          seq: i,
          process_name: p.process_name.trim(),
          process_master_id: p.process_master_id || undefined,
          style_part_id: p.style_part_id || undefined,
          is_enabled: p.is_enabled,
          tolerance_pct: p.tolerance_pct ? Number(p.tolerance_pct) : undefined,
          input_unit: p.input_unit || undefined,
          output_unit: p.output_unit || undefined,
          conversion_rule: p.conversion_rule || undefined,
          min_rate: p.min_rate ? Number(p.min_rate) : undefined,
          max_rate: p.max_rate ? Number(p.max_rate) : undefined,
          planned_rate: p.planned_rate ? Number(p.planned_rate) : undefined,
          notes: p.notes || undefined,
          sub_processes: p.sub_processes.filter((sp) => sp.name.trim()).map((sp, si) => ({
            seq: si, name: sp.name.trim(),
            min_rate: sp.min_rate ? Number(sp.min_rate) : undefined,
            max_rate: sp.max_rate ? Number(sp.max_rate) : undefined,
            planned_rate: sp.planned_rate ? Number(sp.planned_rate) : undefined,
            notes: sp.notes || undefined,
          })),
        })),
        trims: trims.filter((t) => trimName(t)).map((t) => ({
          trim_name: trimName(t),
          lot_id: t.lot_id || undefined,
          style_part_id: t.style_part_id || undefined,
          colour_id: t.colour_id || undefined,
          quantity: trimHasSizes(t) ? trimPerPiece(t).same ?? undefined : t.quantity ? Number(t.quantity) : undefined,
          unit: t.unit || undefined,
          category: t.category || undefined,
          trim_type: t.trim_type || undefined,
          process_seq: (() => {
            const named = processes.filter((p) => p.process_name.trim());
            const idx = named.findIndex((p) => p.key === t.process_key);
            return idx >= 0 ? idx : undefined;
          })(),
          excess_pct: t.excess_pct ? Number(t.excess_pct) : undefined,
          notes: t.notes || undefined,
          size_breakdown: t.category === "Sizable"
            ? Object.entries(trimSizes(t)).filter(([, v]) => v).map(([size_id, qty]) => ({ size_id, quantity: Number(qty) }))
            : [],
        })),
        packing_materials: packingMaterials.filter((p) => p.material_name.trim()).map((p) => ({
          material_name: p.material_name.trim(),
          product_id: p.product_id || undefined,
          quantity: p.quantity ? Number(p.quantity) : undefined,
          unit: p.unit || undefined,
          excess_pct: p.excess_pct ? Number(p.excess_pct) : undefined,
          consumption_stage: p.consumption_stage || undefined,
          notes: p.notes || undefined,
          category: p.category || undefined,
          size_materials: p.category === "Sizable"
            ? sizeIds.map((size_id) => {
              const pid = p.size_materials[size_id] || p.product_id;
              const prod = (packingProducts.data ?? []).find((pp) => pp.id === pid);
              return pid ? { size_id, product_id: pid, material_name: prod?.name ?? p.material_name.trim() } : null;
            }).filter((m): m is { size_id: string; product_id: string; material_name: string } => m !== null)
            : [],
        })),
        additional_costs: additionalCosts.filter((a) => a.description.trim()).map((a) => ({
          cost_type: a.cost_type,
          description: a.description.trim(),
          amount: a.amount ? Number(a.amount) : undefined,
          basis: asBasis(a.basis),
          tds_pct: a.tds_pct ? Number(a.tds_pct) : undefined,
          party_vendor_id: a.cost_type === "agent_commission" && a.party_vendor_id ? a.party_vendor_id : undefined,
          notes: a.notes || undefined,
        })),
      };
      return isEdit
        ? api.patch(`/production/styles/${styleId}`, payload)
        : api.post("/production/styles", payload);
    },
    onSuccess: async (res) => {
      const saved = res.data.data;
      // Show the saved style straight away on its page (no stale copy).
      qc.setQueryData(["style-detail", saved.id], saved);
      qc.invalidateQueries({ queryKey: ["styles-list"] });
      qc.invalidateQueries({ queryKey: ["style-detail", saved.id] });
      qc.invalidateQueries({ queryKey: ["products"] });
      if (pendingImages.length) {
        const failed = await uploadPendingImages(saved.id, pendingImages);
        qc.invalidateQueries({ queryKey: styleImagesKey(saved.id) });
        if (failed.length) window.alert(`The style is saved, but these pictures didn't upload: ${failed.join(", ")}. Add them again from Edit Style.`);
      }
      // What happened to the SKUs of sizes taken off (or put back): shown on the style page.
      const msg: string | undefined = res.data.message;
      if (msg && msg !== "Style updated") {
        try { sessionStorage.setItem(`style-note:${saved.id}`, msg.replace(/^Style updated\.\s*/, "")); } catch { /* storage off */ }
      }
      router.push(`/production/styles/${saved.id}`);
    },
    onError: (e: unknown) => {
      // A check made here before sending throws a plain Error; the server's
      // reply comes in its own envelope.
      setErr(e instanceof Error && !(e as { isAxiosError?: boolean }).isAxiosError
        ? e.message
        : parseApiError(e, `Couldn't ${isEdit ? "save the changes" : "save the style"}. Please try again.`));
    },
  });

  const unitOptionsInput = (value: string, onChange: (v: string) => void, placeholder: string) => (
    <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} />
  );

  const renderTrim = (t: TrimRow) => (
    <div key={t.key} className="p-3 rounded-xl border border-border bg-card space-y-2">
      <div className="flex items-start gap-2">
        <div className="w-44 shrink-0">
          <SearchableSelect clearable
            value={t.trim_type}
            onChange={(v) => updateTrim(t.key, { trim_type: v })}
            placeholder="Trim type"
            accent={INDIGO}
            options={trimTypeOptions.map((tt) => ({ value: tt, label: tt }))}
          />
        </div>
        <div className="flex-1 min-w-0">
          <SearchableSelect
            value={trimValue(t)}
            onChange={(v) => pickTrim(t.key, v)}
            placeholder={t.trim_type ? `Choose a ${t.trim_type.toLowerCase()} trim, or type a new one` : "Choose a trim, or type a new one"}
            accent={INDIGO}
            clearable={false}
            onCreate={(name) => createTrim(t, name)}
            createNoun="trim"
            options={trimOptions(t)}
          />
        </div>
        <RemoveRowButton onClick={() => removeTrim(t.key)} />
      </div>
      {!t.process_key && (
        <div className="flex items-center gap-2 text-xs">
          <span className="text-muted-foreground whitespace-nowrap">Used in process:</span>
          <div className="w-60">
            <SearchableSelect
              value=""
              onChange={(v) => updateTrim(t.key, { process_key: v })}
              placeholder="Pick the process"
              accent={INDIGO}
              options={processes.filter((pr) => pr.process_name.trim()).map((pr) => ({ value: pr.key, label: pr.process_name }))}
            />
          </div>
        </div>
      )}
      <div className="grid grid-cols-3 gap-2">
        <SearchableSelect
          value={t.style_part_id}
          onChange={(v) => updateTrim(t.key, { style_part_id: v })}
          placeholder="— Part (optional) —"
          accent={INDIGO}
          onCreate={createStylePart}
          createNoun="style part"
          options={[
            { value: "", label: "— Part (optional) —" },
            ...(styleParts.data ?? []).map((sp) => ({ value: sp.id, label: sp.name })),
          ]}
        />
        <SearchableSelect
          value={t.colour_id}
          onChange={(v) => updateTrim(t.key, { colour_id: v })}
          placeholder="— Trim Colour (optional) —"
          accent={INDIGO}
          onCreate={createColour}
          createNoun="colour"
          options={[
            { value: "", label: "— Trim Colour (optional) —" },
            ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name })),
          ]}
        />
        <SearchableSelect clearable
          value={t.lot_id}
          onChange={(v) => updateTrim(t.key, { lot_id: v })}
          placeholder="Link trim lot (optional)"
          accent={INDIGO}
          options={(trimLots.data ?? []).map((l) => ({ value: l.id, label: l.lot_number, meta: [l.trim_type, l.colour].filter(Boolean).join(" · ") || undefined }))}
        />
      </div>
      <div className="grid grid-cols-5 gap-2">
        <div className="flex gap-1">
          {trimHasSizes(t) ? (
            <Input value={trimPerPiece(t).text} readOnly title="Qty per piece, from the sizes below" className="bg-muted font-semibold" />
          ) : (
            <Input type="number" step="0.0001" value={t.quantity} onChange={(e) => updateTrim(t.key, { quantity: e.target.value })} placeholder="Qty/Pcs" />
          )}
          <button
            type="button"
            onClick={(e) => setFactorCalc({ key: t.key, anchor: e.currentTarget.getBoundingClientRect() })}
            disabled={trimHasSizes(t)}
            title="Calculate Qty/Pcs from a pack ratio"
            className="shrink-0 px-2 rounded-lg border border-border text-xs text-muted-foreground hover:text-foreground hover:border-foreground/40 transition-colors"
          >
            ƒ
          </button>
        </div>
        {unitOptionsInput(t.unit, (v) => updateTrim(t.key, { unit: v }), "Unit")}
        <SegControl options={TRIM_CATEGORIES} value={t.category} onChange={(v) => updateTrim(t.key, { category: v })} />
        <Input type="number" step="0.01" value={t.excess_pct} onChange={(e) => updateTrim(t.key, { excess_pct: e.target.value })} placeholder="Wastage %" />
      </div>
      {t.category === "Sizable" && sizeIds.length > 0 && (
        <div className="pt-1">
          <div className="flex flex-wrap items-center gap-3 mb-1.5">
            <p className="text-[11px] text-muted-foreground">
              Qty per piece for each size — when filled in, these replace the flat Qty above (which then shows them) and go into every Lot from this Style. A size left blank gets none.
            </p>
            <label className="ml-auto flex items-center gap-2 text-xs font-medium cursor-pointer select-none">
              <button type="button" role="switch" aria-checked={!!t.same_qty}
                onClick={() => updateTrim(t.key, t.same_qty
                  ? { same_qty: false, size_breakdown: Object.fromEntries(sizeIds.map((id) => [id, t.same_value ?? ""])) }
                  : { same_qty: true, same_value: t.same_value || Object.values(t.size_breakdown).find((v) => v) || "" })}
                className="relative w-8 h-[18px] rounded-full transition-colors" style={{ background: t.same_qty ? INDIGO : "hsl(var(--muted))" }}>
                <span className="absolute top-[2px] w-[14px] h-[14px] rounded-full bg-white transition-all" style={{ left: t.same_qty ? 16 : 2 }} />
              </button>
              Same for every size
            </label>
          </div>
          {t.same_qty ? (
            <div className="flex flex-wrap items-center gap-2">
              <input type="number" step="0.0001" autoFocus value={t.same_value ?? ""}
                onChange={(e) => updateTrim(t.key, { same_value: e.target.value })} placeholder="Qty each size"
                className="w-32 rounded border border-input bg-background px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-ring" />
              <span className="text-xs text-muted-foreground">
                for each of {sizeIds.map((id) => sizeById.get(id) ?? "—").join(", ")}
              </span>
            </div>
          ) : (
          <div className="flex gap-2 flex-wrap">
            {sizeIds.map((sId) => (
              <div key={sId} className="flex items-center gap-1.5">
                <span className="text-xs font-medium">{sizeById.get(sId) ?? "—"}</span>
                <input
                  type="number" step="0.0001"
                  value={t.size_breakdown[sId] ?? ""}
                  onChange={(e) => updateTrimSizeQty(t.key, sId, e.target.value)}
                  placeholder="Qty"
                  className="w-20 rounded border border-input bg-background px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
            ))}
          </div>
          )}
        </div>
      )}
    </div>
  );

  // The pick lists; one that fails to load would otherwise look empty.
  const refLists = [sizes, styleParts, brands, colours, yarnLots, yarnProducts, fabricLots, fabricProducts,
    trimLots, trimProducts, categories, vendors, products, packingProducts, processMasters, sizeCharts];
  const failedLists = refLists.filter((q) => q.isError);

  if (isEdit && styleQuery.isError) {
    // Never show a blank form for a style that didn't load: saving it would
    // replace the real style with nothing.
    const code = styleStatus(styleQuery.error);
    const missing = code === 404 || code === 422;
    return (
      <div className="p-8 space-y-3 max-w-xl">
        <h1 className="text-xl font-bold">{missing ? "Style not found" : code === 403 ? "No access" : "Couldn't load this style"}</h1>
        <p className="text-sm text-muted-foreground">
          {missing ? "It may have been removed, or the link is wrong."
            : code === 403 ? "You don't have permission to view styles."
            : parseApiError(styleQuery.error, "Something went wrong.")}
        </p>
        <div className="flex gap-2">
          {!missing && code !== 403 && (
            <button type="button" onClick={() => styleQuery.refetch()} className="px-4 py-2 rounded-lg border border-border text-sm font-medium hover:bg-muted">Try again</button>
          )}
          <button type="button" onClick={() => router.push("/production/styles")} className="px-4 py-2 rounded-lg border border-border text-sm font-medium hover:bg-muted">Back to styles</button>
        </div>
      </div>
    );
  }
  if (isEdit && (styleQuery.isLoading || !styleQuery.data)) {
    return <div className="p-8 text-sm text-muted-foreground">Loading style…</div>;
  }

  return (
    <div className="p-8 pb-32 space-y-8 max-w-5xl">
      {factorCalc && (
        <FactorCalcModal
          anchor={factorCalc.anchor}
          onApply={(qty) => updateTrim(factorCalc.key, { quantity: String(qty) })}
          onClose={() => setFactorCalc(null)}
        />
      )}
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
          PRODUCTION / STYLES / {isEdit ? "EDIT" : "NEW"}
        </p>
        <h1 className="text-2xl font-bold tracking-tight">{isEdit ? "Edit Style Master" : "New Style Master"}</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Define the complete production blueprint — variants, materials, workflow, and rates. A LOT created from this
          Style will snapshot this configuration; later edits will not retroactively change existing LOTs.
        </p>
      </div>

      {failedLists.length > 0 && (
        <div role="alert" className="flex items-center justify-between gap-4 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span>Some pick lists couldn&apos;t load, so their dropdowns may look empty.</span>
          <button type="button" onClick={() => failedLists.forEach((q) => q.refetch())}
            className="shrink-0 rounded-lg border border-amber-400 px-3 py-1 text-xs font-semibold hover:bg-amber-100">
            Try again
          </button>
        </div>
      )}

      <form onSubmit={(e) => { e.preventDefault(); setErr(null); mut.mutate(); }} className="space-y-6">
        {/* 1. Basic Information */}
        <Section n={1} title="Basic Information" subtitle="Style identity">
          <div className="grid grid-cols-2 gap-4">
            <Field label="Style Name" required hint="SKUs start with this name, e.g. IC-298-XL-White">
              <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. SK-203-50" required maxLength={300} />
            </Field>
            <Field label="Style Code" hint="Becomes the SKU of this style's product">
              <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="e.g. SK-203-50" maxLength={50} />
            </Field>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <Field label="Garment Type">
              <Input value={garmentType} onChange={(e) => setGarmentType(e.target.value)} placeholder="e.g. T-Shirt" maxLength={50} />
            </Field>
            <Field label="Product Category (optional)">
              <SearchableSelect
                value={gender}
                onChange={setGender}
                placeholder="— Not specified —"
                accent={INDIGO}
                options={[
                  { value: "", label: "— Not specified —" },
                  ...[...GENDER_OPTIONS, ...(gender && !GENDER_OPTIONS.includes(gender) ? [gender] : [])].map((g) => ({ value: g, label: g })),
                ]}
              />
            </Field>
            <Field label="Season">
              <Input value={season} onChange={(e) => setSeason(e.target.value)} placeholder="e.g. SS26" maxLength={50} />
            </Field>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <Field label="Brand (optional)">
              <SearchableSelect
                value={brandId}
                onChange={setBrandId}
                placeholder="— Not specified —"
                accent={INDIGO}
                onCreate={createBrand}
                createNoun="brand"
                options={[
                  { value: "", label: "— Not specified —" },
                  ...(brands.data ?? []).map((b) => ({ value: b.id, label: b.name })),
                ]}
              />
            </Field>
          </div>
          <Field label="Description">
            <Textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Additional details…" />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Final Output Unit" hint="The unit the finished, packed output is measured in for this style">
              <SegControl options={FINAL_OUTPUT_UNITS} value={finalOutputUnit} onChange={setFinalOutputUnit} />
            </Field>
            <Field label="Pieces per Box" hint="Used to show box counts alongside piece quantities in production">
              <Input type="number" min="1" step="1" value={piecesPerBox} onChange={(e) => setPiecesPerBox(e.target.value)} placeholder="e.g. 12" />
            </Field>
            <Field label="Fabric Source" hint="Purchased fabric skips the yarn process entirely">
              <SegControl options={["Made from yarn", "Purchased directly"]} value={fabricSource === "yarn" ? "Made from yarn" : "Purchased directly"} onChange={(v) => setFabricSource(v === "Made from yarn" ? "yarn" : "purchased")} />
            </Field>
            <Field label="Target Price (₹)" hint="Baseline selling price for this style — distinct from actual production cost">
              <Input type="number" step="0.01" value={targetPrice} onChange={(e) => setTargetPrice(e.target.value)} placeholder="0.00" />
            </Field>
          </div>
          <Field label="Link to Product" hint="Leave blank to auto-create a new sellable Product for this Style. Linking carries over GST/HSN from the Product master.">
            <SearchableSelect clearable
              value={productId}
              onChange={setProductId}
              placeholder="— Auto-create a new Product —"
              accent={INDIGO}
              // A style makes finished goods; keep a current link of another
              // type listed so it can be seen and cleared.
              options={(products.data ?? [])
                .filter((p) => p.product_type === "finished_good" || p.id === productId)
                .map((p) => ({ value: p.id, label: p.name, meta: p.code }))}
            />
            {isEdit && linkedProduct && productId && (
              <p className="text-[11px] text-muted-foreground mt-1.5">
                Linked product SKU: <span className="font-mono">{(products.data ?? []).find((p) => p.id === productId)?.code ?? linkedProduct.code ?? "—"}</span>
                {linkedProduct.gst_rate != null && <> · GST {linkedProduct.gst_rate}%</>}
              </p>
            )}
          </Field>
        </Section>

        {/* 2 & 3. Sizes / Colours / SKU */}
        <Section n={2} title="Sizes, Colours & SKU" subtitle="Applicable size chart and colour variants — Style + variant dimensions form the SKU">
          <Field label="Load from Size Chart" hint="Optional — adds a saved chart's sizes. Quantities per size are entered on each Production Lot.">
            <SearchableSelect
              value={loadChartId}
              onChange={loadSizeChart}
              placeholder="— None —"
              accent={INDIGO}
              options={(sizeCharts.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
            />
          </Field>
          <Field label="Applicable Sizes">
            <div className="flex gap-1.5 flex-wrap">
              {(sizes.data ?? []).map((s) => {
                const on = sizeIds.includes(s.id);
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => toggleSize(s.id)}
                    title={on ? `Remove ${s.name} from this style` : `Add ${s.name}`}
                    className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                      on
                        ? "bg-primary/10 text-primary border-primary/40"
                        : "bg-background border-border text-muted-foreground hover:border-foreground/30"
                    }`}
                  >
                    {s.name}
                    {on && <X className="h-3 w-3 opacity-70" aria-label="remove" />}
                  </button>
                );
              })}
            </div>
            {sizeIds.length > 0 && (
              <p className="mt-1.5 text-[11px] text-muted-foreground">
                {sizeIds.length} size{sizeIds.length === 1 ? "" : "s"} picked — click a size again to remove it, or{" "}
                <button type="button" onClick={() => setSizeIds([])} className="font-semibold underline hover:text-foreground">clear sizes</button>.
              </p>
            )}
            <div className="flex items-center gap-2 mt-2.5 p-2.5 rounded-lg border border-dashed border-border">
              <span className="text-[11px] text-muted-foreground whitespace-nowrap">Add size(s):</span>
              <Input
                value={rangeFrom}
                onChange={(e) => setRangeFrom(e.target.value)}
                placeholder="e.g. 75 or 0-3M"
                className="!py-1.5 w-28"
              />
              <span className="text-[11px] text-muted-foreground">to</span>
              <Input
                value={rangeTo}
                onChange={(e) => setRangeTo(e.target.value)}
                placeholder="To (optional)"
                className="!py-1.5 w-28"
              />
              <span className="text-[11px] text-muted-foreground">step</span>
              <Input
                value={rangeStep}
                onChange={(e) => setRangeStep(e.target.value)}
                placeholder="1"
                className="!py-1.5 w-16"
              />
              <button
                type="button"
                onClick={addSizeRange}
                disabled={!rangeFrom.trim() || addingSizes}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-dashed border-border text-muted-foreground hover:text-foreground hover:border-foreground/40 transition-colors disabled:opacity-50 whitespace-nowrap"
              >
                <Plus className="h-3.5 w-3.5" /> {addingSizes ? "Adding…" : "Add"}
              </button>
            </div>
            <p className="text-[11px] text-muted-foreground mt-1">
              Leave &ldquo;To&rdquo; blank to add exactly what you type in &ldquo;From&rdquo; as one size — numeric or text, e.g. &ldquo;0-3M&rdquo;, &ldquo;XL&rdquo;, &ldquo;Free Size&rdquo;. Fill in &ldquo;To&rdquo; for a numeric run instead, e.g. &ldquo;75&rdquo; to &ldquo;100&rdquo; step &ldquo;5&rdquo; → 75, 80, 85, 90, 95, 100.
            </p>
          </Field>
          <Field label="Applicable Colours">
            <div className="flex gap-1.5 flex-wrap">
              {(colours.data ?? []).map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => toggleColour(c.id)}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                    colourIds.includes(c.id)
                      ? "bg-primary/10 text-primary border-primary/40"
                      : "bg-background border-border text-muted-foreground hover:border-foreground/30"
                  }`}
                >
                  {c.hex_code && <span className="w-2.5 h-2.5 rounded-full border border-black/10" style={{ background: c.hex_code }} />}
                  {c.name}
                </button>
              ))}
              {createColour && (
                <div className="flex items-center gap-1.5">
                  <div className="w-48">
                    <Input
                      value={newColourName}
                      onChange={(e) => { setNewColourName(e.target.value); setNewColourError(""); }}
                      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addColour(); } }}
                      placeholder="New colour, e.g. Maroon"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={addColour}
                    disabled={!newColourName.trim() || addingColour}
                    className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold border border-dashed border-border text-muted-foreground hover:text-foreground disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" /> {addingColour ? "Adding…" : "Add"}
                  </button>
                </div>
              )}
            </div>
            {newColourError && <p className="mt-1 text-xs text-destructive">{newColourError}</p>}
          </Field>
          <Field
            label="Style Parts (optional)"
            hint="For garments made of multiple parts (e.g. Body, Collar, Folding) — each part can have its own colour, and for each size its weight per piece in grams (e.g. Body 0-6M = 50 g). Lots show the total weight each part needs. Leave empty for a single-piece style."
          >
            <div className="space-y-3">
              {partColours.map((p) => (
                <div key={p.key} className="p-3 rounded-xl border border-border bg-background space-y-2">
                  <div className="flex items-start gap-2">
                    <div className="flex-1">
                      <SearchableSelect
                        value={p.style_part_id}
                        onChange={(v) => updatePartColour(p.key, { style_part_id: v })}
                        placeholder="Select Style Part"
                        accent={INDIGO}
                        onCreate={createStylePart}
                        createNoun="style part"
                        options={(styleParts.data ?? []).map((sp) => ({ value: sp.id, label: sp.name }))}
                      />
                    </div>
                    <div className="flex-1">
                      <SearchableSelect
                        value={p.colour_id}
                        onChange={(v) => updatePartColour(p.key, { colour_id: v })}
                        placeholder="— Colour (optional) —"
                        accent={INDIGO}
                        onCreate={createColour}
                        createNoun="colour"
                        options={[
                          { value: "", label: "— Colour (optional) —" },
                          ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name })),
                        ]}
                      />
                    </div>
                    <RemoveRowButton onClick={() => removePartColour(p.key)} />
                  </div>
                  {sizeIds.length > 0 && (
                    <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(sizeIds.length, 6)}, minmax(0, 1fr))` }}>
                      {sizeIds.map((sId) => (
                        <div key={sId}>
                          <label className="block text-[10px] text-muted-foreground mb-0.5">
                            {(sizes.data ?? []).find((s) => s.id === sId)?.name ?? "—"} · g / piece
                          </label>
                          <Input
                            type="number" step="0.01" min="0" placeholder="g"
                            value={p.sizeQty[sId] ?? ""}
                            onChange={(e) => updatePartSizeQty(p.key, sId, e.target.value)}
                          />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
              <div>
                <AddRowButton onClick={addPartColour} label="Add Style Part" />
              </div>
            </div>
          </Field>
          {skuPreview.length > 0 && (
            <div className="rounded-xl border border-border overflow-hidden">
              <p className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground bg-muted/40">
                SKU Preview ({skuPreview.length})
              </p>
              <div className="max-h-40 overflow-y-auto divide-y divide-border">
                {skuPreview.map((row) => (
                  <div key={row.sku} className="flex items-center justify-between px-4 py-1.5 text-xs">
                    <span className="font-mono">{row.sku}</span>
                    <span className="text-muted-foreground">{row.colour ? `${row.colour} · ${row.size}` : row.size}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Section>

        <Section n={3} title="Pictures" subtitle="Product photos and the size chart for this style — shown on the style page">
          <StyleImages styleId={styleId} pending={pendingImages} onPendingChange={setPendingImages} />
        </Section>

        {/* 4. Yarn */}
        {fabricSource === "yarn" && (
        <Section n={4} title="Yarn Requirements" subtitle="The yarn blend that makes this style&apos;s fabric (e.g. 65% Cotton + 35% Polyester). When a lot is short of that fabric, Make from yarn plans the yarn by these percentages. Garment lots themselves use fabric, not yarn.">
          <div className="space-y-3">
            {yarns.map((y) => {
              const total = y.fabricKey ? yarnCompositionByFabric.get(y.fabricKey) : undefined;
              return (
              <div key={y.key} className="p-3 rounded-xl border border-border bg-background space-y-2">
                <div className="flex items-start gap-2">
                  <div className="grid grid-cols-4 gap-2 flex-1">
                    <div className={showYarnBatchPicker(y) ? "col-span-2" : "col-span-3"}>
                      <SearchableSelect
                        value={y.yarn_name}
                        onChange={(v) => selectYarn(y.key, v)}
                        placeholder="Search and choose a yarn"
                        accent={INDIGO}
                        disabled={yarnLots.isLoading}
                        options={[
                          ...(y.yarn_name && !(yarnProducts.data ?? []).some((p) => p.name === y.yarn_name)
                            ? [{ value: y.yarn_name, label: y.yarn_name }]
                            : []),
                          ...(yarnProducts.data ?? []).map((p) => {
                            const lots = linkedYarnLots(p.name);
                            return { value: p.name, label: p.name, meta: `${p.code ? `SKU ${p.code} · ` : ""}${lots.length ? `${lots.length} batch${lots.length === 1 ? "" : "es"}` : "no batch linked"}` };
                          }),
                        ]}
                      />
                      {y.lot_id && linkedYarnLots(y.yarn_name).length === 1 && (
                        <p className="mt-1 text-[11px] text-muted-foreground">Batch {linkedYarnLots(y.yarn_name)[0].lot_number} linked</p>
                      )}
                    </div>
                    {showYarnBatchPicker(y) && (
                      <SearchableSelect clearable
                        value={y.lot_id}
                        onChange={(v) => {
                          const lot = (yarnLots.data ?? []).find((l) => l.id === v);
                          updateYarn(y.key, { lot_id: v, counts: y.counts || lot?.yarn_count || "" });
                        }}
                        placeholder="Which batch? (optional)"
                        accent={INDIGO}
                        options={yarnBatchOptions(y).map((l) => ({ value: l.id, label: l.lot_number, meta: l.yarn_count ?? undefined }))}
                      />
                    )}
                    <div className="flex gap-2">
                      <Input type="number" step="0.0001" value={y.quantity} onChange={(e) => updateYarn(y.key, { quantity: e.target.value })} placeholder="Qty" />
                      {unitOptionsInput(y.unit, (v) => updateYarn(y.key, { unit: v }), "Unit")}
                    </div>
                  </div>
                  <RemoveRowButton onClick={() => removeYarn(y.key)} />
                </div>
                <div className="grid grid-cols-4 gap-2">
                  <SearchableSelect
                    value={y.fabricKey}
                    onChange={(v) => updateYarn(y.key, { fabricKey: v })}
                    placeholder="— Composes which fabric? (optional) —"
                    accent={INDIGO}
                    options={[
                      { value: "", label: "— Not assigned to a fabric —" },
                      ...fabrics.filter((f) => f.fabric_name.trim()).map((f) => ({ value: f.key, label: f.fabric_name })),
                    ]}
                  />
                  <SearchableSelect
                    value={y.colour_id}
                    onChange={(v) => updateYarn(y.key, { colour_id: v })}
                    placeholder="— Colour (optional) —"
                    accent={INDIGO}
                    onCreate={createColour}
                    createNoun="colour"
                    options={[
                      { value: "", label: "— Colour (optional) —" },
                      ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name })),
                    ]}
                  />
                  <Input value={y.counts} onChange={(e) => updateYarn(y.key, { counts: e.target.value })} placeholder="Counts, e.g. 30S" maxLength={20} />
                  <Input type="number" step="0.01" value={y.consumption_pct} onChange={(e) => updateYarn(y.key, { consumption_pct: e.target.value })} placeholder="Consumption %" />
                </div>
                {y.fabricKey && total !== undefined && (
                  <p className={`text-[11px] font-medium ${Math.abs(total - 100) < 1 ? "text-emerald-600" : "text-amber-600"}`}>
                    This fabric&apos;s yarn composition totals {total}% {Math.abs(total - 100) < 1 ? "✓" : "— must total 100%"}
                  </p>
                )}
              </div>
              );
            })}
            <AddRowButton onClick={addYarn} label="Add Yarn" />
          </div>
        </Section>
        )}

        {/* 5. Fabric */}
        <Section n={fabricSource === "yarn" ? 5 : 4} title="Fabric Requirements" subtitle={fabricSource === "yarn" ? "References the Fabric Master — consumption, unit, excess % per style" : "Fabric is purchased directly (no yarn process) — link the purchased fabric lot, consumption and excess % per style"}>
          <div className="space-y-3">
            {fabrics.map((f) => {
              const lotOptions = fabricLotOptions(f);
              // Fabric made from yarn is picked by code only; a lot is for purchased fabric (or one already saved).
              const showLot = (f.source_type || fabricSource) === "purchased" || !!f.lot_id;
              return (
              <div key={f.key} className="p-3 rounded-xl border border-border bg-background space-y-2">
                <div className="flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <SearchableSelect
                      value={fabricPick(f)}
                      onChange={(v) => selectFabric(f.key, v)}
                      placeholder="Search fabric by SKU or name"
                      accent={INDIGO}
                      disabled={fabricLots.isLoading}
                      options={[
                        ...(f.fabric_name && fabricPick(f) === f.fabric_name
                          ? [{ value: f.fabric_name, label: f.fabric_name, meta: "not linked to a fabric SKU" }]
                          : []),
                        ...(fabricProducts.data ?? []).map((p) => ({ value: p.id, label: `${p.code} — ${p.name}` })),
                      ]}
                    />
                  </div>
                  <RemoveRowButton onClick={() => removeFabric(f.key)} />
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <SearchableSelect
                    value={f.style_part_id}
                    onChange={(v) => updateFabric(f.key, { style_part_id: v })}
                    placeholder="— Part / Body Part (optional) —"
                    accent={INDIGO}
                    onCreate={createStylePart}
                    createNoun="style part"
                    options={[
                      { value: "", label: "— Part / Body Part (optional) —" },
                      ...(styleParts.data ?? []).map((sp) => ({ value: sp.id, label: sp.name })),
                    ]}
                  />
                  <SearchableSelect
                    value={f.colour_id}
                    onChange={(v) => updateFabric(f.key, { colour_id: v })}
                    placeholder="— Fabric Colour (optional) —"
                    accent={INDIGO}
                    onCreate={createColour}
                    createNoun="colour"
                    options={[
                      { value: "", label: "— Fabric Colour (optional) —" },
                      ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name })),
                    ]}
                  />
                  <SearchableSelect
                    value={f.source_type}
                    onChange={(v) => updateFabric(f.key, { source_type: v })}
                    placeholder="Source: inherit from Style"
                    accent={INDIGO}
                    options={[
                      { value: "", label: "Source: inherit from Style" },
                      { value: "yarn", label: "From Yarn" },
                      { value: "purchased", label: "Purchased" },
                    ]}
                  />
                </div>
                <div className={`grid gap-2 ${showLot ? "grid-cols-5" : "grid-cols-4"}`}>
                  {showLot && (
                  <SearchableSelect
                    value={f.lot_id}
                    onChange={(v) => updateFabric(f.key, { lot_id: v })}
                    placeholder={!f.fabric_name ? "Pick fabric first" : lotOptions.length ? "Fabric lot" : "No linked lots"}
                    accent={INDIGO}
                    disabled={lotOptions.length === 0}
                    options={lotOptions.length ? [{ value: "", label: "— No lot —" }, ...lotOptions] : []}
                  />
                  )}
                  <Input type="number" step="0.0001" value={f.consumption} onChange={(e) => updateFabric(f.key, { consumption: e.target.value })} placeholder="Consumption" />
                  <SearchableSelect
                    value={f.unit}
                    onChange={(v) => updateFabric(f.key, { unit: v })}
                    placeholder="Unit"
                    accent={INDIGO}
                    options={[
                      ...FABRIC_UNITS,
                      ...(f.unit && !FABRIC_UNITS.some((u) => u.value === f.unit) ? [{ value: f.unit, label: f.unit }] : []),
                    ]}
                  />
                  <Input type="number" step="0.01" value={f.excess_pct} onChange={(e) => updateFabric(f.key, { excess_pct: e.target.value })} placeholder="Wastage %" />
                  <Input type="number" step="0.01" value={f.gsm} onChange={(e) => updateFabric(f.key, { gsm: e.target.value })} placeholder="GSM" />
                </div>
                <div className="grid grid-cols-4 gap-2">
                  <Input type="number" step="0.01" value={f.dyeing_rate} onChange={(e) => updateFabric(f.key, { dyeing_rate: e.target.value })} placeholder="Dyeing Rate (₹/kg)" />
                  <Input type="number" step="0.01" value={f.printing_rate} onChange={(e) => updateFabric(f.key, { printing_rate: e.target.value })} placeholder="Printing Rate (₹/kg)" />
                  <Input type="number" step="0.01" value={f.knit_dia} onChange={(e) => updateFabric(f.key, { knit_dia: e.target.value })} placeholder="Knit Dia" />
                  <Input type="number" step="0.01" value={f.finish_dia} onChange={(e) => updateFabric(f.key, { finish_dia: e.target.value })} placeholder="Finish Dia" />
                </div>
                {f.fabric_name && lotOptions.length === 0 && (
                  <p className="text-[11px] text-muted-foreground">
                    No lots are linked to this fabric yet. Choose this fabric as the Product when you add a fabric lot.
                  </p>
                )}
                {sizeIds.length > 0 && (
                  <div className="pt-1">
                    <p className="text-[11px] text-muted-foreground mb-1.5">
                      Consumption per size — overrides the flat Consumption above when filled in.
                    </p>
                    <div className="flex gap-2 flex-wrap">
                      {sizeIds.map((sId) => (
                        <div key={sId} className="flex items-center gap-1.5">
                          <span className="text-xs font-medium">{sizeById.get(sId) ?? "—"}</span>
                          <input
                            type="number" step="0.0001"
                            value={f.size_breakdown[sId] ?? ""}
                            onChange={(e) => updateFabricSizeQty(f.key, sId, e.target.value)}
                            placeholder="Qty"
                            className="w-20 rounded border border-input bg-background px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              );
            })}
            <AddRowButton onClick={addFabric} label="Add Fabric" />
          </div>
        </Section>

        {/* 6 & 7. Production Workflow / Process Configuration */}
        <Section n={fabricSource === "yarn" ? 6 : 5} title="Production Workflow" subtitle="Configurable process list — add, remove, and reorder processes; each has its own tolerance %, units, conversion, and rate band">
          <div className="space-y-4">
            {processes.map((p, idx) => (
              <div key={p.key} className="rounded-xl border border-border bg-background overflow-hidden">
                <div className="flex items-center gap-2 px-3 py-2 bg-muted/30 border-b border-border">
                  <GripVertical className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                  <span className="text-xs font-mono text-muted-foreground w-5">{idx + 1}</span>
                  <div className="flex-1 min-w-0">
                    <SearchableSelect
                      value={p.process_master_id ? `m:${p.process_master_id}` : p.process_name ? `c:${p.process_name}` : ""}
                      onChange={(v) => pickProcess(p.key, v)}
                      placeholder="Choose a process, or type a new one"
                      accent={INDIGO}
                      clearable={false}
                      onCreate={(name) => createProcess(p.key, name)}
                      createNoun="process"
                      options={[
                        ...(processMasters.data ?? []).map((m) => ({ value: `m:${m.id}`, label: m.name })),
                        ...(!p.process_master_id && p.process_name ? [{ value: `c:${p.process_name}`, label: p.process_name, meta: "this style only" }] : []),
                      ]}
                    />
                  </div>
                  {!p.is_enabled && (
                    <span className="flex items-center gap-1.5 text-[11px] px-2 py-1 rounded-lg bg-muted text-muted-foreground whitespace-nowrap">
                      Skipped in lots
                      <button type="button" onClick={() => updateProcess(p.key, { is_enabled: true })} className="underline font-semibold">Turn on</button>
                    </span>
                  )}
                  <button type="button" onClick={() => moveProcess(p.key, -1)} disabled={idx === 0} className="p-1 rounded hover:bg-muted disabled:opacity-30 text-muted-foreground text-xs">↑</button>
                  <button type="button" onClick={() => moveProcess(p.key, 1)} disabled={idx === processes.length - 1} className="p-1 rounded hover:bg-muted disabled:opacity-30 text-muted-foreground text-xs">↓</button>
                  <RemoveRowButton onClick={() => removeProcess(p.key)} />
                </div>
                <div className="p-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <Field label="Applies to Part (optional)" hint="Leave blank if this process applies to the whole style — e.g. a collar may skip a process the front goes through">
                      <SearchableSelect
                        value={p.style_part_id}
                        onChange={(v) => updateProcess(p.key, { style_part_id: v })}
                        placeholder="— Whole style —"
                        accent={INDIGO}
                        onCreate={createStylePart}
                        createNoun="style part"
                        options={[
                          { value: "", label: "— Whole style —" },
                          ...(styleParts.data ?? []).map((sp) => ({ value: sp.id, label: sp.name })),
                        ]}
                      />
                    </Field>
                  </div>
                  <div className="grid grid-cols-4 gap-2">
                    <Field label="Tolerance %">
                      <Input type="number" step="0.01" value={p.tolerance_pct} onChange={(e) => updateProcess(p.key, { tolerance_pct: e.target.value })} placeholder="0" />
                    </Field>
                    <Field label="Input Unit">
                      <Input value={p.input_unit} onChange={(e) => updateProcess(p.key, { input_unit: e.target.value })} placeholder="e.g. Kg" />
                    </Field>
                    <Field label="Output Unit">
                      <Input value={p.output_unit} onChange={(e) => updateProcess(p.key, { output_unit: e.target.value })} placeholder="e.g. Pieces" />
                    </Field>
                    <Field label="Conversion Rule">
                      <Input value={p.conversion_rule} onChange={(e) => updateProcess(p.key, { conversion_rule: e.target.value })} placeholder="e.g. 12 Pcs = 1 Dozen" />
                    </Field>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <Field label="Min Rate (₹)">
                      <Input type="number" step="0.01" value={p.min_rate} onChange={(e) => updateProcess(p.key, { min_rate: e.target.value })} placeholder="0.00" />
                    </Field>
                    <Field label="Max Rate (₹)">
                      <Input type="number" step="0.01" value={p.max_rate} onChange={(e) => updateProcess(p.key, { max_rate: e.target.value })} placeholder="0.00" />
                    </Field>
                    <Field label="Planned Rate (₹)">
                      <Input type="number" step="0.01" value={p.planned_rate} onChange={(e) => updateProcess(p.key, { planned_rate: e.target.value })} placeholder="0.00" />
                    </Field>
                  </div>
                  <div>
                    <p className="text-xs font-medium text-foreground mb-1.5">Sub-processes</p>
                    <div className="space-y-1.5">
                      {p.sub_processes.map((sp) => (
                        <div key={sp.key} className="grid grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))_auto] items-center gap-2">
                          <Input value={sp.name} onChange={(e) => updateSubProcess(p.key, sp.key, { name: e.target.value })} placeholder="Sub-process name, e.g. Power Table" className="!py-1.5" />
                          <Input type="number" step="0.01" value={sp.min_rate} onChange={(e) => updateSubProcess(p.key, sp.key, { min_rate: e.target.value })} placeholder="Min ₹" className="!py-1.5" />
                          <Input type="number" step="0.01" value={sp.max_rate} onChange={(e) => updateSubProcess(p.key, sp.key, { max_rate: e.target.value })} placeholder="Max ₹" className="!py-1.5" />
                          <Input type="number" step="0.01" value={sp.planned_rate} onChange={(e) => updateSubProcess(p.key, sp.key, { planned_rate: e.target.value })} placeholder="Planned ₹" className="!py-1.5" />
                          <RemoveRowButton onClick={() => removeSubProcess(p.key, sp.key)} />
                        </div>
                      ))}
                      <AddRowButton onClick={() => addSubProcess(p.key)} label="Add Sub-process" />
                    </div>
                  </div>
                  <div>
                    <p className="text-xs font-medium text-foreground mb-1.5">Trims used in this process</p>
                    <div className="space-y-2">
                      {trims.filter((t) => t.process_key === p.key).map((t) => renderTrim(t))}
                      <AddRowButton onClick={() => addTrim(p.key)} label="Add Trim (e.g. Elastic)" />
                    </div>
                  </div>
                </div>
              </div>
            ))}
            <div className="flex items-center justify-between">
              <AddRowButton onClick={addProcess} label="Add Process" />
              {processes.length > 0 && (
                <p className="text-xs font-medium text-muted-foreground">
                  Total Tolerance: <span className="text-foreground">{totalTolerancePct}%</span>
                </p>
              )}
            </div>
          </div>
        </Section>

        {trims.some((t) => !t.process_key) && (
          <Section n={fabricSource === "yarn" ? 7 : 6} title="Trims without a process" subtitle="Trims are planned per process — pick the process each of these is used in so it shows on that stage of every lot">
            <div className="space-y-2">
              {trims.filter((t) => !t.process_key).map((t) => renderTrim(t))}
            </div>
          </Section>
        )}

        {/* 9. Packing Material Planning */}
        <Section n={fabricSource === "yarn" ? 8 : 7} title="Packing Material Planning" subtitle="Required packing materials and the per-piece quantity needed — the total required for a Production Lot is computed automatically from the Lot's planned quantity">
          <div className="space-y-3">
            {packingMaterials.map((p) => (
              <div key={p.key} className="p-3 rounded-xl border border-border bg-background space-y-2">
                <div className="flex items-start gap-2">
                  <div className="flex-1">
                    <SearchableSelect
                      value={p.product_id}
                      onChange={(v) => {
                        const picked = (packingProducts.data ?? []).find((pp) => pp.id === v);
                        updatePacking(p.key, { product_id: v, material_name: picked?.name ?? p.material_name });
                      }}
                      placeholder="Select packing material"
                      accent={INDIGO}
                      options={(packingProducts.data ?? []).map((pp) => ({ value: pp.id, label: pp.name, meta: pp.code }))}
                    />
                  </div>
                  <SegControl options={TRIM_CATEGORIES} value={p.category} onChange={(v) => updatePacking(p.key, { category: v })} />
                  <RemoveRowButton onClick={() => removePacking(p.key)} />
                </div>
                {p.category === "Sizable" && (
                  sizeIds.length === 0 ? (
                    <p className="text-xs text-muted-foreground">Choose the style&rsquo;s sizes first, then pick the material for each size.</p>
                  ) : (
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                      {sizeIds.map((sId) => (
                        <div key={sId} className="text-xs font-medium">{sizeById.get(sId) ?? "Size"}
                          <div className="mt-1"><SearchableSelect
                            value={p.size_materials[sId] ?? p.product_id}
                            onChange={(v) => updatePacking(p.key, { size_materials: { ...p.size_materials, [sId]: v } })}
                            placeholder="Material for this size"
                            accent={INDIGO}
                            options={(packingProducts.data ?? []).map((pp) => ({ value: pp.id, label: pp.name, meta: pp.code }))}
                          /></div>
                        </div>
                      ))}
                    </div>
                  )
                )}
                <div className="grid grid-cols-4 gap-2">
                  <Input type="number" step="0.0001" value={p.quantity} onChange={(e) => updatePacking(p.key, { quantity: e.target.value })} placeholder="Per Piece Qty" />
                  {unitOptionsInput(p.unit, (v) => updatePacking(p.key, { unit: v }), "Unit")}
                  <Input type="number" step="0.01" value={p.excess_pct} onChange={(e) => updatePacking(p.key, { excess_pct: e.target.value })} placeholder="Excess %" />
                  <Input value={p.consumption_stage} onChange={(e) => updatePacking(p.key, { consumption_stage: e.target.value })} placeholder="Stage, e.g. After Ironing" />
                </div>
              </div>
            ))}
            <AddRowButton onClick={addPacking} label="Add Packing Material" />
          </div>
        </Section>

        {/* 10. Additional Costs & Agent Commission */}
        <Section n={fabricSource === "yarn" ? 9 : 8} title="Additional Costs & Agent Commission" subtitle="Named cost components outside Fabric/Cutting/Making/Trims — flows into every LOT created from this Style">
          <div className="space-y-3">
            {additionalCosts.map((a) => (
              <div key={a.key} className="p-3 rounded-xl border border-border bg-background space-y-2">
                <div className="flex items-start gap-2">
                  <SegControl
                    options={["Additional", "Agent Commission"]}
                    value={a.cost_type === "agent_commission" ? "Agent Commission" : "Additional"}
                    onChange={(v) => updateAdditionalCost(a.key, {
                      cost_type: v === "Agent Commission" ? "agent_commission" : "additional",
                      // Agents are usually paid after 1% TDS; change it if not.
                      ...(v === "Agent Commission" && !a.tds_pct ? { tds_pct: "1" } : {}),
                    })}
                  />
                  <Input value={a.description} onChange={(e) => updateAdditionalCost(a.key, { description: e.target.value })} placeholder="Description, e.g. Freight / Agent commission for Order #123" className="flex-1" />
                  <RemoveRowButton onClick={() => removeAdditionalCost(a.key)} />
                </div>
                <CostBasisPicker value={asBasis(a.basis)} accent={INDIGO}
                  onChange={(b) => updateAdditionalCost(a.key, { basis: b })} />
                <div className="grid grid-cols-3 gap-2">
                  <Input type="number" step="0.01" min="0" max={asBasis(a.basis) === "percent" ? 100 : undefined} value={a.amount}
                    onChange={(e) => updateAdditionalCost(a.key, { amount: e.target.value })} placeholder={rateLabel(asBasis(a.basis))} />
                  <div className="flex items-center gap-2">
                    <Input type="number" step="0.01" min="0" max="100" value={a.tds_pct} className="w-24"
                      onChange={(e) => updateAdditionalCost(a.key, { tds_pct: e.target.value })} placeholder="TDS %" />
                    <span className="text-[11px] text-muted-foreground">TDS % held back when paying</span>
                  </div>
                  <p className="self-center text-[11px] text-muted-foreground">
                    {basisPreview(asBasis(a.basis), a.amount, null, targetPrice ? Number(targetPrice) : null)}
                  </p>
                  {a.cost_type === "agent_commission" && (
                    <SearchableSelect clearable
                      value={a.party_vendor_id}
                      onChange={(v) => updateAdditionalCost(a.key, { party_vendor_id: v })}
                      placeholder="Select Agent"
                      accent={INDIGO}
                      options={agentVendors.map((v) => ({ value: v.id, label: v.name }))}
                    />
                  )}
                </div>
              </div>
            ))}
            <AddRowButton onClick={addAdditionalCost} label="Add Cost" />
          </div>
        </Section>

      </form>

      {/* Sticky review / save bar */}
      <div className="fixed bottom-0 left-0 right-0 lg:left-64 bg-card border-t border-border px-8 py-4 flex items-center justify-between gap-4 z-40">
        {/* Save is pressed here, so its error shows here too — the form's
            end may be far off screen. */}
        {err ? (
          <p role="alert" className="text-sm font-medium text-[#1D0DB0] min-w-0">{err}</p>
        ) : (
        <p className="text-xs text-muted-foreground">
          {sizeIds.length} size{sizeIds.length !== 1 ? "s" : ""} · {colourIds.length} colour{colourIds.length !== 1 ? "s" : ""} ·{" "}
          {processes.filter((p) => p.process_name.trim()).length} process{processes.filter((p) => p.process_name.trim()).length !== 1 ? "es" : ""} ·{" "}
          {trims.filter((t) => t.trim_name.trim()).length} trim{trims.filter((t) => t.trim_name.trim()).length !== 1 ? "s" : ""}
        </p>
        )}
        <div className="flex gap-3">
          <button type="button" onClick={() => router.back()} className="px-4 py-2 rounded-lg border border-border text-sm font-medium hover:bg-muted transition-colors">
            Cancel
          </button>
          <button
            type="button"
            disabled={!name.trim() || mut.isPending}
            onClick={() => { setErr(null); mut.mutate(); }}
            className="px-5 py-2 rounded-lg text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50 transition-all"
            style={{ background: INDIGO }}
          >
            {mut.isPending ? "Saving…" : isEdit ? "Save Changes" : "Save Style"}
          </button>
        </div>
      </div>
    </div>
  );
}
