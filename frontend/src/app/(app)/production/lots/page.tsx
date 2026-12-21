"use client";
import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalPortal } from "@/components/shared/modal-portal";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { CostBasisPicker, basisPreview, type CostBasis } from "@/components/production/cost-basis";
import { useCreateMaster } from "@/lib/use-create-master";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";
import { LotSizePlan, PastMistakesNotice, sizeRowsPayload, sizeRowsTotal, type LotSizeRow } from "@/components/production/lot-plan-fields";
import { styleLabel } from "@/lib/style-label";

const INDIGO = "#0049A7";

type Lot = Record<string, unknown> & {
  id: string;
  lot_number: string;
  style_name: string | null;
  style_code?: string | null;
  order_ref: string | null;
  planned_qty: number;
  actual_qty: number;
  delivery_date: string | null;
  season: string | null;
  status: string;
};

const STATUS_TABS = [
  { label: "All", value: "all" },
  { label: "Cutting", value: "cutting" },
  { label: "Checking", value: "checking" },
  { label: "Packing", value: "packing" },
  { label: "Completed", value: "completed" },
  { label: "Cancelled", value: "cancelled" },
];

const STATUS_HEX: Record<string, string> = {
  cutting: "#8174F5", checking: "#A096F7", packing: "#0F78FF",
  completed: "#0F78FF", cancelled: "#1D0DB0",
};

