"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Search, X } from "lucide-react";
import api from "@/lib/api";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { useWarehouseOptions } from "@/components/reports/filter-sources";
import { Can, usePermissions } from "@/lib/permissions";

const ACCENT = "#0F78FF";
type Material = "fabric" | "yarn" | "trim" | "packing";
const MATERIAL_LABEL: Record<Material, string> = { fabric: "Fabric", yarn: "Yarn", trim: "Trims", packing: "Packing" };

interface BatchRow {
  id: string | null; lot_number: string; product_id: string; product_name: string; product_code: string; variant_id: string | null;
  sku: string | null; warehouse_id: string; warehouse_name: string | null; location_name: string | null; source_type: string | null;
  supplier_name: string | null; supplier_batch_no: string | null; received_date: string | null; colour: string | null;
  gsm: string | null; dia: string | null; yarn_count: string | null; knit_type: string | null; composition: string | null;
  quality_status: string; rejected_qty: string; unit_cost: string | null; received: string; issued: string; on_hand: string;
  reserved: string; available: string; value: string; age_days: number | null; unit: string | null;
}
interface SkuRow {
  product_id: string; product_name: string; product_code: string; variant_id: string | null; sku: string | null; unit: string | null;
  batches: number; on_hand: string; reserved: string; available: string; fifo_value: string; avg_cost: string | null;
  oldest_age_days: number | null; warehouses: string | null;
}

