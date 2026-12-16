"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { PdfDocumentPage, fmtDate, money } from "@/components/documents/pdf-document-page";

interface CreditNoteDetail {
  credit_note_number: string;
  customer_name: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  credit_note_date: string;
  reason: string | null;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  total_amount: string;
  status: string;
  notes: string | null;
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["fin-credit-notes", id],
    queryFn: () => api.get(`/finance/credit-notes/${id}`).then((r) => r.data.data as CreditNoteDetail),
    retry: retryUnlessClientError,
  });
  const igst = Number(data?.igst_amount ?? 0) > 0;

  return (
    <PdfDocumentPage
      title="Credit note"
      number={data?.credit_note_number}
      status={data?.status}
      backHref="/finance/credit-notes"
      backLabel="Back to credit notes"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This credit note could not be loaded.") : undefined}
      onRetry={() => refetch()}
      pdfPath={`/documents/credit-notes/${id}/pdf`}
      downloadName={`CreditNote_${data?.credit_note_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Customer", value: data?.customer_name },
        { label: "Date", value: fmtDate(data?.credit_note_date) },
        { label: "Against invoice", value: data ? (data.invoice_number ?? "None — credit on account") : null },
        { label: "Total credit", value: money(data?.total_amount) },
      ]}
      extra={
        data ? (
          <div className="rounded-2xl border border-border bg-card px-4 py-3 text-sm space-y-2">
            <div className="flex flex-wrap gap-x-6 gap-y-1">
              {data.invoice_id && (
                <span><span className="text-muted-foreground">Invoice:</span>{" "}
                  <Link href={`/sales/invoices/${data.invoice_id}`} className="text-primary hover:underline">{data.invoice_number ?? "open"}</Link></span>
              )}
              <span><span className="text-muted-foreground">Taxable:</span> {formatRupees(data.taxable_amount)}</span>
              {igst
                ? <span><span className="text-muted-foreground">IGST:</span> {formatRupees(data.igst_amount)}</span>
                : <>
                    <span><span className="text-muted-foreground">CGST:</span> {formatRupees(data.cgst_amount)}</span>
                    <span><span className="text-muted-foreground">SGST:</span> {formatRupees(data.sgst_amount)}</span>
                  </>}
              <span><span className="text-muted-foreground">Total:</span> {formatRupees(data.total_amount)}</span>
            </div>
            <p><span className="text-muted-foreground">Reason:</span> {data.reason || "—"}</p>
            {data.notes && <p className="text-muted-foreground whitespace-pre-line">{data.notes}</p>}
          </div>
        ) : undefined
      }
    />
  );
}
