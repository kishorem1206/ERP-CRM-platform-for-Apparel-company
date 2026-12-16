"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { DatePicker } from "@/components/shared/date-picker";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";

interface SOLine {
  id: string; product_name: string | null; sku: string | null; quantity: string; delivered_qty: string;
  unit_price: string; discount_pct: string; gst_rate: string; total_amount: string;
}
interface SalesOrder {
  id: string; order_number: string; customer_name: string | null; order_date: string; expected_delivery: string | null;
  status: string; total_amount: string; taxable_amount: string; cgst_amount: string; sgst_amount: string; igst_amount: string;
  notes: string | null; quotation_id: string | null; customer_po_number: string | null; customer_po_quantity: string | null;
  po_tolerance_pct: string | null; items: SOLine[];
}
interface Delivery { id: string; delivery_number: string; delivery_date: string; status: string; items: unknown[] }

const btn = "inline-flex items-center gap-2 rounded-xl border border-input px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50";
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

function EditModal({ so, onClose }: { so: SalesOrder; onClose: (saved: boolean) => void }) {
  const qc = useQueryClient();
  const [expected, setExpected] = useState(so.expected_delivery ?? "");
  const [poNumber, setPoNumber] = useState(so.customer_po_number ?? "");
  const [notes, setNotes] = useState(so.notes ?? "");
  const [err, setErr] = useState("");
  const problem = expected && expected < so.order_date ? "Expected delivery can't be before the order date" : "";
  const mut = useMutation({
    mutationFn: () => api.patch(`/sales/orders/${so.id}`, {
      expected_delivery: expected || null, customer_po_number: poNumber.trim() || null, notes: notes.trim() || null,
    }),
    onMutate: () => setErr(""),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["doc-sales-order", so.id] }); qc.invalidateQueries({ queryKey: ["sales-orders"] }); onClose(true); },
    onError: (e) => setErr(parseApiError(e, "The order could not be saved.")),
  });
  return (
    <ModalShell onClose={() => onClose(false)}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Edit {so.order_number}</h2>
        <button onClick={() => onClose(false)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Expected Delivery</label>
            <DatePicker value={expected} onChange={setExpected} />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Buyer PO Number</label>
            <input value={poNumber} maxLength={100} onChange={(e) => setPoNumber(e.target.value)}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm" />
          </div>
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm resize-none" />
        </div>
        <p className="text-xs text-muted-foreground">Lines and prices can&apos;t be changed once an order is placed; cancel it and place a new one instead.</p>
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
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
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
  const actions = data && (
    <>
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
            Create Delivery Challan
          </Link>
        </Can>
      )}
    </>
  );

  const extra = data && (
    <div className="space-y-3">
      {actionErr && (
        <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <span>{actionErr}</span>
          <button onClick={() => setActionErr("")} aria-label="Dismiss" className="shrink-0"><X className="h-4 w-4" /></button>
        </div>
      )}
      <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
        <span><span className="text-muted-foreground">Buyer PO:</span> {data.customer_po_number || "—"}
          {data.customer_po_quantity ? ` · ${qty(data.customer_po_quantity)} pcs ±${Number(data.po_tolerance_pct ?? 0)}%` : ""}</span>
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
                  <td className="px-4 py-2.5 text-right tabular-nums">{qty(l.quantity)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{qty(l.delivered_qty)}</td>
                  <td className={`px-4 py-2.5 text-right tabular-nums ${left > 0 && open ? "font-semibold" : "text-muted-foreground"}`}>{qty(left)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{formatRupees(l.unit_price)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{Number(l.discount_pct) ? `${Number(l.discount_pct)}%` : "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{Number(l.gst_rate)}%</td>
                  <td className="px-4 py-2.5 text-right tabular-nums font-medium">{formatRupees(l.total_amount)}</td>
                </tr>
              );
            })}
          </tbody>
          <tfoot className="border-t border-border text-sm">
            <tr><td colSpan={8} className="px-4 py-1.5 text-right text-muted-foreground">Taxable</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.taxable_amount)}</td></tr>
            {Number(data.igst_amount) > 0 ? (
              <tr><td colSpan={8} className="px-4 py-1.5 text-right text-muted-foreground">IGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.igst_amount)}</td></tr>
            ) : (
              <tr><td colSpan={8} className="px-4 py-1.5 text-right text-muted-foreground">CGST + SGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(Number(data.cgst_amount) + Number(data.sgst_amount))}</td></tr>
            )}
            <tr><td colSpan={8} className="px-4 py-2 text-right font-semibold">Total</td><td className="px-4 py-2 text-right tabular-nums font-semibold">{formatRupees(data.total_amount)}</td></tr>
          </tfoot>
        </table>
      </div>
      <div className="rounded-2xl border border-border bg-card px-4 py-3 text-sm">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Delivery challans</p>
        {!deliveries ? <p className="text-muted-foreground">Loading…</p>
          : deliveries.length === 0 ? <p className="text-muted-foreground">Nothing delivered yet.</p>
          : (
            <ul className="flex flex-wrap gap-x-5 gap-y-1">
              {deliveries.map((d) => (
                <li key={d.id}>
                  <Link href={`/sales/deliveries/${d.id}`} className="text-primary hover:underline">{d.delivery_number}</Link>
                  <span className="text-muted-foreground"> · {formatDate(d.delivery_date)} · {d.status}</span>
                </li>
              ))}
            </ul>
          )}
      </div>
    </div>
  );

  return (
    <>
      {editing && data && <EditModal so={data} onClose={(saved) => { setEditing(false); if (saved) setRev((r) => r + 1); }} />}
      <PdfDocumentPage
        title="Sales order"
        number={data?.order_number}
        status={data?.status}
        backHref="/sales/orders"
        backLabel="Back to sales orders"
        pdfPath={`/documents/sales-orders/${id}/pdf${rev ? `?r=${rev}` : ""}`}
        pdfFields={[{ key: "order_date,date", label: "Order date" }, { key: "expected_delivery", label: "Expected delivery" }, { key: "customer_po", label: "Customer PO" }]}
        downloadName={`SalesOrder_${data?.order_number ?? id}.pdf`}
        loading={isLoading}
        error={isError}
        errorStatus={errorStatus(error)}
        errorText={isError ? parseApiError(error, "This sales order could not be loaded.") : undefined}
        onRetry={() => refetch()}
        actions={actions}
        extra={extra}
        facts={[
          { label: "Customer", value: data?.customer_name },
          { label: "Order date", value: fmtDate(data?.order_date) },
          { label: "Expected delivery", value: fmtDate(data?.expected_delivery) },
          { label: "Total", value: data ? formatRupees(data.total_amount) : null },
        ]}
      />
    </>
  );
}
