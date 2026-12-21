"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";

interface SalesReturnItem {
  id: string;
  product_name: string | null;
  sku?: string | null;
  quantity: string;
  disposition: string;
  unit_cost: string | null;
  total_cost: string | null;
  taxable_amount: string | null;
  notes: string | null;
}
interface ReturnCreditNote {
  id: string;
  credit_note_number: string;
  taxable_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  round_off: string;
  total_amount: string;
  applied_amount: string | null;
  on_account: string;
}
interface SalesReturnDetail {
  return_number: string;
  delivery_id: string | null;
  delivery_number: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  credit_note: ReturnCreditNote | null;
  customer_name: string | null;
  return_date: string;
  status: string;
  reason: string | null;
  notes: string | null;
  items: SalesReturnItem[];
}

const DISPOSITION_LABEL: Record<string, string> = {
  usable_stock: "Usable stock", resale_stock: "Resale stock", scrap: "Scrap", wastage: "Wastage",
};
const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["doc-sales-return", id],
    queryFn: () => api.get(`/sales/returns/${id}`).then((r) => r.data.data as SalesReturnDetail),
    retry: retryUnlessClientError,
  });
  const pieces = (data?.items ?? []).reduce((t, i) => t + Number(i.quantity), 0);
  const restocked = (data?.items ?? []).filter((i) => i.disposition === "usable_stock" || i.disposition === "resale_stock")
    .reduce((t, i) => t + Number(i.total_cost ?? 0), 0);

  return (
    <PdfDocumentPage
      title="Sales return"
      number={data?.return_number}
      status={data?.status}
      backHref="/sales/returns"
      backLabel="Back to sales returns"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This sales return could not be loaded.") : undefined}
      onRetry={() => refetch()}
      pdfPath={`/documents/returns/${id}/pdf`}
      downloadName={`SalesReturn_${data?.return_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Customer", value: data?.customer_name },
        { label: "Return date", value: fmtDate(data?.return_date) },
        { label: "Pieces", value: data ? qty(pieces) : null },
        { label: "Back into stock at", value: data ? formatRupees(restocked) : null },
        ...(data?.credit_note ? [{ label: "Credited", value: formatRupees(data.credit_note.total_amount) }] : []),
        { label: "Reason", value: data?.reason },
      ]}
      extra={
        data ? (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
              {data.invoice_id && (
                <span><span className="text-muted-foreground">Invoice:</span>{" "}
                  <Link href={`/sales/invoices/${data.invoice_id}`} className="text-primary hover:underline">{data.invoice_number ?? "open"}</Link></span>
              )}
              <span><span className="text-muted-foreground">Challan:</span>{" "}
                {data.delivery_id
                  ? <Link href={`/sales/deliveries/${data.delivery_id}`} className="text-primary hover:underline">{data.delivery_number ?? "open"}</Link>
                  : "None"}</span>
              {data.notes && <span className="basis-full text-muted-foreground whitespace-pre-line">{data.notes}</span>}
            </div>
            {data.credit_note && (() => {
              const cn = data.credit_note;
              const tax = Number(cn.cgst_amount) + Number(cn.sgst_amount) + Number(cn.igst_amount);
              const applied = Number(cn.applied_amount ?? cn.total_amount);
              return (
                <section aria-label="Credit note" className="rounded-xl border border-border bg-card px-4 py-3 text-sm space-y-1">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Credit note</p>
                  <p>
                    <Link href={`/finance/credit-notes/${cn.id}`} className="text-primary hover:underline font-medium">{cn.credit_note_number}</Link>
                    {" · "}taxable {formatRupees(cn.taxable_amount)} + {Number(cn.igst_amount) ? "IGST" : "GST"} {formatRupees(tax)}
                    {Number(cn.round_off) ? ` + round off ${formatRupees(cn.round_off)}` : ""} = <span className="font-semibold">{formatRupees(cn.total_amount)}</span>
                  </p>
                  <p className="text-muted-foreground">
                    {applied > 0 ? `${formatRupees(applied)} came off the invoice's balance` : "Nothing was owed on the invoice"}
                    {Number(cn.on_account) > 0 ? `; ${formatRupees(cn.on_account)} is credit on the customer's account.` : "."}
                  </p>
                </section>
              );
            })()}
            <div className="rounded-2xl border border-border bg-card overflow-hidden">
              <div className="px-4 py-3 border-b border-border">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Items</p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-3 py-2 font-medium">Product</th>
                      <th className="text-right px-3 py-2 font-medium">Qty</th>
                      <th className="text-left px-3 py-2 font-medium">Disposition</th>
                      <th className="text-right px-3 py-2 font-medium">Unit Cost</th>
                      <th className="text-right px-3 py-2 font-medium">Total</th>
                      {data.credit_note && <th className="text-right px-3 py-2 font-medium">Credited (taxable)</th>}
                      <th className="text-left px-3 py-2 font-medium">Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((it) => (
                      <tr key={it.id} className="border-t border-border">
                        <td className="px-3 py-2 font-medium">{it.product_name ?? "—"}{it.sku && <div className="text-[11px] text-muted-foreground">SKU {it.sku}</div>}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{qty(it.quantity)}</td>
                        <td className="px-3 py-2">{DISPOSITION_LABEL[it.disposition] ?? it.disposition}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{it.unit_cost != null ? formatRupees(it.unit_cost) : "—"}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{it.total_cost != null ? formatRupees(it.total_cost) : "—"}</td>
                        {data.credit_note && <td className="px-3 py-2 text-right tabular-nums">{it.taxable_amount != null ? formatRupees(it.taxable_amount) : "—"}</td>}
                        <td className="px-3 py-2 text-muted-foreground">{it.notes ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : undefined
      }
    />
  );
}