function StatusDot({ status }: { status: string }) {
  const color = STATUS_HEX[status] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

const columns: Column<Lot>[] = [
  { key: "lot_number", header: "Lot No.", sortable: true },
  { key: "style_name", header: "Style", sortable: true, render: (r) => styleLabel(r.style_name as string | null, r.style_code as string | null) },
  { key: "order_ref", header: "Order Ref", sortable: true },
  { key: "planned_qty", header: "Planned", sortable: true },
  { key: "actual_qty", header: "Actual", sortable: true },
  { key: "delivery_date", header: "Delivery Date", sortable: true,
    render: (r) => (r.delivery_date ? new Date(`${r.delivery_date}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—") },
  { key: "season", header: "Season", sortable: true },
  {
    key: "status",
    header: "Status",
    sortable: true,
    render: (row) => <StatusDot status={row.status} />,
  },
];

/** Every lot of the status: the API pages its list, so keep asking until all are in. */
async function fetchAllLots(status: string): Promise<Lot[]> {
  const rows: Lot[] = [];
  for (let page = 1; page <= 100; page++) {
    const res = await api.get("/production/lots", { params: { page, page_size: 200, ...(status !== "all" ? { status } : {}) } });
    rows.push(...((res.data.data ?? []) as Lot[]));
    const total = res.data.meta?.total ?? rows.length;
    if (rows.length >= total || (res.data.data ?? []).length === 0) break;
  }
  return rows;
}

interface LotPlan { soId: string; productId: string }

function AddLotModal({ onClose, plan }: { onClose: () => void; plan?: LotPlan | null }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [styleId, setStyleId] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [orderRef, setOrderRef] = useState("");
  const [plannedQty, setPlannedQty] = useState("0");
  const [colourId, setColourId] = useState("");
  const [plannedWeightKg, setPlannedWeightKg] = useState("");
  const [deliveryDate, setDeliveryDate] = useState("");
  const [season, setSeason] = useState("");
  const [notes, setNotes] = useState("");
  const [piecesPerBox, setPiecesPerBox] = useState("");
  const [costs, setCosts] = useState<{ key: number; cost_type: "additional" | "agent_commission"; description: string; basis: CostBasis; rate: string; tds_pct: string; party_vendor_id: string }[]>([]);
  const [sizeRows, setSizeRows] = useState<LotSizeRow[]>([]);
  const [error, setError] = useState("");

  // "Plan production" on an order form: the order form, its customer, due
  // date and buyer PO, the product's style and the short pieces by size.
  const { data: planOrder } = useQuery({
    queryKey: ["lot-plan-order", plan?.soId],
    queryFn: async () => (await api.get(`/sales/orders/${plan!.soId}`)).data.data as {
      id: string; order_number: string; customer_po_number: string | null; customer_id: string; customer_name: string | null; expected_delivery: string | null;
    },
    enabled: !!plan,
  });
  const { data: planShort } = useQuery({
    queryKey: ["lot-plan-shortage", plan?.soId],
    queryFn: async () => (await api.get(`/sales/orders/${plan!.soId}/shortage`)).data.data as {
      products: { product_id: string; short: string; style_id: string | null; style_name: string | null; sizes: { size_id: string; short: string }[] }[];
    },
    enabled: !!plan,
  });
  const planProduct = planShort?.products.find((p) => p.product_id === plan?.productId);
  const [planApplied, setPlanApplied] = useState(false);
  useEffect(() => {
    if (!plan || planApplied || !planOrder || !planShort) return;
    setPlanApplied(true);
    setCustomerId(planOrder.customer_id);
    setOrderRef(planOrder.customer_po_number || planOrder.order_number);
    if (planOrder.expected_delivery) setDeliveryDate(planOrder.expected_delivery);
    if (!planProduct) return;
    if (planProduct.style_id) setStyleId(planProduct.style_id);
    setPlannedQty(String(Math.ceil(Number(planProduct.short))));
    setSizeRows(planProduct.sizes.map((x) => ({ size_id: x.size_id, qty: String(Math.ceil(Number(x.short))) })));
  }, [plan, planApplied, planOrder, planShort, planProduct]);

  const { data: styles } = useQuery({
    queryKey: ["styles-list"],
    queryFn: async () => (await api.get("/production/styles")).data.data ?? [],
  });
  // A planned lot takes the style's pieces per box, as picking the style does.
  useEffect(() => {
    if (!plan || !styleId || piecesPerBox) return;
    const st = (styles ?? []).find((x: { id: string; pieces_per_box?: number | null }) => x.id === styleId);
    if (st?.pieces_per_box) setPiecesPerBox(String(st.pieces_per_box));
  }, [plan, styleId, styles, piecesPerBox]);
  const styleTargetPrice = (() => {
    const st = (styles ?? []).find((x: { id: string; target_price?: string | number | null }) => x.id === styleId);
    return st?.target_price != null ? Number(st.target_price) || null : null;
  })();
  const { data: agentVendors } = useQuery({
    queryKey: ["vendors", "agent"],
    queryFn: async () => (await api.get("/purchase/vendors", { params: { vendor_type: "agent", page_size: 200 } })).data.data as { id: string; name: string }[],
  });
  const { data: customers } = useQuery({
    queryKey: ["customers-list"],
    queryFn: async () => (await api.get("/sales/customers?page_size=200")).data.data ?? [],
  });
  const createColour = useCreateMaster("colour");
  const { data: colours } = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string; hex_code: string | null }[],
  });

  const mut = useMutation({
    mutationFn: () =>
      api.post("/production/lots", {
        style_id: styleId || null,
        customer_id: customerId || null,
        sales_order_id: plan?.soId || null,
        order_ref: orderRef || null,
        planned_qty: sizeRowsTotal(sizeRows) || parseInt(plannedQty) || 0,
        colour_id: colourId || null,
        planned_weight_kg: plannedWeightKg ? Number(plannedWeightKg) : undefined,
        delivery_date: deliveryDate || null,
        season: season || null,
        notes: notes || null,
        pieces_per_box: piecesPerBox ? parseInt(piecesPerBox) : undefined,
        sizes: sizeRowsPayload(sizeRows),
        additional_costs: costs.filter((c) => c.description.trim()).map((c) => ({
          cost_type: c.cost_type, description: c.description.trim(),
          basis: c.basis, rate: c.rate ? Number(c.rate) : undefined,
          tds_pct: c.tds_pct ? Number(c.tds_pct) : undefined,
          party_vendor_id: c.cost_type === "agent_commission" && c.party_vendor_id ? c.party_vendor_id : undefined,
        })),
      }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["production-lots"] });
      const id = res.data?.data?.id;
      if (plan && id) { router.push(`/production/lots/${id}`); return; }
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Couldn't create the production lot")),
  });
  useEffect(() => {
    // Escape closes the form, unless a dropdown is open (Escape closes that first).
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("div.fixed.z-\\[10000\\]")) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <ModalPortal>
    <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
      <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-lg max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">New Production Lot</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <form
          className="p-5 space-y-3"
          onSubmit={(e) => { e.preventDefault(); setError(""); mut.mutate(); }}
        >
          {plan && (
            <div role="status" className="rounded-lg border border-[#0049A7]/30 bg-[#0049A7]/5 px-3 py-2 text-xs">
              {!planOrder || !planShort ? "Loading the order form…"
                : planProduct ? <>For order form <strong>{planOrder.customer_po_number || planOrder.order_number}</strong>
                    {planOrder.customer_name ? ` (${planOrder.customer_name})` : ""}: {Number(planProduct.short)} pcs short
                    {planProduct.style_name ? ` of ${planProduct.style_name}` : ""}. Change anything before saving.
                    {!planProduct.style_id && " This product has no style yet: pick one."}</>
                : <>Order form <strong>{planOrder.customer_po_number || planOrder.order_number}</strong> is no longer short of this product. The lot will still be linked to it.</>}
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Style</label>
              <div className="mt-1">
                <SearchableSelect
                  value={styleId}
                  onChange={(v) => {
                    setStyleId(v);
                    const st = (styles ?? []).find((x: { id: string; pieces_per_box?: number | null }) => x.id === v);
                    if (st?.pieces_per_box) setPiecesPerBox(String(st.pieces_per_box));
                  }}
                  placeholder="None"
                  accent={INDIGO}
                  options={[
                    { value: "", label: "None" },
                    // Inactive styles aren't offered for new lots.
                    ...(styles ?? []).filter((s: { id: string; is_active?: boolean }) => s.is_active !== false || s.id === styleId).map((s: { id: string; name: string; code?: string }) => ({
                      value: s.id,
                      label: s.name,
                      meta: s.code,
                    })),
                  ]}
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Customer</label>
              <div className="mt-1">
                <SearchableSelect
                  value={customerId}
                  onChange={setCustomerId}
                  placeholder="None"
                  accent={INDIGO}
                  options={[
                    { value: "", label: "None" },
                    ...(customers ?? []).map((c: { id: string; legal_name: string }) => ({
                      value: c.id,
                      label: c.legal_name,
                    })),
                    // The planned order form's customer, even past the first 200.
                    ...(planOrder && !(customers ?? []).some((c: { id: string }) => c.id === planOrder.customer_id)
                      ? [{ value: planOrder.customer_id, label: planOrder.customer_name ?? "Order form's customer" }] : []),
                  ]}
                />
              </div>
            </div>
          </div>
          <PastMistakesNotice styleId={styleId} />
          <div>
            <label className="text-xs font-medium text-muted-foreground">Order Reference</label>
            <input value={orderRef} maxLength={100} onChange={(e) => setOrderRef(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="PO number or order ref" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Colour (optional)</label>
              <div className="mt-1">
                <SearchableSelect
                  value={colourId}
                  onChange={setColourId}
                  placeholder="— No colour —"
                  accent={INDIGO}
                  onCreate={createColour}
                  createNoun="colour"
                  options={[
                    { value: "", label: "— No colour —" },
                    ...(colours ?? []).map((c) => ({ value: c.id, label: c.name })),
                  ]}
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Planned Weight (kg, optional)</label>
              <input type="number" step="0.001" min="0" value={plannedWeightKg} onChange={(e) => setPlannedWeightKg(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                placeholder="e.g. 500" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Delivery Date</label>
              <DatePicker value={deliveryDate} onChange={(v) => setDeliveryDate(v)} />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Pieces per Box (optional)</label>
              <input type="number" min="1" value={piecesPerBox} onChange={(e) => setPiecesPerBox(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                placeholder="e.g. 12 — from the Style" />
            </div>
          </div>
          <LotSizePlan
            styleId={styleId}
            keepRowsForStyle={plan ? planProduct?.style_id ?? undefined : undefined}
            rows={sizeRows}
            onRowsChange={setSizeRows}
            plannedQty={plannedQty}
            onPlannedQtyChange={setPlannedQty}
          />
          <div>
            <div className="flex items-center justify-between">
              <label className="text-xs font-medium text-muted-foreground">Additional Costs & Agent Commission (optional)</label>
              <button type="button" onClick={() => setCosts((c) => [...c, { key: Date.now(), cost_type: "additional", description: "", basis: "lumpsum", rate: "", tds_pct: "", party_vendor_id: "" }])}
                className="text-xs font-semibold" style={{ color: INDIGO }}>+ Add</button>
            </div>
            {costs.map((c) => (
              <div key={c.key} className="flex gap-2 mt-1.5 flex-wrap">
                <div className="w-40 flex-shrink-0">
                  <SearchableSelect
                    value={c.cost_type}
                    onChange={(v) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, cost_type: v as "additional" | "agent_commission" } : x))}
                    placeholder="Type"
                    accent={INDIGO}
                    options={[{ value: "additional", label: "Additional" }, { value: "agent_commission", label: "Agent Commission" }]}
                  />
                </div>
                <input value={c.description} maxLength={200} onChange={(e) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, description: e.target.value } : x))}
                  placeholder="Description" className="flex-1 rounded border border-input bg-background px-2 py-1.5 text-xs" />
                <input type="number" step="0.01" min="0" value={c.rate} onChange={(e) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, rate: e.target.value } : x))}
                  placeholder={c.basis === "percent" ? "%" : "₹"} className="w-24 rounded border border-input bg-background px-2 py-1.5 text-xs" />
                <input type="number" step="0.01" min="0" max="100" value={c.tds_pct} onChange={(e) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, tds_pct: e.target.value } : x))}
                  placeholder="TDS %" title="TDS % held back when paying" className="w-20 rounded border border-input bg-background px-2 py-1.5 text-xs" />
                <button type="button" onClick={() => setCosts((r) => r.filter((x) => x.key !== c.key))} aria-label="Remove this cost" className="text-muted-foreground px-1">×</button>
                <div className="w-full flex flex-wrap items-center gap-2">
                  <CostBasisPicker value={c.basis} accent={INDIGO}
                    onChange={(b) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, basis: b } : x))} />
                  <span className="text-[11px] text-muted-foreground">
                    {basisPreview(c.basis, c.rate, sizeRowsTotal(sizeRows) || parseInt(plannedQty) || null, styleTargetPrice)}
                  </span>
                </div>
                {c.cost_type === "agent_commission" && (
                  <div className="w-full">
                    <SearchableSelect clearable
                      value={c.party_vendor_id}
                      onChange={(v) => setCosts((r) => r.map((x) => x.key === c.key ? { ...x, party_vendor_id: v } : x))}
                      placeholder="Select Agent"
                      accent={INDIGO}
                      options={(agentVendors ?? []).map((v) => ({ value: v.id, label: v.name }))}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Season</label>
            <input value={season} maxLength={50} onChange={(e) => setSeason(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="e.g. SS25, AW26" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Notes</label>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
          </div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button type="submit" disabled={mut.isPending}
              className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
              {mut.isPending ? "Saving…" : "Create Lot"}
            </button>
          </div>
        </form>
      </div>
    </div>
    </ModalPortal>
  );
}

export default function ProductionLotsPage() {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState("all");
  const [showAdd, setShowAdd] = useState(false);
  const [search, setSearch] = useState("");
  const [plan, setPlan] = useState<LotPlan | null>(null);

  // "Plan production" on an order form links here with ?plan_order=&product=.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const soId = q.get("plan_order"), productId = q.get("product");
    if (soId && productId) { setPlan({ soId, productId }); setShowAdd(true); }
  }, []);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["production-lots", activeTab],
    queryFn: () => fetchAllLots(activeTab),
  });
  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return data ?? [];
    return (data ?? []).filter((l) => [l.lot_number, l.style_name, l.style_code, l.order_ref, l.season]
      .some((v) => (v ?? "").toString().toLowerCase().includes(q)));
  }, [data, search]);
  const tabLabel = STATUS_TABS.find((t) => t.value === activeTab)?.label.toLowerCase();
  const emptyMessage = search.trim() ? `No lots match "${search.trim()}".` : activeTab === "all" ? "No production lots yet." : `No ${tabLabel} lots.`;

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddLotModal plan={plan} onClose={() => {
        setShowAdd(false);
        if (plan) { setPlan(null); router.replace("/production/lots"); }
      }} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / LOTS</p>
          <h1 className="text-2xl font-bold tracking-tight">Production Lots</h1>
          <p className="text-sm text-muted-foreground mt-1">Track every garment batch from planned to delivered.</p>
        </div>
        <Can perm="production.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
          style={{ background: INDIGO }}
        >
          <Plus className="h-4 w-4" /> New Lot
        </button></Can>
      </div>

      {/* Filter tab strip */}
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {STATUS_TABS.map((t) => (
          <button
            key={t.value}
            onClick={() => setActiveTab(t.value)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              activeTab === t.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL LOTS</p>
            <p className="text-sm font-medium mt-0.5">
              {activeTab === "all" ? "All statuses" : STATUS_TABS.find((t) => t.value === activeTab)?.label}
              {data && <span className="text-muted-foreground font-normal"> · {rows.length}{rows.length !== data.length ? ` of ${data.length}` : ""} lots</span>}
            </p>
          </div>
          <div className="relative w-64 max-w-full">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search lot, style, order ref, season"
              aria-label="Search lots" className="w-full rounded-lg border border-input bg-background pl-8 pr-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </div>
        </div>
        <DataTable
          columns={columns}
          data={rows}
          loading={isLoading}
          emptyMessage={emptyMessage}
          error={isError ? parseApiError(error, "Couldn't load the production lots") : null}
          onRetry={() => refetch()}
          onRowClick={(row) => router.push(`/production/lots/${row.id}`)}
        />
      </div>
    </div>
  );
}
