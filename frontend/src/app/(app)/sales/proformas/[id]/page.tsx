"use client";
import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";
import { CancelProformaDialog, MODE_LABEL, Proforma, RecordAdvanceDialog } from "@/components/sales/proformas";

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { can } = usePermissions();
  const [recording, setRecording] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const { data, isLoading, isError, error, refetch, dataUpdatedAt } = useQuery({
    queryKey: ["proforma", id],
    queryFn: () => api.get(`/sales/proformas/${id}`).then((r) => r.data.data as Proforma),
    retry: retryUnlessClientError,
  });
  const live = data?.status === "issued";
  const tax = data ? Number(data.cgst_amount) + Number(data.sgst_amount) + Number(data.igst_amount) : 0;

  const actions = data && live ? (
    <>
      {can("finance.create") && (
        <button type="button" onClick={() => setRecording(true)}
          className="rounded-lg px-3 py-1.5 text-sm font-medium text-white" style={{ background: "#0049A7" }}>Record advance</button>
      )}
      {can("sales.edit") && (
        <button type="button" onClick={() => setCancelling(true)}
          className="rounded-lg border border-input px-3 py-1.5 text-sm hover:bg-muted">Cancel proforma</button>
      )}
    </>
  ) : undefined;

  const extra = data ? (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
        <span><span className="text-muted-foreground">Order form:</span>{" "}
          <Link href={`/sales/orders/${data.sales_order_id}`} className="text-primary hover:underline">{data.customer_po_number || data.order_number}</Link></span>
        <span><span className="text-muted-foreground">Taxable:</span> {formatRupees(data.taxable_amount)}</span>
        <span><span className="text-muted-foreground">{Number(data.igst_amount) ? "IGST" : "GST"}:</span> {formatRupees(tax)}</span>
        {Number(data.round_off) !== 0 && <span><span className="text-muted-foreground">Round off:</span> {formatRupees(data.round_off)}</span>}
        {data.status === "cancelled" && <span className="text-destructive font-medium">Cancelled: {data.cancel_reason}</span>}
        {data.notes && <span className="basis-full text-muted-foreground whitespace-pre-line">{data.notes}</span>}
      </div>
      <section aria-label="Advances" className="rounded-2xl border border-border bg-card overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Money received on the order form</p>
          <p className="text-xs text-muted-foreground">{formatRupees(data.received_on_order)} of {formatRupees(data.total_amount)} · against this proforma {formatRupees(data.received_here)}</p>
        </div>
        {data.advances.length === 0 ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">Nothing received yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs" aria-label="Receipts">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left px-3 py-2 font-medium">Receipt</th>
                  <th className="text-left px-3 py-2 font-medium">Date</th>
                  <th className="text-left px-3 py-2 font-medium">Mode</th>
                  <th className="text-left px-3 py-2 font-medium">Account / ref.</th>
                  <th className="text-left px-3 py-2 font-medium">Against</th>
                  <th className="text-right px-3 py-2 font-medium">Amount</th>
                  <th className="text-right px-3 py-2 font-medium">On invoices</th>
                </tr>
              </thead>
              <tbody>
                {data.advances.map((a) => (
                  <tr key={a.payment_id} className="border-t border-border">
                    <td className="px-3 py-2 font-medium">{a.payment_number}</td>
                    <td className="px-3 py-2">{formatDate(a.payment_date)}</td>
                    <td className="px-3 py-2">{MODE_LABEL[a.payment_mode] ?? a.payment_mode}</td>
                    <td className="px-3 py-2 text-muted-foreground">{[a.bank_account, a.reference].filter(Boolean).join(" · ") || "—"}</td>
                    <td className="px-3 py-2">{a.proforma_number ?? "Order form"}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatRupees(a.amount)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatRupees(a.applied)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  ) : undefined;

  return (
    <>
      {recording && data && <RecordAdvanceDialog pf={data} onClose={() => setRecording(false)} />}
      {cancelling && data && <CancelProformaDialog pf={data} onClose={() => setCancelling(false)} />}
      <PdfDocumentPage
        title="Proforma invoice"
        number={data?.proforma_number}
        status={data?.status}
        backHref="/sales/proformas"
        backLabel="Back to proformas"
        errorStatus={errorStatus(error)}
        errorText={isError ? parseApiError(error, "This proforma could not be loaded.") : undefined}
        onRetry={() => refetch()}
        pdfPath={`/documents/proformas/${id}/pdf?r=${dataUpdatedAt}`}
        pdfFields={[{ key: "valid_until", label: "Valid until" }]}
        downloadName={`Proforma_${data?.proforma_number ?? id}.pdf`}
        loading={isLoading}
        error={isError}
        actions={actions}
        extra={extra}
        facts={[
          { label: "Customer", value: data?.customer_name },
          { label: "Date", value: fmtDate(data?.proforma_date) },
          { label: "Valid until", value: fmtDate(data?.valid_until) },
          { label: "Total", value: data ? formatRupees(data.total_amount) : null },
          { label: "Advance asked", value: data?.advance_requested ? formatRupees(data.advance_requested) : null },
          { label: "Received", value: data ? formatRupees(data.received_on_order) : null },
        ]}
      />
    </>
  );
}
