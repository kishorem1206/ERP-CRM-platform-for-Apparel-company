"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { PdfDocumentPage, fmtDate, money } from "@/components/documents/pdf-document-page";

interface DebitNoteDetail {
  debit_note_number: string;
  vendor_name: string | null;
  purchase_entry_id: string | null;
  entry_number: string | null;
  debit_note_date: string;
  reason: string | null;
  total_amount: string;
  status: string;
  notes: string | null;
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["fin-debit-notes", id],
    queryFn: () => api.get(`/finance/debit-notes/${id}`).then((r) => r.data.data as DebitNoteDetail),
    retry: retryUnlessClientError,
  });

  return (
    <PdfDocumentPage
      title="Debit note"
      number={data?.debit_note_number}
      status={data?.status}
      backHref="/finance?tab=notes&notes=debit"
      backLabel="Back to debit notes"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This debit note could not be loaded.") : undefined}
      onRetry={() => refetch()}
      pdfPath={`/documents/debit-notes/${id}/pdf`}
      downloadName={`DebitNote_${data?.debit_note_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Vendor", value: data?.vendor_name },
        { label: "Date", value: fmtDate(data?.debit_note_date) },
        { label: "Against GRN", value: data ? (data.entry_number ?? "None — on the vendor's account") : null },
        { label: "Amount", value: money(data?.total_amount) },
      ]}
      extra={
        data ? (
          <div className="rounded-2xl border border-border bg-card px-4 py-3 text-sm space-y-2">
            {data.purchase_entry_id && (
              <p><span className="text-muted-foreground">GRN:</span>{" "}
                <Link href={`/purchase/grn/${data.purchase_entry_id}`} className="text-primary hover:underline">{data.entry_number ?? "open"}</Link></p>
            )}
            <p><span className="text-muted-foreground">Reason:</span> {data.reason || "—"}</p>
            {data.notes && <p className="text-muted-foreground whitespace-pre-line">{data.notes}</p>}
          </div>
        ) : undefined
      }
    />
  );
}
