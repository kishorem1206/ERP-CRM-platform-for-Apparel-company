"use client";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { Can, usePermissions } from "@/lib/permissions";
import { AttachmentList } from "@/components/shared/attachments";
import { CostMarginPanel, ShortagePanel } from "@/components/sales/order-costing";
import { downloadWorkCopy } from "@/components/sales/packing-slip";
import { ModalShell } from "@/components/shared/modal-shell";
import { DatePicker } from "@/components/shared/date-picker";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";
import { OrderProformas } from "@/components/sales/proformas";

interface SOLine {
  id: string; product_id: string; product_name: string | null; sku: string | null; quantity: string; delivered_qty: string;
  unit_price: string; discount_pct: string; gst_rate: string; total_amount: string;
  hsn_code: string | null; boxes: string | null; pieces_per_box: number | null;
  is_free?: boolean; order_discount_amount?: string | null;
}
interface SOCharge { id: string; name: string; kind: string; pct: string | null; amount: string | null; applied_amount: string; coupon_id: string | null }
interface SalesOrder {
  id: string; order_number: string; customer_id: string; customer_name: string | null; order_date: string; expected_delivery: string | null;
  status: string; total_amount: string; taxable_amount: string; cgst_amount: string; sgst_amount: string; igst_amount: string;
  notes: string | null; quotation_id: string | null; customer_po_number: string | null; customer_po_quantity: string | null;
  po_tolerance_pct: string | null; items: SOLine[];
  ship_to_address_id: string | null; ship_to: string | null; agent_id: string | null; agent_name: string | null;
  agent_commission_pct: string | null; transport_name: string | null; destination: string | null;
  price_list_name: string | null; intrastate: boolean; total_qty: string; total_boxes: string; invoiced_amount: string | null;
  subtotal: string; discount_amount: string; round_off: string; received_amount: string; charges?: SOCharge[];
  closed_short_at?: string | null; close_reason?: string | null;
}
interface FormContext {
  addresses: { id: string; address_type: string; text: string; state: string | null }[];
  agents: { id: string; name: string }[];
}
interface Delivery { id: string; delivery_number: string; delivery_date: string; status: string; destination?: string | null; items: unknown[] }

/** Closes what is left of a part-packed order form: it won't be sent, stops
 *  holding stock and leaves the open list for packing. */