const n = (v: string | number | null | undefined, d = 3) => (v == null || v === "" ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d }));
const inr = (v: string | number | null | undefined) => (v == null || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(v)));
const day = (v: string | null) => (v ? new Date(`${v.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");
const SOURCE: Record<string, string> = {
  purchase: "Bought", production: "Made in-house", dyeing: "Dyed", adjustment: "Adjustment", manual: "Added", return: "Returned",
  "before batches": "Older stock",
};
const ageTone = (d: number | null) => (d == null ? "" : d > 90 ? "text-destructive font-semibold" : d > 60 ? "font-semibold" : "");

function FabricStock() {
  const router = useRouter();
  const params = useSearchParams();
  const material: Material = (["fabric", "yarn", "trim", "packing"] as const).find((m) => m === params?.get("m")) ?? "fabric";
  const view = params?.get("v") === "batch" ? "batch" : "sku";
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  const [productId, setProductId] = useState(params?.get("p") ?? "");
  // One SKU of the item ("none" = its stock with no SKU); blank = all of it.
  const [variantId, setVariantId] = useState(params?.get("s") ?? "");
  const [warehouseId, setWarehouseId] = useState("");
  const [q, setQ] = useState("");
  const [colour, setColour] = useState("");
  const [gsm, setGsm] = useState("");
  const [count, setCount] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const warehouses = useWarehouseOptions();
  const go = (m: Material, v: string, p = "", sku = "") => {
    setProductId(p);
    setVariantId(sku);
    router.replace(`/inventory/fabric-stock?m=${m}&v=${v}${p ? `&p=${p}` : ""}${p && sku ? `&s=${sku}` : ""}`);
  };
  const gsmValid = gsm.trim() === "" || /^\d+(\.\d+)?$/.test(gsm.trim());

  const skus = useQuery({
    queryKey: ["stock-by-sku", material, warehouseId],
    queryFn: async () => (await api.get("/inventory/stock-by-sku", { params: { material_type: material, warehouse_id: warehouseId || undefined } })).data.data as SkuRow[],
    enabled: view === "sku",
  });
  const batches = useQuery({
    queryKey: ["batches", material, productId, variantId, warehouseId, q, colour, gsmValid ? gsm : "", count],
    queryFn: async () => (await api.get("/inventory/batches", {
      params: {
        material_type: material, product_id: productId || undefined, variant_id: (productId && variantId) || undefined,
        warehouse_id: warehouseId || undefined, q: q || undefined,
        colour: colour || undefined, gsm: (gsmValid && gsm.trim()) || undefined, count: count || undefined,
      },
    })).data.data as BatchRow[],
    enabled: view === "batch",
  });

  const skuRows = (skus.data ?? []).filter((r) => !q || `${r.product_name} ${r.product_code} ${r.sku ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  const rows = view === "sku" ? skuRows : batches.data ?? [];
  const totalValue = view === "sku" ? skuRows.reduce((t, r) => t + Number(r.fifo_value || 0), 0) : (batches.data ?? []).reduce((t, r) => t + Number(r.value || 0), 0);
  const totalQty = view === "sku" ? skuRows.reduce((t, r) => t + Number(r.on_hand || 0), 0) : (batches.data ?? []).reduce((t, r) => t + Number(r.on_hand || 0), 0);
  const reserved = view === "sku" ? skuRows.reduce((t, r) => t + Number(r.reserved || 0), 0) : (batches.data ?? []).reduce((t, r) => t + Number(r.reserved || 0), 0);
  const loading = view === "sku" ? skus.isLoading : batches.isLoading;
  const failed = view === "sku" ? skus.isError : batches.isError;
  const retry = () => (view === "sku" ? skus.refetch() : batches.refetch());
  const label = MATERIAL_LABEL[material];
  const shownSku = productId && variantId ? (batches.data ?? [])[0] : undefined;

  return (
    <div className="p-8 space-y-6">
      {open && <BatchDetail id={open} onClose={() => setOpen(null)} />}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">INVENTORY / {label.toUpperCase()} STOCK</p>
          <h1 className="text-2xl font-bold tracking-tight">{label} Stock</h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-3xl">
            Every receipt is its own batch with its own cost. Batches are used oldest first (FIFO); stock reserved for a production lot is held back from everyone else.
          </p>
        </div>
        <Can perm={["inventory.transfer", "inventory.adjust"]}>
          <Link href={`/inventory/stock-movement?type=${can("inventory.transfer") ? "transfer" : "adjust"}`} className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted">
            <ArrowLeftRight className="h-4 w-4" /> Transfer / Adjust
          </Link>
        </Can>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl">
          {(["fabric", "yarn", "trim", "packing"] as Material[]).map((m) => (
            <button key={m} onClick={() => go(m, view)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${material === m ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
              {MATERIAL_LABEL[m]}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl">
          {[["sku", "By SKU"], ["batch", "By batch"]].map(([v, l]) => (
            <button key={v} onClick={() => go(material, v)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${view === v ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>{l}</button>
          ))}
        </div>
        <div className="flex items-center gap-2 border rounded-xl px-3 py-1.5 bg-background w-60">
          <Search className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={view === "batch" ? "Name, SKU or batch no." : "Name or SKU"} className="text-sm bg-transparent outline-none w-full" />
        </div>
        <div className="w-48"><SearchableSelect value={warehouseId} onChange={setWarehouseId} placeholder="All warehouses" accent={ACCENT}
          options={[{ value: "", label: "All warehouses" }, ...warehouses]} /></div>
        {view === "batch" && (
          <>
            <input value={colour} onChange={(e) => setColour(e.target.value)} placeholder="Colour" className="w-28 border rounded-xl px-3 py-1.5 text-sm bg-background" />
            {material === "fabric" && (
              <span className="flex items-center gap-1">
                <input value={gsm} onChange={(e) => setGsm(e.target.value)} placeholder="GSM" inputMode="decimal" aria-invalid={!gsmValid}
                  className={`w-20 border rounded-xl px-3 py-1.5 text-sm bg-background ${gsmValid ? "" : "border-destructive"}`} />
                {!gsmValid && <span className="text-[11px] text-destructive">GSM is a number</span>}
              </span>
            )}
            <input value={count} onChange={(e) => setCount(e.target.value)} placeholder="Count, e.g. 30s" className="w-32 border rounded-xl px-3 py-1.5 text-sm bg-background" />
            {productId && variantId && (
              <span className="text-xs text-muted-foreground">
                SKU: <span className="font-mono">{variantId === "none" ? "no SKU" : shownSku?.sku ?? "…"}</span>{" "}
                <button onClick={() => go(material, "batch", productId)} className="underline">all SKUs of this item</button>
              </span>
            )}
            {productId && <button onClick={() => go(material, "batch")} className="text-xs underline text-muted-foreground">Show all items</button>}
          </>
        )}
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {([["In stock", n(totalQty)], ["Reserved for lots", n(reserved)], ...(showValue ? [["FIFO value", inr(totalValue)]] : []), [view === "sku" ? "SKUs" : "Batches", String(rows.length)]] as string[][]).map(([l, v]) => (
          <div key={l} className="rounded-2xl border border-border bg-card p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{l}</p>
            <p className="mt-0.5 text-lg font-semibold tabular-nums">{v}</p>
          </div>
        ))}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-x-auto">
        {loading ? <p className="p-6 text-sm text-muted-foreground">Loading…</p> : failed ? (
          <div className="p-8 text-center text-sm" role="alert">
            <p className="text-destructive font-medium">Couldn&apos;t load the stock.</p>
            <button onClick={() => retry()} className="mt-2 text-xs font-semibold underline">Try again</button>
          </div>
        ) : rows.length === 0 ? (
          <p className="p-8 text-center text-sm text-muted-foreground">No {label.toLowerCase()} in stock{warehouseId ? " in this warehouse" : ""}.</p>
        ) : view === "sku" ? (
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-4 py-3">Item / SKU</th><th className="px-4 py-3 text-right">Batches</th><th className="px-4 py-3 text-right">On hand</th>
              <th className="px-4 py-3 text-right">Reserved</th><th className="px-4 py-3 text-right">Available</th>
              {showValue && <><th className="px-4 py-3 text-right">FIFO value</th><th className="px-4 py-3 text-right">Avg / unit</th></>}
              <th className="px-4 py-3 text-right">Oldest</th><th className="px-4 py-3">Warehouses</th>
            </tr></thead>
            <tbody className="divide-y divide-border">
              {skuRows.map((r) => (
                <tr key={`${r.product_id}-${r.variant_id}`} className="hover:bg-muted/30 cursor-pointer" onClick={() => go(material, "batch", r.product_id, r.variant_id ?? "none")}>
                  <td className="px-4 py-2.5"><p className="font-medium">{r.product_name}</p><p className="font-mono text-[11px] text-muted-foreground">{r.sku ?? r.product_code}</p></td>
                  <td className="px-4 py-2.5 text-right">{r.batches}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{n(r.on_hand)} {r.unit}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{Number(r.reserved) ? n(r.reserved) : "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums font-medium">{n(r.available)}</td>
                  {showValue && <>
                    <td className="px-4 py-2.5 text-right tabular-nums">{inr(r.fifo_value)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{inr(r.avg_cost)}</td>
                  </>}
                  <td className={`px-4 py-2.5 text-right ${ageTone(r.oldest_age_days)}`}>{r.oldest_age_days ?? "—"} d</td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">{r.warehouses}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <th className="px-4 py-3">Batch</th><th className="px-4 py-3">Item / SKU</th><th className="px-4 py-3">Source</th><th className="px-4 py-3">Details</th>
              <th className="px-4 py-3">Received</th><th className="px-4 py-3 text-right">On hand</th><th className="px-4 py-3 text-right">Reserved</th>
              <th className="px-4 py-3 text-right">Available</th>
              {showValue && <><th className="px-4 py-3 text-right">Cost / unit</th><th className="px-4 py-3 text-right">Value</th></>}
            </tr></thead>
            <tbody className="divide-y divide-border">
              {(batches.data ?? []).map((r) => (
                <tr key={`${r.id ?? "old"}-${r.product_id}-${r.variant_id}-${r.warehouse_id}`}
                  className={r.id ? "hover:bg-muted/30 cursor-pointer" : ""} onClick={() => r.id && setOpen(r.id)}>
                  <td className="px-4 py-2.5">
                    <p className="font-mono text-xs font-semibold">{r.lot_number}</p>
                    {r.supplier_batch_no && <p className="text-[11px] text-muted-foreground">Supplier: {r.supplier_batch_no}</p>}
                    {r.quality_status !== "passed" && <span className="text-[10px] px-1.5 py-0.5 rounded bg-destructive/10 text-destructive font-semibold uppercase">{r.quality_status}</span>}
                  </td>
                  <td className="px-4 py-2.5"><p className="font-medium">{r.product_name}</p><p className="font-mono text-[11px] text-muted-foreground">{r.sku ?? r.product_code}</p></td>
                  <td className="px-4 py-2.5 text-xs"><p>{SOURCE[r.source_type ?? ""] ?? r.source_type ?? "—"}</p><p className="text-muted-foreground">{r.supplier_name ?? ""}</p></td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">
                    {[r.colour, r.gsm && `${Number(r.gsm)} GSM`, r.dia && `${Number(r.dia)}" dia`, r.yarn_count && `${r.yarn_count} count`, r.knit_type].filter(Boolean).join(" · ") || "—"}
                    <p>{r.warehouse_name}{r.location_name ? ` · ${r.location_name}` : ""}</p>
                  </td>
                  <td className="px-4 py-2.5 text-xs"><p>{day(r.received_date)}</p><p className={ageTone(r.age_days)}>{r.age_days ?? "—"} days</p></td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{n(r.on_hand)} {r.unit}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{Number(r.reserved) ? n(r.reserved) : "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums font-medium">{n(r.available)}</td>
                  {showValue && <>
                    <td className="px-4 py-2.5 text-right tabular-nums">{inr(r.unit_cost)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{inr(r.value)}</td>
                  </>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

interface BatchDetailData {
  batch: { lot_number: string; unit_cost: string | null; source_type: string | null; quality_status: string; rejected_qty: string };
  stock: BatchRow[];
  ledger: { id: string; transaction_date: string; transaction_type: string; reference_type: string | null; direction: number;
    quantity: string; unit_cost: string | null; total_cost: string | null; warehouse_name: string | null; reference_number: string | null; reference_link: string | null;
    production_lot_number: string | null; production_lot_id: string | null; notes: string | null }[];
  source: { type: string | null; production?: { id: string; production_number: string } | null;
    yarn_batches?: { inventory_lot_id: string | null; lot_number: string | null; yarn_name: string; quantity: string; unit_cost: string; supplier_name: string | null }[];
    purchase?: { id: string; entry_number: string; entry_date: string; po_id: string | null; po_number: string | null; supplier_name: string | null } | null };
  used_in_lots: { production_lot_id: string; lot_number: string; quantity: string; cost: string | null }[];
  made_into: { id: string; production_number: string; quantity: string; output_lot_number: string | null }[];
  reservations: { id: string; lot_number: string; quantity: string; issued_qty: string; status: string; warehouse_name: string | null }[];
}

const MOVE: Record<string, string> = {
  purchase_entry: "GRN", material_issue: "Issued to lot", fabric_production: "Fabric production", fabric_production_return: "Returned from production",
  fabric_dyeing: "Dyeing", mis_return: "Returned from lot", adjustment: "Adjustment", manual: "Manual",
};

function BatchDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = usePermissions();
  const showValue = can("inventory.value");
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["batch-detail", id],
    queryFn: async () => (await api.get(`/inventory/batches/${id}`)).data.data as BatchDetailData,
  });
  const s = data?.stock[0];
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-4xl">
      <div className="flex items-center justify-between px-6 py-4 border-b">
        <div>
          <h2 className="text-base font-semibold">Batch {data?.batch.lot_number ?? ""}</h2>
          {s && <p className="text-xs text-muted-foreground">{s.product_name}{s.sku ? ` · ${s.sku}` : ""} · {SOURCE[s.source_type ?? ""] ?? s.source_type}</p>}
        </div>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      {isError ? (
        <div className="p-6 text-sm" role="alert">
          <p className="text-destructive font-medium">Couldn&apos;t load this batch.</p>
          <button onClick={() => refetch()} className="mt-2 text-xs font-semibold underline">Try again</button>
        </div>
      ) : isLoading || !data ? <p className="p-6 text-sm text-muted-foreground">Loading…</p> : (
        <div className="p-6 space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
            {([...(showValue ? [["Cost / unit", inr(data.batch.unit_cost)]] : []), ["Quality", data.batch.quality_status], ["Rejected at receipt", n(data.batch.rejected_qty)],
              ["On hand", data.stock.map((r) => `${n(r.on_hand)} @ ${r.warehouse_name}`).join(", ") || "0"]] as string[][]).map(([l, v]) => (
              <div key={l} className="rounded-xl border border-border p-3"><p className="text-[11px] uppercase tracking-wide text-muted-foreground">{l}</p><p className="font-medium mt-0.5 capitalize">{v}</p></div>
            ))}
          </div>

          <section>
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Where it came from</p>
            {data.source.production ? (
              <div className="text-sm space-y-1">
                <p>Made in <Link className="underline font-medium" href={`/production/fabric-production/${data.source.production.id}`}>{data.source.production.production_number}</Link> from:</p>
                {(data.source.yarn_batches ?? []).map((y, i) => (
                  <p key={i} className="text-xs text-muted-foreground">
                    {n(y.quantity)} kg {y.yarn_name} · batch <span className="font-mono">{y.lot_number ?? "older stock"}</span>{showValue ? ` @ ${inr(y.unit_cost)}` : ""}{y.supplier_name ? ` · ${y.supplier_name}` : ""}
                  </p>
                ))}
              </div>
            ) : data.source.purchase ? (
              <p className="text-sm">Bought from {data.source.purchase.supplier_name ?? "—"} on GRN{" "}
                <Link className="underline font-medium" href={`/purchase/grn/${data.source.purchase.id}`}>{data.source.purchase.entry_number}</Link>
                {data.source.purchase.po_number && data.source.purchase.po_id ? (
                  <> (PO <Link className="underline" href={`/purchase/orders/${data.source.purchase.po_id}`}>{data.source.purchase.po_number}</Link>)</>
                ) : null}, {day(data.source.purchase.entry_date)}</p>
            ) : <p className="text-sm text-muted-foreground">{SOURCE[data.source.type ?? ""] ?? "Added to stock"}</p>}
          </section>

          {(data.used_in_lots.length > 0 || data.made_into.length > 0 || data.reservations.length > 0) && (
            <section className="grid md:grid-cols-2 gap-4">
              {data.used_in_lots.length > 0 && (
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Used in garment lots</p>
                  {data.used_in_lots.map((u) => (
                    <p key={u.production_lot_id} className="text-sm"><Link className="underline" href={`/production/lots/${u.production_lot_id}`}>{u.lot_number}</Link> · {n(u.quantity)}{showValue ? ` · ${inr(u.cost)}` : ""}</p>
                  ))}
                </div>
              )}
              {data.made_into.length > 0 && (
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Made into fabric</p>
                  {data.made_into.map((m) => (
                    <p key={m.id} className="text-sm"><Link className="underline" href={`/production/fabric-production/${m.id}`}>{m.production_number}</Link> · {n(m.quantity)} kg{m.output_lot_number ? ` → batch ${m.output_lot_number}` : ""}</p>
                  ))}
                </div>
              )}
              {data.reservations.length > 0 && (
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Reservations</p>
                  {data.reservations.map((r) => (
                    <p key={r.id} className="text-sm">{r.lot_number} · {n(r.quantity)} ({r.status}{Number(r.issued_qty) ? `, ${n(r.issued_qty)} issued` : ""})</p>
                  ))}
                </div>
              )}
            </section>
          )}

          <section>
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Every movement</p>
            <div className="border border-border rounded-xl overflow-x-auto">
              <table className="w-full text-xs">
                <thead><tr className="border-b border-border text-left text-muted-foreground">
                  <th className="px-3 py-2">Date</th><th className="px-3 py-2">Movement</th><th className="px-3 py-2">Reference</th><th className="px-3 py-2">Warehouse</th>
                  <th className="px-3 py-2 text-right">In</th><th className="px-3 py-2 text-right">Out</th>
                  {showValue && <><th className="px-3 py-2 text-right">Cost</th><th className="px-3 py-2 text-right">Value</th></>}
                </tr></thead>
                <tbody className="divide-y divide-border">
                  {data.ledger.map((t) => (
                    <tr key={t.id}>
                      <td className="px-3 py-1.5 whitespace-nowrap">{day(t.transaction_date)}</td>
                      <td className="px-3 py-1.5">{t.transaction_type.startsWith("transfer") ? (t.direction > 0 ? "Transfer in" : "Transfer out") : MOVE[t.reference_type ?? ""] ?? t.transaction_type}</td>
                      <td className="px-3 py-1.5">
                        {t.reference_number && t.reference_link
                          ? <Link className="underline" href={t.reference_link}>{t.reference_number}</Link>
                          : t.reference_number ?? "—"}
                        {t.production_lot_number && t.production_lot_id
                          ? <> · <Link className="underline" href={`/production/lots/${t.production_lot_id}`}>{t.production_lot_number}</Link></>
                          : ""}
                      </td>
                      <td className="px-3 py-1.5">{t.warehouse_name}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{t.direction > 0 ? n(t.quantity) : ""}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{t.direction < 0 ? n(t.quantity) : ""}</td>
                      {showValue && <>
                        <td className="px-3 py-1.5 text-right tabular-nums">{inr(t.unit_cost)}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{inr(t.total_cost)}</td>
                      </>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </ModalShell>
  );
}

export default function FabricStockPage() {
  return <Suspense fallback={null}><FabricStock /></Suspense>;
}
