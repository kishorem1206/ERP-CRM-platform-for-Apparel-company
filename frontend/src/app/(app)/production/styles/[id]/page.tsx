"use client";
import { basisText } from "@/components/production/cost-basis";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Copy, Pencil, Power } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";
import { StyleImages } from "@/components/production/style-images";

const INDIGO = "#0049A7";

interface SizeOut { id: string; size_id: string; size_name: string | null; sort_order: number; quantity: string | null }
interface ColourOut { id: string; colour_id: string; colour_name: string | null; sort_order: number }
interface YarnOut {
  id: string; yarn_name: string; lot_id: string | null; quantity: string | null; unit: string | null; notes: string | null;
  fabric_name: string | null; colour_name: string | null; counts: string | null; consumption_pct: string | null;
}
interface SizeQty { size_id: string; quantity: string | null }
interface FabricOut {
  id: string; fabric_name: string; lot_id: string | null; consumption: string | null; unit: string | null; excess_pct: string | null;
  gsm: string | null; dyeing_rate: string | null; printing_rate: string | null; notes: string | null;
  style_part_name: string | null; colour_id: string | null; colour_name: string | null; source_type: string | null; knit_dia: string | null; finish_dia: string | null;
  size_breakdown: SizeQty[];
}
interface PartColourOut { id: string; style_part_name: string | null; colour_id: string | null; colour_name: string | null; sort_order: number; sizes: SizeQty[] }
interface SubProcessOut { id: string; seq: number; name: string; notes: string | null }
interface ProcessOut {
  id: string; seq: number; process_name: string; process_master_id: string | null; is_enabled: boolean; style_part_name: string | null;
  tolerance_pct: string | null; input_unit: string | null; output_unit: string | null; conversion_rule: string | null;
  min_rate: string | null; max_rate: string | null; planned_rate: string | null; notes: string | null;
  sub_processes: SubProcessOut[];
}
interface TrimOut {
  id: string; trim_name: string; trim_type: string | null; process_seq: number | null; lot_id: string | null; quantity: string | null;
  unit: string | null; category: string | null; excess_pct: string | null; notes: string | null;
  style_part_name: string | null; colour_name: string | null; size_breakdown: SizeQty[];
}
interface PackingOut { id: string; material_name: string; quantity: string | null; unit: string | null; excess_pct: string | null; consumption_stage: string | null; notes: string | null; category?: string | null; size_materials?: { size_id: string; material_name: string }[] }
interface AdditionalCostOut {
  id: string; cost_type: string; description: string; amount: string | null;
  basis: string | null; tds_pct: string | number | null; party_vendor_id: string | null; party_vendor_name: string | null; notes: string | null;
}
interface TargetPriceSuggestion {
  process_name: string; current_rate: string; suggested_rate: string; delta: string;
}
interface TargetPriceCheck {
  planned_process_cost: string; target_price: string; gap: string;
  message: string; suggestions: TargetPriceSuggestion[];
}

interface StyleDetail {
  id: string; name: string; code: string | null; description: string | null;
  garment_type: string | null; gender: string | null; season: string | null;
  final_output_unit: string | null; target_price: string | null; version: number; is_active: boolean;
  pieces_per_box: number | null; fabric_source: string; brand_name: string | null;
  product_id: string | null; product_code: string | null; gst_rate: string | null;
  sizes: SizeOut[]; colours: ColourOut[]; part_colours: PartColourOut[]; yarns: YarnOut[]; fabrics: FabricOut[];
  processes: ProcessOut[]; trims: TrimOut[]; packing_materials: PackingOut[];
  additional_costs: AdditionalCostOut[];
  target_price_check: TargetPriceCheck | null;
  skus: { sku: string; is_active: boolean }[];
}

/** "a · b · c" from whatever parts are filled in. */
const dot = (...parts: (string | null | undefined | false)[]) => parts.filter(Boolean).join(" · ");
const num = (v: string | number | null | undefined) => (v == null || v === "" ? null : Number(v));

