"use client";
import { useRouter } from "next/navigation";
import { Fragment, useCallback, useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { PurchaseListFilters } from "@/components/purchase/list-filters";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { ModalPortal } from "@/components/shared/modal-portal";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker, todayString } from "@/components/shared/date-picker";
import { Can, usePermissions } from "@/lib/permissions";
import { parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees as formatINR } from "@/lib/format";
import { fetchLastRate, lastRateNote } from "@/lib/last-rate";
import { fmtQty, rangeText, toleranceRange } from "@/lib/po-tolerance";
import { PickBy, ProductWithSkus, productSkuOptions, skuValue, splitSkuValue } from "@/lib/product-sku-options";

const TEAL = "#8174F5";

interface PurchaseEntry {
  id: string;
  entry_number: string;
  vendor_name: string | null;
  entry_date: string;
  invoice_number: string | null;
  status: string;
  total_amount: string;
  items?: { excess_qty: string | null }[];
}

interface POLine {
  id: string;
  product_id: string;
  variant_id?: string | null;
  product_name?: string | null;
  sku?: string | null;
  unit_id: string;
  ordered_qty: string;
  received_qty: string;
  unit_price: string;
  gst_rate?: string | null;
  tolerance_pct: string | null;
}

interface GRNItem {
  purchase_order_id?: string;
  po_item_id?: string;
  product_id: string;
  variant_id?: string | null;
  unit_id: string;
  received_qty: string;
  rejected_qty: string;
  unit_price: string;
  /** GST % on the vendor's bill for this line ("" = the PO line's rate, else none). */
  gst_rate?: string;
  supplier_batch_no?: string;
  additional_cost?: string;
  ordered_qty?: number;
  received_so_far?: number;
  tolerance_pct?: string | null;
  rate_note?: string;
  // Display only (not sent): the PO line's name and SKU.
  product_name?: string | null;
  sku?: string | null;
}

interface VendorPO { id: string; po_number: string; status: string; order_date: string; items: POLine[] }

const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "Confirmed", value: "confirmed" },
  { label: "Cancelled", value: "cancelled" },
];

const columns: Column<Record<string, unknown>>[] = [
  { key: "entry_number", header: "GRN Number", sortable: true },
  { key: "vendor_name", header: "Vendor", render: (row) => (row.vendor_name as string) || "—" },
  { key: "entry_date", header: "Date", sortable: true },
  { key: "invoice_number", header: "Invoice #", render: (row) => (row.invoice_number as string) || "—" },
  { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status as string} /> },
  {
    key: "excess",
    header: "",
    render: (row) => {
      const items = (row.items as { excess_qty: string | null }[] | undefined) ?? [];
      const hasExcess = items.some((it) => it.excess_qty != null && Number(it.excess_qty) > 0);
      return hasExcess ? (
        <span className="px-2 py-0.5 rounded text-[11px] font-bold" style={{ background: "#A096F718", color: "#A096F7" }}>
          Excess
        </span>
      ) : null;
    },
  },
  {
    key: "total_amount",
    header: "Total",
    className: "text-right",
    render: (row) =>
      new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(row.total_amount)),
  },
];

// How line items are shown in the item pickers; shared with the PO form and
// remembered per browser.
const PICK_BY_KEY = "po-pick-by";
const initialPickBy = (): PickBy =>
  typeof window !== "undefined" && localStorage.getItem(PICK_BY_KEY) === "sku" ? "sku" : "name";

const emptyItem = (): GRNItem => ({ product_id: "", unit_id: "", received_qty: "1", rejected_qty: "0", unit_price: "0", gst_rate: "" });

/** A line's taxable value and GST (accepted pieces × rate, at its GST %). */
const lineValue = (it: GRNItem) => acceptedOf(it) * (parseFloat(it.unit_price) || 0);
const lineGst = (it: GRNItem) => Math.round(lineValue(it) * (parseFloat(it.gst_rate ?? "") || 0)) / 100;

const acceptedOf = (it: GRNItem) => Math.max((parseFloat(it.received_qty) || 0) - (parseFloat(it.rejected_qty) || 0), 0);

