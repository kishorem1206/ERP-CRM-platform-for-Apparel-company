"use client";
import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Receipt, X, XCircle } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";
import { InvoiceFromPacking } from "@/components/retail/invoice-from-packing";
import { RETAIL_ACCENT, packingStatusLabel, rupees, type RetailPackingList } from "@/lib/retail";

const actionCls = "inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50";
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

function CancelModal({ pl, onClose }: { pl: RetailPackingList; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function go() {
    setError("");
    if (reason.trim().length < 3) return setError("Give a reason (at least 3 letters).");
    setBusy(true);
    try {
      await api.post(`/retail/packing-lists/${pl.id}/cancel`, { reason: reason.trim() });
      ["retail-packing-list", "retail-packing-lists", "retail-order", "retail-orders"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      onClose();
    } catch (e) { setError(parseApiError(e, "Could not cancel.")); } finally { setBusy(false); }
  }
  return (
    <ModalShell maxWidth="max-w-sm" onClose={onClose}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold">Cancel {pl.packing_number}</h2>
        <button onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-5 space-y-3">
        <p className="text-sm text-muted-foreground">The {qty(pl.total_qty)} pieces go back into stock at their cost, and can be packed again on {pl.order_number}.</p>
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason" aria-label="Reason"
          className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-2 px-5 py-4 border-t">
        <button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Back</button>
        <button onClick={go} disabled={busy} className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-destructive disabled:opacity-50">{busy ? "Saving…" : "Cancel packing list"}</button>
      </div>
    </ModalShell>
  );
}

export default function RetailPackingListPage() {
  const { id } = useParams<{ id: string }>();
  const [dialog, setDialog] = useState<"" | "cancel" | "invoice">("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["retail-packing-list", id],
    queryFn: async () => (await api.get(`/retail/packing-lists/${id}`)).data.data as RetailPackingList,
  });
  return (
    <>
      {data && dialog === "cancel" && <CancelModal pl={data} onClose={() => setDialog("")} />}
      {data && dialog === "invoice" && <InvoiceFromPacking lists={[data]} onClose={() => setDialog("")} />}
      <PdfDocumentPage
        title="Retail packing list"
        number={data?.packing_number}
        status={data ? packingStatusLabel(data.status) : undefined}
        backHref="/sales/retail/packing-lists"
        backLabel="Back to retail packing lists"
        pdfPath={`/documents/retail-packing-lists/${id}/pdf${data ? `?v=${data.status}` : ""}`}
        downloadName={`RetailPackingList_${data?.packing_number ?? id}.pdf`}
        loading={isLoading}
        error={isError}
        errorStatus={(error as { response?: { status?: number } } | null)?.response?.status}
        onRetry={() => refetch()}
        facts={[
          { label: "Customer", value: data ? `${data.customer_name ?? ""} · ${data.customer_mobile ?? ""}` : null },
          { label: "Order", value: data?.order_number },
          { label: "Date", value: fmtDate(data?.packing_date) },
          { label: "Pieces", value: data ? qty(data.total_qty) : null },
          { label: "Value", value: data ? rupees(data.value, 0) : null },
          { label: "Transport", value: data ? [data.transporter, data.lr_number && `LR ${data.lr_number}`, data.vehicle_number].filter(Boolean).join(" · ") || "—" : null },
        ]}
        actions={
          <Can perm="retail.create">
            {data?.status === "packed" && (
              <>
                <button className={actionCls} style={{ color: RETAIL_ACCENT }} onClick={() => setDialog("invoice")}><Receipt className="h-4 w-4" /> Make invoice</button>
                <button className={`${actionCls} text-destructive`} onClick={() => setDialog("cancel")}><XCircle className="h-4 w-4" /> Cancel</button>
              </>
            )}
          </Can>
        }
        extra={data && (
          <>
            <p className="text-sm">Packed against <Link className="font-semibold underline" href={`/sales/retail/orders/${data.order_id}`}>{data.order_number}</Link></p>
            {data.invoice_id && (
              <p className="text-sm">Invoiced as <Link className="font-semibold underline" href={`/sales/retail/invoices/${data.invoice_id}`}>{data.invoice_number}</Link></p>
            )}
            {data.cancel_reason && <p className="rounded-xl border border-border bg-muted/40 px-4 py-3 text-sm">Cancelled: {data.cancel_reason}</p>}
          </>
        )}
      />
    </>
  );
}
