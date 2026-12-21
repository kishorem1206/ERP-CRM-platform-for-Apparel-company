"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { localToday } from "@/components/sales/sales-lines";
import { PdfDocumentPage, fmtDate, money } from "@/components/documents/pdf-document-page";

interface InvoiceDetail {
  invoice_number: string;
  customer_name: string | null;
  sales_order_id: string | null;
  sales_order_number: string | null;
  delivery_id: string | null;
  delivery_number: string | null;
  invoice_date: string;
  due_date: string | null;
  status: string;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  round_off?: string;
  total_amount: string;
  paid_amount: string;
  balance_amount: string;
  credited_amount: string;
  notes: string | null;
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["doc-invoice", id],
    queryFn: () => api.get(`/sales/invoices/${id}`).then((r) => r.data.data as InvoiceDetail),
    retry: retryUnlessClientError,
  });

  const overdue = !!data && data.status !== "cancelled" && Number(data.balance_amount) > 0
    && !!data.due_date && data.due_date < localToday();
  const igst = Number(data?.igst_amount ?? 0) > 0;

  return (
    <PdfDocumentPage
      title="Invoice"
      number={data?.invoice_number}
      status={overdue ? "overdue" : data?.status}
      backHref="/sales/invoices"
      backLabel="Back to invoices"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This invoice could not be loaded.") : undefined}
      onRetry={() => refetch()}
      pdfPath={`/documents/invoices/${id}/pdf`}
      pdfFields={[{ key: "due_date", label: "Due date" }]}
      downloadName={`Invoice_${data?.invoice_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Customer", value: data?.customer_name },
        { label: "Invoice date", value: fmtDate(data?.invoice_date) },
        { label: "Due date", value: data ? (fmtDate(data.due_date) ?? "—") : null },
        { label: "Total", value: money(data?.total_amount) },
        ...(Number(data?.credited_amount ?? 0) > 0 ? [{ label: "Credit notes", value: money(data?.credited_amount) }] : []),
        { label: "Paid", value: money(data?.paid_amount) },
        { label: "Balance due", value: money(data?.balance_amount) },
      ]}
      extra={
        data ? (
          <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
            {data.sales_order_id && (
              <span><span className="text-muted-foreground">Sales order:</span>{" "}
                <Link href={`/sales/orders/${data.sales_order_id}`} className="text-primary hover:underline">{data.sales_order_number ?? "open"}</Link></span>
            )}
            <span><span className="text-muted-foreground">Challan:</span>{" "}
              {data.delivery_id
                ? <Link href={`/sales/deliveries/${data.delivery_id}`} className="text-primary hover:underline">{data.delivery_number ?? "open"}</Link>
                : "Whole order"}</span>
            <span><span className="text-muted-foreground">Taxable:</span> {formatRupees(data.taxable_amount)}</span>
            {igst
              ? <span><span className="text-muted-foreground">IGST:</span> {formatRupees(data.igst_amount)}</span>
              : <>
                  <span><span className="text-muted-foreground">CGST:</span> {formatRupees(data.cgst_amount)}</span>
                  <span><span className="text-muted-foreground">SGST:</span> {formatRupees(data.sgst_amount)}</span>
                </>}
            {Number(data.round_off ?? 0) !== 0 && <span><span className="text-muted-foreground">Round off:</span> {formatRupees(data.round_off)}</span>}
            {overdue && <span className="text-destructive font-medium">Overdue since {fmtDate(data.due_date)}</span>}
            {data.notes && <span className="basis-full text-muted-foreground whitespace-pre-line">{data.notes}</span>}
          </div>
        ) : null
      }
    />
  );
}