const pendingQty = (line: POLine) => Math.max(Number(line.ordered_qty) - Number(line.received_qty), 0);

const poLineToItem = (purchaseOrderId: string, line: POLine): GRNItem => ({
  purchase_order_id: purchaseOrderId,
  po_item_id: line.id,
  product_id: line.product_id,
  variant_id: line.variant_id ?? null,
  unit_id: line.unit_id,
  received_qty: String(pendingQty(line)),
  rejected_qty: "0",
  unit_price: line.unit_price,
  gst_rate: line.gst_rate != null ? String(Number(line.gst_rate)) : "",
  ordered_qty: Number(line.ordered_qty),
  received_so_far: Number(line.received_qty),
  tolerance_pct: line.tolerance_pct,
  product_name: line.product_name ?? null,
  sku: line.sku ?? null,
});

function AddGRNModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const today = todayString();
  const [vendorId, setVendorId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [entryDate, setEntryDate] = useState(today);
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [notes, setNotes] = useState("");
  const [purchaseOrderId, setPurchaseOrderId] = useState("");
  const [onlyPOItems, setOnlyPOItems] = useState(false);
  const [items, setItems] = useState<GRNItem[]>([emptyItem()]);
  const [error, setError] = useState("");
  const [pickBy, setPickBy] = useState<PickBy>(initialPickBy);
  const choosePickBy = (v: PickBy) => { setPickBy(v); localStorage.setItem(PICK_BY_KEY, v); };

  const { data: vendors } = useQuery({
    queryKey: ["vendors-list"],
    queryFn: async () => (await api.get("/purchase/vendors?page_size=200")).data.data ?? [],
  });
  const vendorGstin = ((vendors ?? []) as { id: string; gstin?: string | null }[]).find((v) => v.id === vendorId)?.gstin ?? null;
  const { can } = usePermissions();
  const { data: allVendorPOs } = useQuery({
    queryKey: ["purchase-orders-for-grn", vendorId],
    queryFn: async () =>
      (await api.get("/purchase/orders", { params: { vendor_id: vendorId, page_size: 100 } })).data.data as VendorPO[],
    enabled: !!vendorId,
  });
  // Goods can be received only against approved or part-received POs.
  const vendorPOs = allVendorPOs?.filter((po) => po.status === "approved" || po.status === "partial");
  const draftPOs = allVendorPOs?.filter((po) => po.status === "draft") ?? [];
  const approvePO = useMutation({
    mutationFn: (poId: string) => api.post(`/purchase/orders/${poId}/approve`),
    onSuccess: () => {
      setError("");
      qc.invalidateQueries({ queryKey: ["purchase-orders-for-grn", vendorId] });
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
    },
    onError: (e: unknown) => setError(parseApiError(e, "Could not approve that PO.")),
  });
  const { data: selectedPO } = useQuery({
    queryKey: ["purchase-order-detail-for-grn", purchaseOrderId],
    queryFn: async () => (await api.get(`/purchase/orders/${purchaseOrderId}`)).data.data as {
      items: POLine[];
    },
    enabled: !!purchaseOrderId,
  });
  const { data: warehouses } = useQuery({
    queryKey: ["warehouses-list"],
    queryFn: async () => (await api.get("/master/warehouses")).data.data ?? [],
  });
  const { data: products } = useQuery({
    queryKey: ["products-list"],
    queryFn: async () => ((await api.get("/products?page_size=1000")).data.data ?? []) as (ProductWithSkus & { unit_id?: string | null; gst_rate?: number | string | null })[],
  });
  const { data: units } = useQuery({
    queryKey: ["units-list"],
    queryFn: async () => (await api.get("/master/units")).data.data ?? [],
  });

  // A GRN can draw on several POs; the header only names one when it's the only one.
  const rowPOs = new Set(items.flatMap((it) => (it.purchase_order_id ? [it.purchase_order_id] : [])));
  const openPOLines = (vendorPOs ?? []).flatMap((po) =>
    po.items.filter((line) => pendingQty(line) > 0).map((line) => ({ po, line })),
  );

  const mut = useMutation({
    mutationFn: () =>
      api.post("/purchase/entries", {
        purchase_order_id: purchaseOrderId || (rowPOs.size === 1 ? [...rowPOs][0] : null),
        vendor_id: vendorId,
        warehouse_id: warehouseId,
        entry_date: entryDate,
        invoice_number: invoiceNumber || null,
        invoice_date: invoiceDate || null,
        notes: notes || null,
        items: items.map((it) => ({
          po_item_id: it.po_item_id || null,
          product_id: it.product_id,
          variant_id: it.variant_id || null,
          unit_id: it.unit_id,
          received_qty: parseFloat(it.received_qty),
          accepted_qty: acceptedOf(it),
          rejected_qty: parseFloat(it.rejected_qty) || 0,
          unit_price: parseFloat(it.unit_price),
          gst_rate: (it.gst_rate ?? "").trim() === "" ? null : parseFloat(it.gst_rate!),
          supplier_batch_no: it.supplier_batch_no?.trim() || null,
          additional_cost: parseFloat(it.additional_cost ?? "") || 0,
          quality_status: (parseFloat(it.rejected_qty) || 0) === 0 ? "accepted" : acceptedOf(it) === 0 ? "rejected" : "partial",
        })),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purchase-entries"] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to create GRN")),
  });

  const overRejected = items.some((it) => (parseFloat(it.rejected_qty) || 0) > (parseFloat(it.received_qty) || 0));
  const badGst = items.some((it) => (it.gst_rate ?? "").trim() !== "" && !((parseFloat(it.gst_rate!) || 0) >= 0 && (parseFloat(it.gst_rate!) || 0) <= 100));
  const taxableTotal = items.reduce((t, it) => t + lineValue(it), 0);
  const gstTotal = items.reduce((t, it) => t + lineGst(it), 0);

  const updateItem = (i: number, k: keyof GRNItem, v: string) =>
    setItems((prev) => prev.map((it, idx) => (idx === i ? { ...it, [k]: v } : it)));

  // Picking a product fills its unit and the latest rate paid for it.
  const pickProduct = async (i: number, value: string) => {
    const { product_id: productId, variant_id } = splitSkuValue(value);
    const product = (products ?? []).find((p) => p.id === productId);
    const unit = product?.unit_id;
    // A GST-registered vendor charges the product's GST; an unregistered one can't charge any.
    const gst = vendorGstin && product?.gst_rate != null ? String(Number(product.gst_rate)) : "0";
    setItems((prev) => prev.map((it, idx) => (idx === i ? { ...it, product_id: productId, variant_id, unit_id: unit ?? it.unit_id, gst_rate: gst, rate_note: undefined } : it)));
    if (!productId) return;
    const rate = await fetchLastRate(productId, vendorId);
    if (!rate) return;
    setItems((prev) => prev.map((it, idx) =>
      idx === i && it.product_id === productId
        ? { ...it, unit_price: String(Number(rate.unit_price)), rate_note: lastRateNote(rate) }
        : it));
  };

  const pickPOLine = (i: number, lineId: string) => {
    const picked = openPOLines.find(({ line }) => line.id === lineId);
    if (picked) setItems((prev) => prev.map((it, idx) => (idx === i ? poLineToItem(picked.po.id, picked.line) : it)));
  };

  useEffect(() => {
    setPurchaseOrderId("");
    // PO lines belong to the previous vendor.
    setItems((prev) => {
      const manual = prev.filter((it) => !it.po_item_id);
      return manual.length ? manual : [emptyItem()];
    });
  }, [vendorId]);

  useEffect(() => {
    if (!selectedPO) return;
    setItems(selectedPO.items.map((poItem) => poLineToItem(purchaseOrderId, poItem)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedPO]);

  return (
    <ModalPortal>
    <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
      <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] overflow-y-auto ">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">New Goods Receipt (GRN)</h2>
          <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <form
          className="overflow-y-auto p-5 space-y-4"
          onSubmit={(e) => { e.preventDefault(); setError(""); mut.mutate(); }}
        >
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Vendor *</label>
              <div className="mt-1">
                <SearchableSelect
                  value={vendorId}
                  onChange={setVendorId}
                  placeholder="Select vendor…"
                  accent={TEAL}
                  options={(vendors ?? []).map((v: { id: string; name: string }) => ({
                    value: v.id,
                    label: v.name,
                  }))}
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Purchase Order (optional)</label>
              <div className="mt-1">
                <SearchableSelect
                  value={purchaseOrderId}
                  onChange={setPurchaseOrderId}
                  placeholder={vendorId ? "— Manual entry —" : "Select a vendor first"}
                  accent={TEAL}
                  options={[
                    { value: "", label: "— Manual entry —" },
                    ...(vendorPOs ?? []).map((po) => {
                      const pending = po.items.filter((l) => pendingQty(l) > 0).length;
                      return { value: po.id, label: po.po_number, meta: `${po.status === "partial" ? "Part received" : "Approved"} · ${pending} line${pending === 1 ? "" : "s"} pending` };
                    }),
                  ]}
                />
              </div>
              {vendorId && allVendorPOs && (vendorPOs ?? []).length === 0 && (
                <div className="mt-1.5 text-[11px] text-muted-foreground space-y-1">
                  {draftPOs.length > 0 ? (
                    <>
                      <p>No approved POs yet. {draftPOs.length === 1 ? "This draft needs" : "These drafts need"} approval before goods can be received:</p>
                      {draftPOs.map((po) => (
                        <div key={po.id} className="flex items-center gap-2">
                          <span className="font-medium text-foreground">{po.po_number}</span>
                          {can("purchase.approve") ? (
                            <button type="button" onClick={() => approvePO.mutate(po.id)} disabled={approvePO.isPending}
                              className="font-semibold text-primary hover:underline disabled:opacity-50">Approve</button>
                          ) : <span>(ask an approver)</span>}
                        </div>
                      ))}
                    </>
                  ) : (
                    <p>No open POs for this vendor — {allVendorPOs.length ? "all are received or cancelled" : "none raised yet"}. Add items manually below.</p>
                  )}
                </div>
              )}
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Warehouse *</label>
              <div className="mt-1">
                <SearchableSelect
                  value={warehouseId}
                  onChange={setWarehouseId}
                  placeholder="Select warehouse…"
                  accent={TEAL}
                  options={(warehouses ?? []).map((w: { id: string; name: string }) => ({
                    value: w.id,
                    label: w.name,
                  }))}
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">GRN Date *</label>
              <DatePicker value={entryDate} onChange={(v) => setEntryDate(v)} required />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Vendor Invoice #</label>
              <input value={invoiceNumber} onChange={(e) => setInvoiceNumber(e.target.value)}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                placeholder="INV-123" />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Invoice Date</label>
              <DatePicker value={invoiceDate} onChange={(v) => setInvoiceDate(v)} />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-3 mb-2">
              <span className="text-xs font-medium text-muted-foreground">Items Received *</span>
              <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <span>Show items by</span>
                <div className="inline-flex rounded-md border border-border p-0.5">
                  {([["name", "Style name"], ["sku", "SKU"]] as const).map(([v, label]) => (
                    <button key={v} type="button" onClick={() => choosePickBy(v)}
                      className={`px-2 py-0.5 rounded font-semibold ${pickBy === v ? "text-white" : "hover:bg-muted"}`}
                      style={pickBy === v ? { background: TEAL } : undefined}>
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              {vendorId && (
                <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer mr-auto">
                  <input type="checkbox" checked={onlyPOItems} onChange={(e) => setOnlyPOItems(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-border accent-primary" />
                  Show only products from this vendor&apos;s open POs
                </label>
              )}
              <button type="button" onClick={() => setItems((p) => [...p, emptyItem()])}
                className="text-xs text-primary hover:underline">+ Add item</button>
            </div>
            {vendorId && onlyPOItems && vendorPOs && openPOLines.length === 0 && (
              <p className="text-xs text-muted-foreground mb-2">
                This vendor has no open POs with quantity pending. A PO is open once it&apos;s approved, until everything has arrived.
              </p>
            )}
            <div className="border rounded overflow-x-auto">
              <table className="w-full text-xs min-w-[640px]">
                <thead className="bg-muted/50">
                  <tr>
                    <th className="text-left px-2 py-1.5 font-medium">Product</th>
                    <th className="text-left px-2 py-1.5 font-medium">Unit</th>
                    <th className="text-right px-2 py-1.5 font-medium">Received</th>
                    <th className="text-right px-2 py-1.5 font-medium">Rejected</th>
                    <th className="text-right px-2 py-1.5 font-medium">Price</th>
                    <th className="w-6"></th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it, i) => {
                    const projectedTotal = (it.received_so_far ?? 0) + acceptedOf(it);
                    const excessPreview = it.ordered_qty != null && projectedTotal > it.ordered_qty
                      ? projectedTotal - it.ordered_qty : 0;
                    const overLimit = it.ordered_qty != null
                      ? projectedTotal - toleranceRange(it.ordered_qty, it.tolerance_pct)[1] : 0;
                    return (
                    <Fragment key={i}>
                    <tr className="border-t">
                      <td className="px-2 py-1 min-w-[160px]">
                        {it.po_item_id ? (
                          (() => {
                            const name = it.product_name ?? (products ?? []).find((p: { id: string; name: string }) => p.id === it.product_id)?.name ?? "—";
                            const [main, sub] = pickBy === "sku" && it.sku ? [it.sku, name] : [name, it.sku ? `SKU ${it.sku}` : null];
                            return (
                              <div className="px-2 py-1 text-xs" title="Locked to the Purchase Order's line item">
                                <div className="text-foreground">{main}</div>
                                {sub && <div className="text-[11px] text-muted-foreground">{sub}</div>}
                              </div>
                            );
                          })()
                        ) : onlyPOItems && !it.product_id ? (
                          <SearchableSelect
                            value=""
                            onChange={(lineId) => pickPOLine(i, lineId)}
                            placeholder={openPOLines.length ? "Select…" : "No open POs"}
                            accent={TEAL}
                            disabled={openPOLines.length === 0}
                            options={openPOLines
                              .filter(({ line }) => !items.some((row) => row.po_item_id === line.id))
                              .map(({ po, line }) => {
                                const name = line.product_name ?? (products ?? []).find((p: { id: string; name: string }) => p.id === line.product_id)?.name ?? "—";
                                const bySku = pickBy === "sku" && !!line.sku;
                                return {
                                  value: line.id,
                                  label: bySku ? line.sku! : name,
                                  meta: `${bySku ? `${name} · ` : line.sku ? `SKU ${line.sku} · ` : ""}${po.po_number} · ${pendingQty(line)} pending`,
                                };
                              })}
                          />
                        ) : (
                          <SearchableSelect
                            value={skuValue(it.product_id, it.variant_id)}
                            onChange={(v) => pickProduct(i, v)}
                            placeholder={pickBy === "sku" ? "Search SKU…" : "Search style name…"}
                            accent={TEAL}
                            options={productSkuOptions(products ?? [], pickBy)}
                          />
                        )}
                      </td>
                      <td className="px-2 py-1 min-w-[100px]">
                        <SearchableSelect
                          value={it.unit_id}
                          onChange={(v) => updateItem(i, "unit_id", v)}
                          placeholder="Unit…"
                          accent={TEAL}
                          options={(units ?? []).map((u: { id: string; abbreviation: string }) => ({
                            value: u.id,
                            label: u.abbreviation,
                          }))}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0.01" step="0.01" required value={it.received_qty}
                          onChange={(e) => updateItem(i, "received_qty", e.target.value)}
                          className="w-20 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="0.01" required value={it.rejected_qty}
                          onChange={(e) => updateItem(i, "rejected_qty", e.target.value)}
                          className="w-20 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="0.01" required value={it.unit_price}
                          onChange={(e) => updateItem(i, "unit_price", e.target.value)}
                          className="w-24 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                      </td>
                      <td className="px-1 py-1">
                        {items.length > 1 && (
                          <button type="button" onClick={() => setItems((p) => p.filter((_, idx) => idx !== i))}
                            className="text-muted-foreground hover:text-destructive">
                            <Trash2 className="h-3 w-3" />
                          </button>
                        )}
                      </td>
                    </tr>
                    <tr>
                      <td colSpan={6} className="px-2 pb-1.5">
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                          <input value={it.supplier_batch_no ?? ""} onChange={(e) => updateItem(i, "supplier_batch_no", e.target.value)}
                            placeholder="Supplier batch / lot no."
                            className="w-44 rounded border border-input bg-background px-1.5 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-ring" />
                          <label className="flex items-center gap-1">
                            GST %
                            <input type="number" min="0" max="100" step="0.01" value={it.gst_rate ?? ""} aria-label={`GST % line ${i + 1}`}
                              onChange={(e) => updateItem(i, "gst_rate", e.target.value)} placeholder="0"
                              className="w-16 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                          </label>
                          {lineGst(it) > 0 && <span>GST ₹{lineGst(it).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>}
                          <input type="number" min="0" step="0.01" value={it.additional_cost ?? ""} onChange={(e) => updateItem(i, "additional_cost", e.target.value)}
                            placeholder="Other charges ₹ (freight…)"
                            className="w-44 rounded border border-input bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring" />
                          {(parseFloat(it.additional_cost ?? "") || 0) > 0 && acceptedOf(it) > 0 && (
                            <span>Batch cost {(parseFloat(it.unit_price || "0") + (parseFloat(it.additional_cost ?? "") || 0) / acceptedOf(it)).toFixed(2)} / unit (rate + charges; GST not included)</span>
                          )}
                        </div>
                      </td>
                    </tr>
                    {(it.ordered_qty != null || it.rate_note || (parseFloat(it.rejected_qty) || 0) > 0) && (
                      <tr>
                        <td colSpan={6} className="px-2 pb-1.5 text-[11px] text-muted-foreground">
                          {[
                            it.ordered_qty != null && `Ordered: ${it.ordered_qty} · Received so far: ${it.received_so_far ?? 0} · Allowed: ${rangeText(it.ordered_qty, it.tolerance_pct)}`,
                            (parseFloat(it.rejected_qty) || 0) > 0 && `Accepted into stock: ${acceptedOf(it)}`,
                            it.rate_note,
                          ].filter(Boolean).join(" · ")}
                          {excessPreview > 0 && (
                            <span className="ml-2 font-semibold" style={{ color: "#8174F5" }}>
                              +{fmtQty(excessPreview)} excess
                            </span>
                          )}
                          {overLimit > 0 && (
                            <p className="mt-1 font-semibold text-amber-700 dark:text-amber-400">
                              {fmtQty(overLimit)} above the {Number(it.tolerance_pct) ? `±${Number(it.tolerance_pct)}%` : "ordered"} limit — the PO will need admin approval to close. Check the quantity before saving.
                            </p>
                          )}
                        </td>
                      </tr>
                    )}
                    </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <label className="text-xs font-medium text-muted-foreground">Notes</label>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
          </div>
          <div className="rounded border bg-muted/30 px-3 py-2 text-xs flex flex-wrap justify-end gap-x-5 gap-y-1" data-testid="grn-totals">
            <span><span className="text-muted-foreground">Taxable:</span> {formatINR(taxableTotal)}</span>
            <span><span className="text-muted-foreground">GST:</span> {formatINR(gstTotal)}</span>
            <span className="font-semibold"><span className="text-muted-foreground font-normal">GRN total (as on the bill):</span> {formatINR(taxableTotal + gstTotal)}</span>
          </div>
          {overRejected && <p className="text-xs text-destructive">Rejected can&apos;t be more than received.</p>}
          {badGst && <p className="text-xs text-destructive">GST % must be between 0 and 100.</p>}
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button type="submit" disabled={mut.isPending || overRejected || badGst}
              className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
              {mut.isPending ? "Saving…" : "Create GRN"}
            </button>
          </div>
        </form>
      </div>
    </div>
    </ModalPortal>
  );
}

export default function GRNPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [vendorId, setVendorId] = useState("");
  const onSearch = useCallback((t: string) => { setSearch(t); setPage(1); }, []);
  const [showAdd, setShowAdd] = useState(false);
  const [rowError, setRowError] = useState("");
  const qc = useQueryClient();
  const { can } = usePermissions();

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/purchase/entries/${id}`),
    onSuccess: () => {
      setRowError("");
      qc.invalidateQueries({ queryKey: ["purchase-entries"] });
      qc.invalidateQueries({ queryKey: ["purchase-orders"] });
    },
    onError: (e: unknown) => setRowError(parseApiError(e, "Could not delete this GRN.")),
  });

  const rowBtn =
    "inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold border border-border hover:bg-muted disabled:opacity-50";
  const tableColumns: Column<Record<string, unknown>>[] = can("purchase.grn_edit") || can("purchase.delete")
    ? [
        ...columns,
        {
          key: "actions",
          header: "",
          className: "text-right",
          render: (row) => row.status === "cancelled" ? null : (
            <div className="flex justify-end gap-1.5" onClick={(e) => e.stopPropagation()}>
              {can("purchase.grn_edit") && (
                <button className={rowBtn} onClick={() => router.push(`/purchase/grn/${row.id as string}?edit=1`)}
                  title="Edit this GRN" aria-label={`Edit ${row.entry_number as string}`}>
                  <Pencil className="h-3.5 w-3.5" /> Edit
                </button>
              )}
              {can("purchase.delete") && (
                <button className={`${rowBtn} text-destructive`} disabled={remove.isPending}
                  title="Delete this GRN" aria-label={`Delete ${row.entry_number as string}`}
                  onClick={() => {
                    if (confirm(`Delete ${row.entry_number as string}? Its stock is taken back out and its PO lines count it as not received. This can't be undone.`))
                      remove.mutate(row.id as string);
                  }}>
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ),
        },
      ]
    : columns;

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["purchase-entries", statusFilter, page, search, vendorId],
    retry: retryUnlessClientError,
    queryFn: async () => {
      const params = new URLSearchParams({ page: String(page), page_size: "50" });
      if (statusFilter) params.set("status", statusFilter);
      if (search) params.set("search", search);
      if (vendorId) params.set("vendor_id", vendorId);
      const res = await api.get(`/purchase/entries?${params}`);
      return res.data;
    },
  });

  const entries: PurchaseEntry[] = data?.data ?? [];
  const total: number = data?.meta?.total ?? 0;

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddGRNModal onClose={() => setShowAdd(false)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PURCHASE / GRN</p>
          <h1 className="text-2xl font-bold tracking-tight">Goods Receipt</h1>
          <p className="text-sm text-muted-foreground mt-1">Record incoming materials against purchase orders.</p>
        </div>
        <Can perm="purchase.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
          style={{ background: TEAL }}
        >
          <Plus className="h-4 w-4" /> New GRN
        </button></Can>
      </div>

      {/* Filter tab strip */}
      <PurchaseListFilters label="Search GRNs" placeholder="Search GRN, invoice number or vendor…" onSearch={onSearch}
        vendorId={vendorId} onVendor={(v) => { setVendorId(v); setPage(1); }} />

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.value}
            onClick={() => { setStatusFilter(f.value); setPage(1); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              statusFilter === f.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">GOODS RECEIPT NOTES</p>
            <p className="text-sm font-medium mt-0.5">{total} receipts total</p>
          </div>
        </div>
        {rowError && <p className="px-6 py-2 text-xs text-destructive border-b border-border">{rowError}</p>}
        <DataTable
          columns={tableColumns}
          data={entries as unknown as Record<string, unknown>[]}
          loading={isLoading}
          onRowClick={(row) => router.push(`/purchase/grn/${row.id as string}`)}
          emptyMessage={search || vendorId ? "Nothing matches the search or vendor." : "No GRNs found"}
          error={isError ? parseApiError(error, "The GRNs could not be loaded.") : null}
          onRetry={() => refetch()}
        />
      </div>
    </div>
  );
}
