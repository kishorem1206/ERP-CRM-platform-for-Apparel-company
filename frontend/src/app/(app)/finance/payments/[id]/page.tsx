"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { PdfDocumentPage, fmtDate, money } from "@/components/documents/pdf-document-page";

const MODE_LABEL: Record<string, string> = {
  neft: "NEFT", rtgs: "RTGS", upi: "UPI", cheque: "Cheque", cash: "Cash", other: "Other",
};

interface PaymentDetail {
  payment_number: string;
  customer_name: string | null;
  payment_date: string;
  amount: string;
  payment_mode: string;
  reference: string | null;
  bank_account: string | null;
  notes: string | null;
  status: string;
  applied_amount: string;
  advance_amount: string;
  discount_amount?: string;
  allocations: { id: string; kind?: string; invoice_id: string | null; invoice_number: string | null; allocated_amount: string; discount_amount?: string }[];
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["fin-payments", id],
    queryFn: () => api.get(`/finance/payments/${id}`).then((r) => r.data.data as PaymentDetail),
    retry: retryUnlessClientError,
  });

  return (
    <PdfDocumentPage
      title="Payment receipt"
      number={data?.payment_number}
      status={data?.status}
      backHref="/finance?tab=bill-to-bill"
      backLabel="Back to Bill to Bill"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This receipt could not be loaded.") : undefined}
      onRetry={() => refetch()}
      pdfPath={`/documents/payments/${id}/pdf`}
      downloadName={`PaymentReceipt_${data?.payment_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Customer", value: data?.customer_name },
        { label: "Received on", value: fmtDate(data?.payment_date) },
        { label: "Mode", value: data ? (MODE_LABEL[data.payment_mode] ?? data.payment_mode) : null },
        { label: "Reference", value: data ? (data.reference || "—") : null },
        { label: "Amount", value: money(data?.amount) },
        { label: "Advance (not applied)", value: money(data?.advance_amount) },
      ]}
      extra={
        data ? (
          <div className="rounded-2xl border border-border bg-card overflow-hidden">
            <div className="px-4 py-3 border-b border-border flex flex-wrap gap-x-6 gap-y-1 text-sm">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground self-center">Applied to bills</p>
              {data.bank_account && <span><span className="text-muted-foreground">Received into:</span> {data.bank_account}</span>}
            </div>
            {data.allocations.length === 0 ? (
              <p className="px-4 py-3 text-sm text-muted-foreground">Not applied to any invoice; the whole amount is an advance.</p>
            ) : (
              <table className="w-full text-sm">
                <tbody>
                  {data.allocations.map((a) => (
                    <tr key={a.id} className="border-t border-border first:border-t-0">
                      <td className="px-4 py-2">
                        {a.kind === "opening" || !a.invoice_id ? "Opening balance" : (
                          <Link href={`/sales/invoices/${a.invoice_id}`} className="text-primary hover:underline">{a.invoice_number ?? "Invoice"}</Link>
                        )}
                        {Number(a.discount_amount) > 0 && (
                          <span className="block text-xs text-muted-foreground">Settlement discount {formatRupees(a.discount_amount)} (credit note)</span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">{formatRupees(a.allocated_amount)}</td>
                    </tr>
                  ))}
                  <tr className="border-t border-border font-medium">
                    <td className="px-4 py-2">Applied</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatRupees(data.applied_amount)}</td>
                  </tr>
                </tbody>
              </table>
            )}
            {data.notes && <p className="px-4 py-3 border-t border-border text-sm text-muted-foreground whitespace-pre-line">{data.notes}</p>}
          </div>
        ) : undefined
      }
    />
  );
}
