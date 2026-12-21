"use client";
import Link from "next/link";
import { useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { localToday } from "@/components/sales/sales-lines";
import { PdfDocumentPage, fmtDate, money } from "@/components/documents/pdf-document-page";
import { EwayBillPanel } from "@/components/sales/eway-bill-panel";
import { InvoiceReturnsList } from "@/components/sales/invoice-return-form";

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
  source?: string | null;
  agent_name?: string | null;
  transport_name?: string | null;
  destination?: string | null;
  lr_number?: string | null;
  lr_date?: string | null;
  lr_amount?: string | null;
  vehicle_number?: string | null;
  bundles?: number | null;
  total_weight_kg?: string | null;
  total_qty?: string | null;
  buyer_pos?: string[];
  packing_lists?: { id: string; delivery_number: string; delivery_date: string; customer_po_number: string | null; qty: string; bundle_weight_kg: string | null }[];
  items?: {
    line_no: number; delivery_number: string | null; product_name: string | null; sku: string | null; hsn_code: string | null;
    quantity: string; unit_price: string; gross_amount: string; discount_pct: string; taxable_amount: string;
    gst_rate: string; total_amount: string; is_free: boolean;
  }[];
  charges?: { name: string; kind: string; applied_amount: string }[];
  eway_bill?: { ewb_no: string; status: string } | null;
}

const num = (v: unknown) => String(Number(v ?? 0));

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const printFailed = useSearchParams().get("print_error");
  // The tax invoice goes in the package with the bank details; the
  // transporter's copy leaves them off.
  const [copy, setCopy] = useState<"tax" | "transport">("tax");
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
      // The e-way bill no. prints on the invoice, so a new one reloads the preview.
      pdfPath={`/documents/invoices/${id}/pdf?format=${copy}${data?.eway_bill ? `&ewb=${data.eway_bill.ewb_no}` : ""}`}
      pdfFields={[{ key: "due_date", label: "Due date" }]}
      downloadName={`${copy === "tax" ? "Invoice" : "Invoice_Transport"}_${data?.invoice_number ?? id}.pdf`}
      actions={
        <div role="radiogroup" aria-label="Print copy" className="inline-flex rounded-lg bg-muted p-0.5">
          {([["tax", "Tax invoice"], ["transport", "Transporter copy"]] as const).map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={copy === v} onClick={() => setCopy(v)}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold ${copy === v ? "bg-card shadow-sm text-foreground" : "text-muted-foreground"}`}>
              {l}
            </button>
          ))}
        </div>
      }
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
            {printFailed && (
              <span role="alert" className="basis-full text-destructive">The invoice was saved, but it could not be printed. Use Download PDF to try again.</span>
            )}
            {data.sales_order_id && (
              <span><span className="text-muted-foreground">Sales order:</span>{" "}
                <Link href={`/sales/orders/${data.sales_order_id}`} className="text-primary hover:underline">{data.sales_order_number ?? "open"}</Link></span>
            )}
            {data.source === "packing_lists" ? (
              <span><span className="text-muted-foreground">Packing lists:</span>{" "}
                {(data.packing_lists ?? []).map((p, i) => (
                  <span key={p.id}>{i > 0 && ", "}<Link href={`/sales/deliveries/${p.id}`} className="text-primary hover:underline">{p.delivery_number}</Link></span>
                ))}</span>
            ) : (
              <span><span className="text-muted-foreground">Packing list:</span>{" "}
                {data.delivery_id
                  ? <Link href={`/sales/deliveries/${data.delivery_id}`} className="text-primary hover:underline">{data.delivery_number ?? "open"}</Link>
                  : "Whole order"}</span>
            )}
            {!!data.buyer_pos?.length && <span><span className="text-muted-foreground">Buyer order no.:</span> {data.buyer_pos.join(", ")}</span>}
            {data.agent_name && <span><span className="text-muted-foreground">Agent:</span> {data.agent_name}</span>}
            {data.transport_name && <span><span className="text-muted-foreground">Transport:</span> {data.transport_name}</span>}
            {data.destination && <span><span className="text-muted-foreground">Goods to:</span> {data.destination}</span>}
            {data.vehicle_number && <span><span className="text-muted-foreground">Vehicle:</span> {data.vehicle_number}</span>}
            {data.lr_number && <span><span className="text-muted-foreground">LR:</span> {data.lr_number}{data.lr_date ? ` · ${fmtDate(data.lr_date)}` : ""}{data.lr_amount ? ` · ${formatRupees(data.lr_amount)}` : ""}</span>}
            {data.bundles != null && <span><span className="text-muted-foreground">Bundles:</span> {data.bundles}{data.total_weight_kg != null ? ` · ${num(data.total_weight_kg)} kg` : ""}</span>}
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
            <EwayBillPanel invoiceId={id} invoiceNumber={data.invoice_number} cancelled={data.status === "cancelled"} />
            <InvoiceReturnsList invoiceId={id} />
            {!!data.items?.length && (
              <div className="basis-full overflow-auto mt-2">
                <table className="w-full min-w-[760px] text-xs" aria-label="Invoice lines">
                  <thead className="text-muted-foreground">
                    <tr className="text-left border-b">
                      <th className="py-1.5 pr-2">#</th><th className="py-1.5 pr-2">PL</th><th className="py-1.5 pr-2">Item</th><th className="py-1.5 pr-2">HSN</th>
                      <th className="py-1.5 pr-2 text-right">Qty</th><th className="py-1.5 pr-2 text-right">Rate</th><th className="py-1.5 pr-2 text-right">Disc %</th>
                      <th className="py-1.5 pr-2 text-right">Taxable</th><th className="py-1.5 pr-2 text-right">GST</th><th className="py-1.5 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((it) => (
                      <tr key={it.line_no} className="border-b last:border-0">
                        <td className="py-1 pr-2">{it.line_no}</td>
                        <td className="py-1 pr-2">{it.delivery_number ?? "—"}</td>
                        <td className="py-1 pr-2">{it.product_name}<span className="text-muted-foreground"> · {it.sku}</span>
                          {it.is_free && <span className="ml-1 rounded bg-emerald-100 text-emerald-800 px-1">Free</span>}</td>
                        <td className="py-1 pr-2">{it.hsn_code ?? "—"}</td>
                        <td className="py-1 pr-2 text-right tabular-nums">{num(it.quantity)}</td>
                        <td className="py-1 pr-2 text-right tabular-nums">{formatRupees(it.unit_price)}</td>
                        <td className="py-1 pr-2 text-right tabular-nums">{Number(it.discount_pct) ? num(it.discount_pct) : "—"}</td>
                        <td className="py-1 pr-2 text-right tabular-nums">{formatRupees(it.taxable_amount)}</td>
                        <td className="py-1 pr-2 text-right tabular-nums">{num(it.gst_rate)}%</td>
                        <td className="py-1 text-right tabular-nums">{formatRupees(it.total_amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!!data.charges?.length && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Other entries: {data.charges.map((c) => `${c.name} ${c.kind === "discount" ? "−" : "+"}${formatRupees(c.applied_amount)}`).join(" · ")}
                  </p>
                )}
              </div>
            )}
          </div>
        ) : null
      }
    />
  );
}
