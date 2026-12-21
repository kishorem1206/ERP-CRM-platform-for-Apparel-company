"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { DatePicker } from "@/components/shared/date-picker";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";

interface QLine {
  id: string; product_name: string | null; sku: string | null; description: string | null;
  quantity: string; unit_price: string; discount_pct: string; gst_rate: string; total_amount: string; sort_order: number;
}
interface Quotation {
  id: string; quotation_number: string; customer_name: string | null; quotation_date: string;
  valid_until: string | null; status: string; total_amount: string; taxable_amount: string;
  cgst_amount: string; sgst_amount: string; igst_amount: string; notes: string | null; terms: string | null;
  converted_order_id: string | null; items: QLine[];
}

const btn = "inline-flex items-center gap-2 rounded-xl border border-input px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50";
const today = () => new Date().toLocaleDateString("en-CA");
const qty = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

function EditModal({ q, onClose }: { q: Quotation; onClose: () => void }) {
  const qc = useQueryClient();
  const [validUntil, setValidUntil] = useState(q.valid_until ?? "");
  const [notes, setNotes] = useState(q.notes ?? "");
  const [terms, setTerms] = useState(q.terms ?? "");
  const [err, setErr] = useState("");
  const problem = validUntil && validUntil < q.quotation_date ? "Valid until can't be before the quotation date" : "";
  const mut = useMutation({
    mutationFn: () => api.patch(`/sales/quotations/${q.id}`, { valid_until: validUntil || null, notes: notes.trim() || null, terms: terms.trim() || null }),
    onMutate: () => setErr(""),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["doc-quotation", q.id] }); qc.invalidateQueries({ queryKey: ["quotations"] }); onClose(); },
    onError: (e) => setErr(parseApiError(e, "The quotation could not be saved.")),
  });
  return (
    <ModalShell onClose={onClose}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Edit {q.quotation_number}</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Valid Until</label>
          <DatePicker value={validUntil} onChange={setValidUntil} />
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Notes</label>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm resize-none" />
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Terms</label>
          <textarea value={terms} onChange={(e) => setTerms(e.target.value)} rows={3} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm resize-none" />
        </div>
        {(problem || err) && <p className="text-xs text-destructive">{problem || err}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem} className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm disabled:opacity-60">
            {mut.isPending ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

function ConvertModal({ q, onClose }: { q: Quotation; onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [orderDate, setOrderDate] = useState(today() < q.quotation_date ? q.quotation_date : today());
  const [expected, setExpected] = useState("");
  const [buyerPo, setBuyerPo] = useState("");
  const [err, setErr] = useState("");
  const problem = !orderDate ? "Pick the order date"
    : orderDate < q.quotation_date ? "The order date can't be before the quotation date"
    : expected && expected < orderDate ? "Due date can't be before the order date" : "";
  const mut = useMutation({
    mutationFn: () => api.post(`/sales/quotations/${q.id}/convert`, {
      order_date: orderDate, expected_delivery: expected || null, customer_po_number: buyerPo.trim() || null,
    }),
    onMutate: () => setErr(""),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["doc-quotation", q.id] });
      qc.invalidateQueries({ queryKey: ["quotations"] });
      qc.invalidateQueries({ queryKey: ["sales-orders"] });
      const soId = res.data?.data?.id;
      if (soId) router.push(`/sales/orders/${soId}`); else onClose();
    },
    onError: (e) => setErr(parseApiError(e, "The quotation could not be converted.")),
  });
  return (
    <ModalShell onClose={onClose}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Convert {q.quotation_number} to an order form</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); if (!problem) mut.mutate(); }}>
        <p className="text-sm text-muted-foreground">
          The order gets this quotation&apos;s {q.items.length} {q.items.length === 1 ? "line" : "lines"} at the quoted prices and tax
          ({Number(q.igst_amount) > 0 ? "IGST, interstate" : "CGST + SGST"}).
        </p>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground">Order Date *</label>
            <DatePicker value={orderDate} onChange={setOrderDate} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Due Date</label>
            <DatePicker value={expected} onChange={setExpected} />
          </div>
          <label className="col-span-2 block">
            <span className="text-xs font-medium text-muted-foreground">Buyer PO No.</span>
            <input value={buyerPo} maxLength={100} onChange={(e) => setBuyerPo(e.target.value)}
              placeholder="The buyer's order number, if you have it"
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm" />
          </label>
        </div>
        {(problem || err) && <p className="text-xs text-destructive">{problem || err}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="submit" disabled={mut.isPending || !!problem} className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm disabled:opacity-60">
            {mut.isPending ? "Creating order…" : "Create Order Form"}
          </button>
        </div>
      </form>
    </ModalShell>
  );
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const [modal, setModal] = useState<"" | "edit" | "convert">("");
  const [confirmReject, setConfirmReject] = useState(false);
  const [actionErr, setActionErr] = useState("");
  const [rev, setRev] = useState(0);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["doc-quotation", id],
    queryFn: () => api.get(`/sales/quotations/${id}`).then((r) => r.data.data as Quotation),
    retry: retryUnlessClientError,
  });
  const act = useMutation({
    mutationFn: (action: "send" | "approve" | "reject") => api.post(`/sales/quotations/${id}/${action}`),
    onMutate: () => setActionErr(""),
    onSuccess: () => {
      setConfirmReject(false);
      qc.invalidateQueries({ queryKey: ["doc-quotation", id] });
      qc.invalidateQueries({ queryKey: ["quotations"] });
      setRev((r) => r + 1);
    },
    onError: (e) => setActionErr(parseApiError(e, "That didn't work. Please try again.")),
  });

  const st = data?.status;
  const open = st === "draft" || st === "sent" || st === "approved";
  const actions = data && (
    <>
      {(st === "draft" || st === "sent") && (
        <Can perm="sales.edit"><button className={btn} onClick={() => setModal("edit")}>Edit</button></Can>
      )}
      {st === "draft" && (
        <Can perm="sales.edit"><button className={btn} disabled={act.isPending} onClick={() => act.mutate("send")}>Mark as Sent</button></Can>
      )}
      {(st === "draft" || st === "sent") && (
        <Can perm="sales.approve"><button className={btn} disabled={act.isPending} onClick={() => act.mutate("approve")}>Approve</button></Can>
      )}
      {open && (
        <Can perm="sales.approve">
          {confirmReject ? (
            <span className="inline-flex items-center gap-2 text-sm">
              Mark as rejected?
              <button className={btn} disabled={act.isPending} onClick={() => act.mutate("reject")}>Yes</button>
              <button className={btn} onClick={() => setConfirmReject(false)}>No</button>
            </span>
          ) : (
            <button className={btn} onClick={() => setConfirmReject(true)}>Reject</button>
          )}
        </Can>
      )}
      {open && (
        <Can perm="sales.create">
          <button className="inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold text-white bg-[#0F78FF] hover:opacity-90" onClick={() => setModal("convert")}>
            Convert to Order
          </button>
        </Can>
      )}
      {data.converted_order_id && (
        <Link href={`/sales/orders/${data.converted_order_id}`} className={btn}>View Sales Order</Link>
      )}
    </>
  );

  const lines = [...(data?.items ?? [])].sort((a, b) => a.sort_order - b.sort_order);
  const extra = data && (
    <div className="space-y-3">
      {actionErr && (
        <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <span>{actionErr}</span>
          <button onClick={() => setActionErr("")} aria-label="Dismiss" className="shrink-0"><X className="h-4 w-4" /></button>
        </div>
      )}
      <div className="rounded-2xl border border-border bg-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/40 text-left text-[11px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">#</th>
              <th className="px-4 py-2.5">Product / SKU</th>
              <th className="px-4 py-2.5 text-right">Qty</th>
              <th className="px-4 py-2.5 text-right">Price</th>
              <th className="px-4 py-2.5 text-right">Disc %</th>
              <th className="px-4 py-2.5 text-right">GST %</th>
              <th className="px-4 py-2.5 text-right">Line total</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={l.id} className="border-t border-border">
                <td className="px-4 py-2.5 text-muted-foreground">{i + 1}</td>
                <td className="px-4 py-2.5">
                  <div className="font-medium">{l.product_name ?? "—"}</div>
                  <div className="text-xs text-muted-foreground">{[l.sku && `SKU ${l.sku}`, l.description].filter(Boolean).join(" · ")}</div>
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums">{qty(l.quantity)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{formatRupees(l.unit_price)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{Number(l.discount_pct) ? `${Number(l.discount_pct)}%` : "—"}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{Number(l.gst_rate)}%</td>
                <td className="px-4 py-2.5 text-right tabular-nums font-medium">{formatRupees(l.total_amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="border-t border-border text-sm">
            <tr><td colSpan={6} className="px-4 py-1.5 text-right text-muted-foreground">Taxable</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.taxable_amount)}</td></tr>
            {Number(data.igst_amount) > 0 ? (
              <tr><td colSpan={6} className="px-4 py-1.5 text-right text-muted-foreground">IGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(data.igst_amount)}</td></tr>
            ) : (
              <tr><td colSpan={6} className="px-4 py-1.5 text-right text-muted-foreground">CGST + SGST</td><td className="px-4 py-1.5 text-right tabular-nums">{formatRupees(Number(data.cgst_amount) + Number(data.sgst_amount))}</td></tr>
            )}
            <tr><td colSpan={6} className="px-4 py-2 text-right font-semibold">Total</td><td className="px-4 py-2 text-right tabular-nums font-semibold">{formatRupees(data.total_amount)}</td></tr>
          </tfoot>
        </table>
      </div>
    </div>
  );

  return (
    <>
      {modal === "edit" && data && <EditModal q={data} onClose={() => { setModal(""); setRev((r) => r + 1); }} />}
      {modal === "convert" && data && <ConvertModal q={data} onClose={() => setModal("")} />}
      <PdfDocumentPage
        title="Quotation"
        number={data?.quotation_number}
        status={data?.status}
        backHref="/sales/quotations"
        backLabel="Back to quotations"
        pdfPath={`/documents/quotations/${id}/pdf${rev ? `?r=${rev}` : ""}`}
        pdfFields={[{ key: "date", label: "Quotation date" }, { key: "valid_until", label: "Valid until" }]}
        downloadName={`Quotation_${data?.quotation_number ?? id}.pdf`}
        loading={isLoading}
        error={isError}
        errorStatus={errorStatus(error)}
        errorText={isError ? parseApiError(error, "This quotation could not be loaded.") : undefined}
        onRetry={() => refetch()}
        actions={actions}
        extra={extra}
        facts={[
          { label: "Customer", value: data?.customer_name },
          { label: "Date", value: fmtDate(data?.quotation_date) },
          { label: "Valid until", value: fmtDate(data?.valid_until) },
          { label: "Total", value: data ? formatRupees(data.total_amount) : null },
        ]}
      />
    </>
  );
}