/** "4 Nos/pc", or "2–4 Nos/pc by size" when quantities are per size. */
function trimQty(t: { quantity: string | null; unit: string | null; size_breakdown: { quantity: string | null }[] }): string {
  if (t.size_breakdown.length > 0) {
    const v = t.size_breakdown.map((x) => Number(x.quantity));
    const lo = Math.min(...v), hi = Math.max(...v);
    return `${lo === hi ? lo : `${lo}–${hi}`} ${t.unit ?? ""}/pc by size`;
  }
  return t.quantity ? `${Number(t.quantity)} ${t.unit ?? ""}/pc` : "—";
}

function Card({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <section className="bg-card border border-border rounded-2xl overflow-hidden">
      <div className="px-6 py-4 border-b border-border">
        <h2 className="text-sm font-semibold">{title}</h2>
        {subtitle && <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>}
      </div>
      <div className="p-6">{children}</div>
    </section>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="text-sm text-muted-foreground">{text}</p>;
}

export default function StyleDetailPage() {
  const params = useParams();
  const router = useRouter();
  const qc = useQueryClient();
  const id = params.id as string;

  const [actionErr, setActionErr] = useState<string | null>(null);
  // Left by the style form after a save that took sizes off (or put them back).
  const [sizeNote, setSizeNote] = useState<string | null>(null);
  useEffect(() => {
    try {
      const k = `style-note:${id}`;
      const v = sessionStorage.getItem(k);
      if (v) { setSizeNote(v); sessionStorage.removeItem(k); }
    } catch { /* storage off */ }
  }, [id]);
  const statusOf = (e: unknown) => (e as { response?: { status?: number } })?.response?.status;
  const { data: style, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["style-detail", id],
    queryFn: async () => (await api.get(`/production/styles/${id}`)).data.data as StyleDetail,
    enabled: !!id,
    // A missing style or no access won't change by asking again.
    retry: (n, e) => ![403, 404, 422].includes(statusOf(e) ?? 0) && n < 2,
  });

  // Only for the colour dots; names come with the style.
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string; hex_code: string | null }[],
    retry: false,
  });

  const cloneMut = useMutation({
    mutationFn: async () => (await api.post(`/production/styles/${id}/clone`)).data.data as StyleDetail,
    onMutate: () => setActionErr(null),
    onSuccess: (cloned) => {
      qc.invalidateQueries({ queryKey: ["styles-list"] });
      router.push(`/production/styles/${cloned.id}/edit`);
    },
    onError: (e) => setActionErr(parseApiError(e, "Couldn't clone this style. Please try again.")),
  });
  const activeMut = useMutation({
    mutationFn: async (is_active: boolean) => (await api.patch(`/production/styles/${id}/active`, { is_active })).data.data as StyleDetail,
    onMutate: () => setActionErr(null),
    onSuccess: (saved) => {
      qc.setQueryData(["style-detail", id], saved);
      qc.invalidateQueries({ queryKey: ["styles-list"] });
    },
    onError: (e) => setActionErr(parseApiError(e, "Couldn't change the style's status. Please try again.")),
  });

  if (isError) {
    const code = statusOf(error);
    const missing = code === 404 || code === 422;
    return (
      <div className="p-8 space-y-3 max-w-xl">
        <Link href="/production/styles" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" /> Back to styles
        </Link>
        <h1 className="text-xl font-bold">{missing ? "Style not found" : code === 403 ? "No access" : "Couldn't load this style"}</h1>
        <p className="text-sm text-muted-foreground">
          {missing ? "It may have been removed, or the link is wrong."
            : code === 403 ? "You don't have permission to view styles."
            : parseApiError(error, "Something went wrong.")}
        </p>
        {!missing && code !== 403 && (
          <button onClick={() => refetch()} className="px-4 py-2 rounded-lg border border-border text-sm font-medium hover:bg-muted">Try again</button>
        )}
      </div>
    );
  }
  if (isLoading || !style) {
    return <div className="p-8"><p className="text-sm text-muted-foreground">Loading style…</p></div>;
  }

  const sizeById = new Map(style.sizes.map((s) => [s.size_id, s.size_name ?? "—"]));
  const hexById = new Map((colours.data ?? []).map((c) => [c.id, c.hex_code]));

  const sortedSizes = [...style.sizes].sort((a, b) => a.sort_order - b.sort_order);
  const sortedColours = [...style.colours].sort((a, b) => a.sort_order - b.sort_order);
  const sortedProcesses = [...style.processes].sort((a, b) => a.seq - b.seq);

  return (
    <div className="p-8 space-y-8 max-w-5xl">
      {sizeNote && (
        <div role="status" aria-label="Size SKU note" className="flex items-start justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p>{sizeNote}</p>
          <button type="button" onClick={() => setSizeNote(null)} className="text-xs font-medium underline shrink-0">Dismiss</button>
        </div>
      )}
      <div className="flex items-start gap-4">
        <Link href="/production/styles" aria-label="Back to styles" title="Back to styles" className="mt-1 p-2 rounded-lg hover:bg-muted text-muted-foreground transition-colors">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div className="flex-1 flex items-start justify-between gap-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / STYLES</p>
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="text-2xl font-bold tracking-tight">{style.name}</h1>
              <span className="font-mono text-xs px-2 py-0.5 rounded bg-muted text-muted-foreground">v{style.version}</span>
              <span
                className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold"
                style={{ background: style.is_active ? "#0F78FF18" : "#94A3B818", color: style.is_active ? "#0F78FF" : "#94A3B8" }}
              >
                {style.is_active ? "Active" : "Inactive"}
              </span>
            </div>
            {style.code && style.code !== style.name && <p className="text-sm text-muted-foreground mt-1 font-mono">{style.code}</p>}
            {style.description && <p className="text-sm text-muted-foreground mt-1">{style.description}</p>}
            <div className="flex gap-2 flex-wrap mt-3">
              {style.garment_type && <span className="text-xs px-2.5 py-1 rounded bg-muted">{style.garment_type}</span>}
              {style.brand_name && <span className="text-xs px-2.5 py-1 rounded bg-muted">Brand: {style.brand_name}</span>}
              {style.gender && <span className="text-xs px-2.5 py-1 rounded bg-muted">{style.gender}</span>}
              {style.season && <span className="text-xs px-2.5 py-1 rounded bg-muted">{style.season}</span>}
              {style.final_output_unit && (
                <span className="text-xs px-2.5 py-1 rounded" style={{ background: `${INDIGO}18`, color: INDIGO }}>
                  Final Output: {style.final_output_unit}
                  {style.final_output_unit === "Boxes" && style.pieces_per_box ? ` · ${style.pieces_per_box} pcs/box` : ""}
                </span>
              )}
              <span className="text-xs px-2.5 py-1 rounded bg-muted">
                Fabric: {style.fabric_source === "purchased" ? "purchased" : "knitted from yarn"}
              </span>
              {style.target_price && (
                <span className="text-xs px-2.5 py-1 rounded bg-muted">
                  Target Price: ₹{Number(style.target_price).toLocaleString("en-IN")}
                </span>
              )}
              <span className="text-xs px-2.5 py-1 rounded bg-muted font-mono">
                Product SKU: {style.product_code ?? "—"}
                {style.gst_rate != null && ` · GST ${Number(style.gst_rate)}%`}
              </span>
            </div>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0 flex-wrap justify-end">
            <Can perm="production.edit"><button
              onClick={() => {
                if (!style.is_active) { activeMut.mutate(true); return; }
                if (confirm(`Deactivate ${style.name}? It won't be offered for new lots. Lots already made from it are not changed, and you can reactivate it any time.`)) activeMut.mutate(false);
              }}
              disabled={activeMut.isPending}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted transition-colors disabled:opacity-50"
            >
              <Power className="h-4 w-4" /> {activeMut.isPending ? "Saving…" : style.is_active ? "Deactivate" : "Reactivate"}
            </button></Can>
            <Can perm="production.create"><button
              onClick={() => cloneMut.mutate()}
              disabled={cloneMut.isPending}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted transition-colors disabled:opacity-50"
            >
              <Copy className="h-4 w-4" /> {cloneMut.isPending ? "Cloning…" : "Clone"}
            </button></Can>
            <Can perm="production.edit"><button
              onClick={() => router.push(`/production/styles/${id}/edit`)}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
              style={{ background: INDIGO }}
            >
              <Pencil className="h-4 w-4" /> Edit Style
            </button></Can>
          </div>
        </div>
      </div>
      {actionErr && (
        <p role="alert" className="text-sm text-[#1D0DB0] bg-[#1D0DB0]/10 border border-[#1D0DB0]/20 rounded-xl px-4 py-3">{actionErr}</p>
      )}
      {!style.is_active && (
        <p className="text-sm rounded-xl border border-border bg-muted/50 px-4 py-3 text-muted-foreground">
          This style is inactive: it isn&apos;t offered for new lots. Lots already made from it are unchanged.
        </p>
      )}

      <Card title="Pictures" subtitle="Product photos and size chart">
        <StyleImages styleId={id} readOnly />
      </Card>

      <Card title="Sizes & Colours" subtitle="Applicable size chart and colour variants">
        {sortedSizes.length === 0 && sortedColours.length === 0 ? (
          <Empty text="No sizes or colours configured." />
        ) : (
          <div className="grid grid-cols-2 gap-6">
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-2">Sizes</p>
              <div className="flex gap-1.5 flex-wrap">
                {sortedSizes.map((s) => (
                  <span key={s.id} className="px-2.5 py-1 rounded-lg text-xs font-medium bg-muted">
                    {sizeById.get(s.size_id) ?? "—"}{s.quantity ? `: ${Number(s.quantity)}` : ""}
                  </span>
                ))}
                {sortedSizes.length === 0 && <Empty text="None" />}
              </div>
            </div>
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-2">Colours</p>
              <div className="flex gap-1.5 flex-wrap">
                {sortedColours.map((c) => {
                  const hex = hexById.get(c.colour_id);
                  return (
                    <span key={c.id} className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium bg-muted">
                      {hex && <span className="w-2 h-2 rounded-full border border-black/10" style={{ background: hex }} />}
                      {c.colour_name ?? "—"}
                    </span>
                  );
                })}
                {sortedColours.length === 0 && <Empty text="None" />}
              </div>
            </div>
          </div>
        )}
        {style.part_colours.length > 0 && (
          <div className="mt-5">
            <p className="text-xs font-medium text-muted-foreground mb-2">Part colours</p>
            <div className="space-y-1.5">
              {[...style.part_colours].sort((a, b) => a.sort_order - b.sort_order).map((pc) => (
                <div key={pc.id} className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium">{pc.style_part_name ?? "Part"}</span>
                  <span className="text-muted-foreground">{pc.colour_name ?? "—"}</span>
                  {pc.sizes.filter((x) => num(x.quantity)).map((x) => (
                    <span key={x.size_id} className="px-2 py-0.5 rounded bg-muted">{sizeById.get(x.size_id) ?? "—"}: {num(x.quantity)}</span>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}
        {style.skus.length > 0 && (
          <div className="mt-5">
            <p className="text-xs font-medium text-muted-foreground mb-2">SKUs ({style.skus.length})</p>
            <div className="flex gap-1.5 flex-wrap">
              {style.skus.map((v) => (
                <span key={v.sku} className={`font-mono text-[11px] px-2 py-0.5 rounded border border-border ${v.is_active ? "" : "opacity-50"}`}>{v.sku}</span>
              ))}
            </div>
          </div>
        )}
      </Card>

      <Card title="Yarn Requirements">
        {style.yarns.length === 0 ? <Empty text="No yarn requirements configured." /> : (
          <div className="space-y-2">
            {style.yarns.map((y) => (
              <div key={y.id} className="px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center justify-between gap-3">
                  <span className="font-medium">{y.yarn_name}</span>
                  <span className="text-muted-foreground text-right">
                    {dot(y.counts && `${y.counts} count`, num(y.consumption_pct) != null && `${num(y.consumption_pct)}% of blend`,
                      num(y.quantity) != null && `${num(y.quantity)} ${y.unit ?? ""}`) || "—"}
                  </span>
                </div>
                {(y.fabric_name || y.colour_name || y.notes) && (
                  <p className="text-xs text-muted-foreground mt-1">{dot(y.fabric_name && `For ${y.fabric_name}`, y.colour_name, y.notes)}</p>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Fabric Requirements">
        {style.fabrics.length === 0 ? <Empty text="No fabric requirements configured." /> : (
          <div className="space-y-2">
            {style.fabrics.map((f) => (
              <div key={f.id} className="px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center justify-between gap-3">
                <span className="font-medium">{f.fabric_name}</span>
                <span className="text-muted-foreground text-right">
                  {f.consumption ? `${Number(f.consumption)} ${f.unit ?? ""}` : "—"}
                  {f.excess_pct ? ` · +${Number(f.excess_pct)}% excess` : ""}
                  {f.gsm ? ` · ${Number(f.gsm)} GSM` : ""}
                  {f.dyeing_rate ? ` · Dyeing ₹${Number(f.dyeing_rate)}/kg` : ""}
                  {f.printing_rate ? ` · Printing ₹${Number(f.printing_rate)}/kg` : ""}
                </span>
                </div>
                {(f.style_part_name || f.colour_name || f.source_type || f.knit_dia || f.finish_dia || f.notes) && (
                  <p className="text-xs text-muted-foreground mt-1">
                    {dot(f.style_part_name, f.colour_name, f.source_type === "purchased" ? "Purchased" : f.source_type === "yarn" ? "From yarn" : null,
                      num(f.knit_dia) != null && `Knit dia ${num(f.knit_dia)}"`, num(f.finish_dia) != null && `Finish dia ${num(f.finish_dia)}"`, f.notes)}
                  </p>
                )}
                {f.size_breakdown.length > 0 && (
                  <div className="flex gap-1.5 flex-wrap mt-1.5">
                    {f.size_breakdown.map((x) => (
                      <span key={x.size_id} className="text-[11px] px-2 py-0.5 rounded bg-muted">{sizeById.get(x.size_id) ?? "—"}: {num(x.quantity)}</span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      {style.target_price_check && (
        <Card
          title="Target Price Check"
          subtitle="Deterministic comparison of planned process rates against your target price"
        >
          {(() => {
            const tpc = style.target_price_check;
            const gap = Number(tpc.gap);
            const over = gap > 0;
            return (
              <>
                <div className="grid grid-cols-3 gap-4 text-sm mb-4">
                  <div>
                    <p className="text-muted-foreground text-xs">Planned Process Cost</p>
                    <p className="font-semibold mt-0.5">₹{Number(tpc.planned_process_cost).toLocaleString("en-IN")}</p>
                  </div>
                  <div>
                    <p className="text-muted-foreground text-xs">Target Price</p>
                    <p className="font-semibold mt-0.5">₹{Number(tpc.target_price).toLocaleString("en-IN")}</p>
                  </div>
                  <div>
                    <p className="text-muted-foreground text-xs">{over ? "Over Budget" : "Cushion"}</p>
                    <p className="font-semibold mt-0.5" style={{ color: over ? "#1D0DB0" : "#0F78FF" }}>
                      ₹{Math.abs(gap).toLocaleString("en-IN")}
                    </p>
                  </div>
                </div>
                <p className={`text-sm px-4 py-2.5 rounded-xl ${over ? "bg-[#1D0DB0]/10 text-[#1D0DB0]" : "bg-[#0F78FF]/10 text-[#0049A7]"}`}>
                  {tpc.message}
                </p>
                {tpc.suggestions.length > 0 && (
                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                          <th className="py-2 pr-4">Process</th>
                          <th className="py-2 pr-4">Current Rate</th>
                          <th className="py-2 pr-4">Suggested Rate</th>
                          <th className="py-2 pr-4">Change</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {tpc.suggestions.map((s) => (
                          <tr key={s.process_name}>
                            <td className="py-2 pr-4 font-medium">{s.process_name}</td>
                            <td className="py-2 pr-4">₹{Number(s.current_rate).toFixed(2)}</td>
                            <td className="py-2 pr-4">₹{Number(s.suggested_rate).toFixed(2)}</td>
                            <td className="py-2 pr-4 text-[#1D0DB0]">₹{Number(s.delta).toFixed(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            );
          })()}
        </Card>
      )}

      <Card title="Production Workflow" subtitle="Configurable process sequence with tolerance %, units, conversion, and rate band">
        {sortedProcesses.length === 0 ? <Empty text="No processes configured." /> : (
          <div className="space-y-3">
            {sortedProcesses.map((p, idx) => (
              <div key={p.id} className={`rounded-xl border overflow-hidden ${p.is_enabled ? "border-border" : "border-border opacity-50"}`}>
                <div className="flex items-center gap-3 px-4 py-2.5 bg-muted/30 border-b border-border">
                  <span className="text-xs font-mono text-muted-foreground">{idx + 1}</span>
                  <span className="text-sm font-semibold flex-1">{p.process_name}</span>
                  {p.style_part_name && <span className="text-[11px] px-2 py-0.5 rounded bg-muted">{p.style_part_name} only</span>}
                  {!p.is_enabled && <span className="text-[11px] text-muted-foreground">Skipped in lots</span>}
                </div>
                <div className="px-4 py-3 grid grid-cols-4 gap-3 text-xs">
                  <div><p className="text-muted-foreground">Tolerance</p><p className="font-medium mt-0.5">{p.tolerance_pct ? `${Number(p.tolerance_pct)}%` : "—"}</p></div>
                  <div><p className="text-muted-foreground">Input Unit</p><p className="font-medium mt-0.5">{p.input_unit ?? "—"}</p></div>
                  <div><p className="text-muted-foreground">Output Unit</p><p className="font-medium mt-0.5">{p.output_unit ?? "—"}</p></div>
                  <div><p className="text-muted-foreground">Conversion</p><p className="font-medium mt-0.5">{p.conversion_rule ?? "—"}</p></div>
                  <div><p className="text-muted-foreground">Min Rate</p><p className="font-medium mt-0.5">{p.min_rate ? `₹${Number(p.min_rate).toFixed(2)}` : "—"}</p></div>
                  <div><p className="text-muted-foreground">Max Rate</p><p className="font-medium mt-0.5">{p.max_rate ? `₹${Number(p.max_rate).toFixed(2)}` : "—"}</p></div>
                  <div><p className="text-muted-foreground">Planned Rate</p><p className="font-medium mt-0.5">{p.planned_rate ? `₹${Number(p.planned_rate).toFixed(2)}` : "—"}</p></div>
                  {p.notes && <div className="col-span-4"><p className="text-muted-foreground">Notes</p><p className="font-medium mt-0.5">{p.notes}</p></div>}
                </div>
                {p.sub_processes.length > 0 && (
                  <div className="px-4 pb-3 flex gap-1.5 flex-wrap">
                    {p.sub_processes.map((sp) => (
                      <span key={sp.id} className="text-[11px] px-2 py-0.5 rounded bg-muted text-muted-foreground">{sp.name}</span>
                    ))}
                  </div>
                )}
                {(() => {
                  const procTrims = style.trims.filter((t) => t.process_seq === p.seq);
                  if (procTrims.length === 0) return null;
                  return (
                    <div className="px-4 pb-3 pt-2 border-t border-border">
                      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-1.5">Trims used in this process</p>
                      <div className="space-y-1">
                        {procTrims.map((t) => (
                          <div key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                            <span className="font-medium">{t.trim_name}</span>
                            {t.trim_type && t.trim_type !== t.trim_name && <span className="px-1.5 py-0.5 rounded" style={{ background: "#0049A714", color: "#0049A7" }}>{t.trim_type}</span>}
                            <span className="text-muted-foreground">{trimQty(t)}</span>
                            {(t.style_part_name || t.colour_name || num(t.excess_pct)) && (
                              <span className="text-muted-foreground">{dot(t.style_part_name, t.colour_name, num(t.excess_pct) ? `+${num(t.excess_pct)}% wastage` : null)}</span>
                            )}
                            {t.size_breakdown.length > 0 && (
                              <span className="text-muted-foreground">{t.size_breakdown.map((x) => `${sizeById.get(x.size_id) ?? "—"} ${num(x.quantity)}`).join(" · ")}</span>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })()}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Trim Planning" subtitle="Trims per process — each lot shows them on that process's stage">
        {style.trims.length === 0 ? <Empty text="No trim requirements configured." /> : (
          <div className="space-y-4">
            {[
              ...sortedProcesses.map((p, i) => ({ key: p.id, title: `${i + 1}. ${p.process_name}`, trims: style.trims.filter((t) => t.process_seq === p.seq) })),
              {
                key: "none", title: "Not linked to a process",
                trims: style.trims.filter((t) => t.process_seq == null || !style.processes.some((p) => p.seq === t.process_seq)),
              },
            ].filter((g) => g.trims.length > 0).map((g) => (
              <div key={g.key}>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-1.5">{g.title}</p>
                <div className="space-y-2">
                  {g.trims.map((t) => (
                    <div key={t.id} className="px-4 py-2.5 rounded-xl border border-border text-sm">
                      <div className="flex items-center justify-between gap-3">
                        <span className="font-medium">{t.trim_name}</span>
                        <div className="flex items-center gap-2 text-muted-foreground">
                          {t.trim_type && <span className="text-[11px] px-2 py-0.5 rounded" style={{ background: "#0049A714", color: "#0049A7" }}>{t.trim_type}</span>}
                          {t.category && <span className="text-[11px] px-2 py-0.5 rounded bg-muted">{t.category}</span>}
                          <span>{trimQty(t)}</span>
                        </div>
                      </div>
                      {(t.style_part_name || t.colour_name || num(t.excess_pct) || t.notes) && (
                        <p className="text-xs text-muted-foreground mt-1">
                          {dot(t.style_part_name, t.colour_name, num(t.excess_pct) ? `+${num(t.excess_pct)}% wastage` : null, t.notes)}
                        </p>
                      )}
                      {t.size_breakdown.length > 0 && (
                        <div className="flex gap-1.5 flex-wrap mt-1.5">
                          {t.size_breakdown.map((x) => (
                            <span key={x.size_id} className="text-[11px] px-2 py-0.5 rounded bg-muted">{sizeById.get(x.size_id) ?? "—"}: {num(x.quantity)}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Packing Material Planning">
        {style.packing_materials.length === 0 ? <Empty text="No packing materials configured." /> : (
          <div className="space-y-2">
            {style.packing_materials.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm">
                <span className="font-medium">{p.material_name}</span>
                <div className="flex items-center gap-2 text-muted-foreground">
                  {p.consumption_stage && <span className="text-[11px] px-2 py-0.5 rounded bg-muted">{p.consumption_stage}</span>}
                  <span>{p.quantity ? `${Number(p.quantity)} ${p.unit ?? ""}` : "—"}{num(p.excess_pct) ? ` · +${num(p.excess_pct)}%` : ""}</span>
                </div>
                {p.category === "Sizable" && (p.size_materials ?? []).length > 0 && (
                  <p className="basis-full text-xs mt-1">
                    {(p.size_materials ?? []).map((m) => `${sizeById.get(m.size_id) ?? "Size"}: ${m.material_name}`).join(" · ")}
                  </p>
                )}
                {p.notes && <p className="basis-full text-xs text-muted-foreground mt-1">{p.notes}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Additional Costs & Agent Commission" subtitle="Named cost components outside Fabric/Cutting/Making/Trims — flows into every LOT as a planned value">
        {style.additional_costs.length === 0 ? <Empty text="No additional costs configured." /> : (
          <div className="space-y-2">
            {style.additional_costs.map((a) => (
              <div key={a.id} className="flex flex-wrap items-center justify-between px-4 py-2.5 rounded-xl border border-border text-sm">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] px-2 py-0.5 rounded bg-muted">
                    {a.cost_type === "agent_commission" ? "Agent Commission" : "Additional"}
                  </span>
                  <span className="font-medium">{a.description}</span>
                  {a.party_vendor_name && (
                    <span className="text-xs text-muted-foreground">({a.party_vendor_name})</span>
                  )}
                </div>
                <span className="text-muted-foreground">
                  {a.amount != null ? (a.basis === "lumpsum" || !a.basis ? `₹${Number(a.amount).toLocaleString("en-IN")} lump sum` : basisText(a.basis, a.amount)) : "—"}
                  {Number(a.tds_pct) > 0 && ` · TDS ${Number(a.tds_pct)}%`}
                </span>
                {a.notes && <p className="basis-full text-xs text-muted-foreground mt-1">{a.notes}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