function CloseRestModal({ id, left, onClose, onDone }: { id: string; left: number; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [err, setErr] = useState("");
  const close = useMutation({
    mutationFn: () => api.post(`/sales/orders/${id}/close`, { reason: reason.trim() || null }),
    onMutate: () => setErr(""),
    onSuccess: onDone,
    onError: (e) => setErr(parseApiError(e, "The order form could not be closed.")),
  });
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-md">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Close the rest of this order form?</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-3" onSubmit={(e) => { e.preventDefault(); close.mutate(); }}>
        <p className="text-sm">The {qty(left)} not yet packed won&apos;t be sent. The order form is marked completed and leaves the open list for packing.</p>
        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="close-reason">Reason</label>
          <input id="close-reason" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Buyer doesn't need the rest"
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        {err && <p role="alert" className="text-xs text-destructive">{err}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className={btn} onClick={onClose}>Keep it open</button>
          <button type="submit" disabled={close.isPending}
            className="inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold text-white bg-[#1D0DB0] hover:opacity-90 disabled:opacity-50">
            {close.isPending ? "Closing…" : "Close the rest"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

const btn = "inline-flex items-center gap-2 rounded-xl border border-input px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50";
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

function EditModal({ so, onClose }: { so: SalesOrder; onClose: (saved: boolean) => void }) {
  const qc = useQueryClient();
  const [expected, setExpected] = useState(so.expected_delivery ?? "");
  const [poNumber, setPoNumber] = useState(so.customer_po_number ?? "");
  const [notes, setNotes] = useState(so.notes ?? "");
  const [shipTo, setShipTo] = useState(so.ship_to_address_id ?? "");
  const [agentId, setAgentId] = useState(so.agent_id ?? "");
  const [commission, setCommission] = useState(so.agent_commission_pct != null ? String(Number(so.agent_commission_pct)) : "");
  const [transport, setTransport] = useState(so.transport_name ?? "");
  const [destination, setDestination] = useState(so.destination ?? "");
  const [err, setErr] = useState("");
  const { data: ctx } = useQuery({
    queryKey: ["order-form-context", so.customer_id],
    queryFn: () => api.get("/sales/orders/form-context", { params: { customer_id: so.customer_id } }).then((r) => r.data.data as FormContext),
  });
  const comm = commission.trim() === "" ? null : Number(commission);
  const problem = expected && expected < so.order_date ? "Due date can't be before the create date"
    : so.customer_po_number && !poNumber.trim() ? "The buyer PO number is the order form's number, so it can't be blank"
    : comm != null && !(comm >= 0 && comm <= 100) ? "Commission must be 0–100%" : "";
  const agents = [...(ctx?.agents ?? [])];
  if (so.agent_id && !agents.some((a) => a.id === so.agent_id)) agents.push({ id: so.agent_id, name: so.agent_name ?? "Agent" });
  const mut = useMutation({
    mutationFn: () => api.patch(`/sales/orders/${so.id}`, {
      expected_delivery: expected || null, notes: notes.trim() || null,
      ...(poNumber.trim() ? { customer_po_number: poNumber.trim() } : {}),
      ship_to_address_id: shipTo || null, agent_id: agentId || null, agent_commission_pct: agentId ? comm : null,
      transport_name: transport.trim() || null, destination: destination.trim() || null,
    }),
    onMutate: () => setErr(""),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["doc-sales-order", so.id] }); qc.invalidateQueries({ queryKey: ["sales-orders"] }); onClose(true); },
    onError: (e) => setErr(parseApiError(e, "The order could not be saved.")),
  });
  return (
    <ModalShell onClose={() => onClose(false)} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Edit order form {so.customer_po_number || so.order_number}</h2>
        <button onClick={() => onClose(false)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Buyer PO No.</label>
            <input value={poNumber} maxLength={100} onChange={(e) => setPoNumber(e.target.value)} aria-label="Buyer PO No."
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm" />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Due Date</label>
            <DatePicker value={expected} onChange={setExpected} />
          </div>
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Ship To</label>
            <SearchableSelect
              value={shipTo}
              onChange={setShipTo}
              placeholder="Same as billing"
              options={[
                { value: "", label: "Same as billing" },
                ...(ctx?.addresses ?? []).map((a) => ({
                  value: a.id, label: a.text || "(no address lines)",
                  meta: [a.address_type === "shipping" ? "Shipping" : "Billing", a.state].filter(Boolean).join(" · "),
                })),
              ]}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Agent</label>
            <SearchableSelect
              value={agentId}
              onChange={(v) => { setAgentId(v); if (!v) setCommission(""); }}
              placeholder="Direct (no agent)"
              options={[{ value: "", label: "Direct (no agent)" }, ...agents.map((a) => ({ value: a.id, label: a.name }))]}
            />
          </div>
          <label className="block">
            <span className="text-xs font-medium text-muted-foreground">Commission %</span>
            <input type="number" min="0" max="100" step="0.01" value={commission} disabled={!agentId} onChange={(e) => setCommission(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-50" />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-muted-foreground">Transport</span>
            <input value={transport} maxLength={150} onChange={(e) => setTransport(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm" />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-muted-foreground">Goods To (destination)</span>
            <input value={destination} maxLength={150} onChange={(e) => setDestination(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm" />
          </label>
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm resize-none" />
        </div>
        <p className="text-xs text-muted-foreground">Lines, prices and the tax type can&apos;t be changed once an order form is saved; cancel it and book a new one instead.</p>
        {(problem || err) && <p className="text-xs text-destructive">{problem || err}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => onClose(false)} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem} className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const attachError = useSearchParams().get("attach_error");
  const { can } = usePermissions();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [closing, setClosing] = useState(false);
  const [copyBusy, setCopyBusy] = useState(false);
  const [actionErr, setActionErr] = useState("");
  const [rev, setRev] = useState(0);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["doc-sales-order", id],
    queryFn: () => api.get(`/sales/orders/${id}`).then((r) => r.data.data as SalesOrder),
    retry: retryUnlessClientError,
  });
  const { data: deliveries } = useQuery({
    queryKey: ["so-deliveries", id],
    queryFn: () => api.get("/sales/deliveries", { params: { sales_order_id: id, page_size: 200 } }).then((r) => (r.data.data ?? []) as Delivery[]),
    enabled: !!data,
  });
  const cancel = useMutation({
    mutationFn: () => api.post(`/sales/orders/${id}/cancel`),
    onMutate: () => setActionErr(""),
    onSuccess: () => {
      setConfirmCancel(false);
      qc.invalidateQueries({ queryKey: ["doc-sales-order", id] });
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      setRev((r) => r + 1);
    },
    onError: (e) => { setConfirmCancel(false); setActionErr(parseApiError(e, "The order could not be cancelled.")); },
  });

  const st = data?.status;
  const open = st === "confirmed" || st === "processing" || st === "partial";
  const pending = (data?.items ?? []).reduce((t, l) => t + Math.max(Number(l.quantity) - Number(l.delivered_qty), 0), 0);
  const packedSome = (data?.items ?? []).some((l) => Number(l.delivered_qty) > 0);
  const actions = data && (
    <>
      <button className={btn} disabled={copyBusy} title="The order form for the team, without prices"
        onClick={() => {
          setCopyBusy(true); setActionErr("");
          downloadWorkCopy(id, data.customer_po_number || data.order_number)
            .catch((e) => setActionErr(parseApiError(e, "The work copy could not be made.")))
            .finally(() => setCopyBusy(false));
        }}>
        {copyBusy ? "Preparing…" : "Work Copy"}
      </button>
      {open && (
        <Can perm="sales.edit"><button className={btn} onClick={() => setEditing(true)}>Edit</button></Can>
      )}
      {(st === "confirmed" || st === "processing") && (
        <Can perm="sales.edit">
          {confirmCancel ? (
            <span className="inline-flex items-center gap-2 text-sm">
              Cancel this order?
              <button className={btn} disabled={cancel.isPending} onClick={() => cancel.mutate()}>Yes, cancel it</button>
              <button className={btn} onClick={() => setConfirmCancel(false)}>No</button>
            </span>
          ) : (
            <button className={btn} onClick={() => setConfirmCancel(true)}>Cancel Order</button>
          )}
        </Can>
      )}
      {open && pending > 0 && (
        <Can perm="sales.create">
          <Link href={`/sales/deliveries?order=${id}`} className="inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold text-white bg-[#0049A7] hover:opacity-90">
            Create Packing List
          </Link>
        </Can>
      )}
      {open && pending > 0 && packedSome && (
        <Can perm="sales.edit"><button className={btn} onClick={() => setClosing(true)}>Close the rest</button></Can>
      )}
    </>
  );

  const extra = data && (
    <div className="space-y-3">
      {closing && (
        <CloseRestModal id={id} left={pending} onClose={() => setClosing(false)} onDone={() => {
          setClosing(false);
          qc.invalidateQueries({ queryKey: ["doc-sales-order", id] });
          qc.invalidateQueries({ queryKey: ["sales-orders"] });
          qc.invalidateQueries({ queryKey: ["open-for-packing"] });
          setRev((r) => r + 1);
        }} />
      )}
      {data.closed_short_at && (
        <div role="status" className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          Closed on {formatDate(data.closed_short_at.slice(0, 10))}: what was not packed by then won&apos;t be sent.
          {data.close_reason && <> Reason: {data.close_reason}</>}
        </div>
      )}
      {actionErr && (
        <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <span>{actionErr}</span>
          <button onClick={() => setActionErr("")} aria-label="Dismiss" className="shrink-0"><X className="h-4 w-4" /></button>
        </div>
      )}
      <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
        <span><span className="text-muted-foreground">Buyer PO:</span> {data.customer_po_number || "—"}
          {data.customer_po_quantity ? ` · ${qty(data.customer_po_quantity)} pcs ±${Number(data.po_tolerance_pct ?? 0)}%` : ""}</span>
        <span><span className="text-muted-foreground">Order ref:</span> {data.order_number}</span>
        <span><span className="text-muted-foreground">Ship to:</span> {data.ship_to || "Same as billing"}</span>
        <span><span className="text-muted-foreground">Agent:</span> {data.agent_name
          ? `${data.agent_name}${data.agent_commission_pct != null ? ` (${Number(data.agent_commission_pct)}%)` : ""}` : "Direct"}</span>
        {data.transport_name && <span><span className="text-muted-foreground">Transport:</span> {data.transport_name}</span>}
        {data.destination && <span><span className="text-muted-foreground">Goods to:</span> {data.destination}</span>}
        {data.price_list_name && <span><span className="text-muted-foreground">Price list:</span> {data.price_list_name}</span>}
        <span><span className="text-muted-foreground">Tax:</span> {data.intrastate ? "CGST + SGST" : "IGST"}</span>
        <span><span className="text-muted-foreground">Qty:</span> {qty(data.total_qty)}{Number(data.total_boxes) ? ` · ${qty(data.total_boxes)} boxes` : ""}</span>
        {data.quotation_id && (
          <span><span className="text-muted-foreground">From quotation:</span>{" "}
            <Link href={`/sales/quotations/${data.quotation_id}`} className="text-primary hover:underline">open</Link></span>
        )}
        {data.notes && <span><span className="text-muted-foreground">Notes:</span> {data.notes}</span>}
      </div>
      <div className="rounded-2xl border border-border bg-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/40 text-left text-[11px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">#</th>
              <th className="px-4 py-2.5">Product / SKU</th>
              <th className="px-4 py-2.5">HSN</th>
              <th className="px-4 py-2.5 text-right">Boxes</th>
              <th className="px-4 py-2.5 text-right">Ordered</th>
              <th className="px-4 py-2.5 text-right">Delivered</th>
              <th className="px-4 py-2.5 text-right">Pending</th>
              <th className="px-4 py-2.5 text-right">Price</th>
              <th className="px-4 py-2.5 text-right">Disc %</th>
              <th className="px-4 py-2.5 text-right">GST %</th>
              <th className="px-4 py-2.5 text-right">Line total</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((l, i) => {
              const left = Math.max(Number(l.quantity) - Number(l.delivered_qty), 0);
              return (
                <tr key={l.id} className="border-t border-border">
                  <td className="px-4 py-2.5 text-muted-foreground">{i + 1}</td>
                  <td className="px-4 py-2.5">
                    <div className="font-medium">{l.product_name ?? "—"}</div>
                    {l.sku && <div className="text-xs text-muted-foreground">SKU {l.sku}</div>}
                  </td>
                  <td className="px-4 py-2.5 text-muted-foreground">{l.hsn_code || "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{l.boxes != null ? qty(l.boxes) : "—"}
                    {l.pieces_per_box ? <div className="text-[10px] text-muted-foreground">{l.pieces_per_box}/box</div> : null}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{qty(l.quantity)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{qty(l.delivered_qty)}</td>
                  <td className={`px-4 py-2.5 text-right tabular-nums ${left > 0 && open ? "font-semibold" : "text-muted-foreground"}`}>{qty(left)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">
                    {l.is_free ? <span className="text-emerald-700 font-medium">Free</span> : formatRupees(l.unit_price)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{Number(l.discount_pct) ? `${Number(l.discount_pct)}%` : "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{l.is_free ? "—" : `${Number(l.gst_rate)}%`}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums font-medium">{l.is_free ? "—" : formatRupees(l.total_amount)}
                    {Number(l.order_discount_amount) !== 0 && !l.is_free && (
                      <div className="text-[10px] font-normal text-muted-foreground">
                        {Number(l.order_discount_amount) > 0 ? "after" : "with"} order entries {formatRupees(Math.abs(Number(l.order_discount_amount)))}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot className="border-t border-border text-sm">
            {(data.charges ?? []).length > 0 && (
              <>
                <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">Sub total</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.subtotal)}</td></tr>
                {(data.charges ?? []).map((c) => (
                  <tr key={c.id}>
                    <td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">
                      {c.name}{c.pct != null && !c.coupon_id ? ` (${Number(c.pct)}%)` : ""}
                    </td>
                    <td className={`px-4 py-1.5 text-right tabular-nums ${c.kind === "discount" ? "text-emerald-700" : ""}`}>
                      {c.kind === "discount" ? "− " : "+ "}{formatRupees(c.applied_amount)}
                    </td>
                  </tr>
                ))}
              </>
            )}
            <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">Taxable</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.taxable_amount)}</td></tr>
            {Number(data.igst_amount) > 0 ? (
              <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">IGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.igst_amount)}</td></tr>
            ) : (
              <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">CGST + SGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(Number(data.cgst_amount) + Number(data.sgst_amount))}</td></tr>
            )}
            {Number(data.round_off) !== 0 && (
              <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">Round off</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.round_off)}</td></tr>
            )}
            <tr><td colSpan={10} className="px-4 py-2 text-right font-semibold">Net total</td><td className="px-4 py-2 text-right tabular-nums font-semibold">{formatRupees(data.total_amount)}</td></tr>
            {Number(data.received_amount) > 0 && (
              <tr><td colSpan={10} className="px-4 py-1.5 text-right text-muted-foreground">Received with the order</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.received_amount)}</td></tr>
            )}
          </tfoot>
        </table>
      </div>
      {open && pending > 0 && <ShortagePanel key={`short-${rev}`} id={id} items={data.items} canPlan={can("production.create")} />}
      {can("inventory.value") && <CostMarginPanel key={`cost-${rev}`} id={id} items={data.items} />}
      <div className="rounded-2xl border border-border bg-card px-4 py-3 text-sm">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Packing lists</p>
        {!deliveries ? <p className="text-muted-foreground">Loading…</p>
          : deliveries.length === 0 ? <p className="text-muted-foreground">Nothing packed yet.</p>
          : (
            <ul className="flex flex-wrap gap-x-5 gap-y-1">
              {deliveries.map((d) => (
                <li key={d.id}>
                  <Link href={`/sales/deliveries/${d.id}`} className="text-primary hover:underline">{d.delivery_number}</Link>
                  <span className="text-muted-foreground"> · {formatDate(d.delivery_date)}{d.destination ? ` · to ${d.destination}` : ""} · {d.status}</span>
                </li>
              ))}
            </ul>
          )}
      </div>
      <OrderProformas orderId={id} orderStatus={data.status} orderDate={data.order_date} total={data.total_amount} />
      <div className="rounded-2xl border border-border bg-card px-4 py-3 text-sm">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Buyer&apos;s order</p>
        {attachError && (
          <p role="alert" className="text-xs text-destructive mb-2">
            The order form was saved, but the buyer&apos;s file wasn&apos;t attached: {attachError}. Attach it here.
          </p>
        )}
        <AttachmentList entityType="sales_order" entityId={id} editable={st !== "cancelled" && can("sales.edit")}
          accent="#0049A7" emptyText="No files attached. Attach the buyer's PO (PDF, image, Excel or CSV; up to 20 MB)." />
      </div>
    </div>
  );

  return (
    <>
      {editing && data && <EditModal so={data} onClose={(saved) => { setEditing(false); if (saved) setRev((r) => r + 1); }} />}
      <PdfDocumentPage
        title="Order form"
        number={data ? (data.customer_po_number || data.order_number) : undefined}
        status={data?.status}
        backHref="/sales/orders"
        backLabel="Back to order forms"
        pdfPath={`/documents/sales-orders/${id}/pdf${rev ? `?r=${rev}` : ""}`}
        pdfFields={[{ key: "order_date,date", label: "Order date" }, { key: "due_date", label: "Due date" }, { key: "agent", label: "Agent" }, { key: "transport", label: "Transport" }]}
        downloadName={`OrderForm_${data?.customer_po_number || data?.order_number || id}.pdf`}
        loading={isLoading}
        error={isError}
        errorStatus={errorStatus(error)}
        errorText={isError ? parseApiError(error, "This order form could not be loaded.") : undefined}
        onRetry={() => refetch()}
        actions={actions}
        extra={extra}
        facts={[
          { label: "Customer", value: data?.customer_name },
          { label: "Order date", value: fmtDate(data?.order_date) },
          { label: "Due date", value: fmtDate(data?.expected_delivery) },
          { label: "Total", value: data ? formatRupees(data.total_amount) : null },
        ]}
      />
    </>
  );
}
