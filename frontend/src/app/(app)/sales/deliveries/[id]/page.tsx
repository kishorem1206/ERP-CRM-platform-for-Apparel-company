"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import api from "@/lib/api";
import { errorStatus, parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { downloadPackingSlip } from "@/components/sales/packing-slip";
import { PdfDocumentPage, fmtDate } from "@/components/documents/pdf-document-page";

interface DeliveryItem {
  id: string;
  product_name: string | null;
  sku: string | null;
  size_name: string | null;
  colour_name: string | null;
  lot_number: string | null;
  quantity: string;
  unit_price: string;
  returnable: boolean;
  weight_kg: string | null;
  returned_qty: string;
}
interface SalesReturn {
  id: string;
  return_number: string;
  return_date: string;
  status: string;
  reason: string | null;
}
interface DeliveryDetail {
  delivery_number: string;
  sales_order_id: string;
  sales_order_number: string | null;
  carton_count: number | null;
  package_count: number | null;
  gross_weight: string | null;
  net_weight: string | null;
  customer_name: string | null;
  status: string;
  delivery_date: string;
  transporter: string | null;
  lr_number: string | null;
  vehicle_number: string | null;
  purpose: string;
  items: DeliveryItem[];
  returns: SalesReturn[];
}

const PURPOSE_LABEL: Record<string, string> = {
  sale: "Sale", sample: "Sample", job_work_return: "Job-work return",
  branch_transfer: "Branch transfer", other: "Other",
};

const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const [slipErr, setSlipErr] = useState("");
  const [slipBusy, setSlipBusy] = useState(false);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["doc-delivery", id],
    queryFn: () => api.get(`/sales/deliveries/${id}`).then((r) => r.data.data as DeliveryDetail),
    retry: retryUnlessClientError,
  });

  return (
    <PdfDocumentPage
      title="Delivery challan"
      number={data?.delivery_number}
      status={data?.status}
      backHref="/sales/deliveries"
      backLabel="Back to delivery challans"
      errorStatus={errorStatus(error)}
      errorText={isError ? parseApiError(error, "This delivery challan could not be loaded.") : undefined}
      onRetry={() => refetch()}
      actions={data && (
        <button
          className="inline-flex items-center gap-2 rounded-xl border border-input px-4 py-2 text-sm font-semibold hover:bg-muted disabled:opacity-50"
          disabled={slipBusy}
          onClick={() => {
            setSlipErr(""); setSlipBusy(true);
            downloadPackingSlip(id, data.delivery_number)
              .catch((e) => setSlipErr(parseApiError(e, "The packing slip could not be made.")))
              .finally(() => setSlipBusy(false));
          }}
        >
          <Printer className="h-4 w-4" /> {slipBusy ? "Preparing…" : "Packing Slip"}
        </button>
      )}
      pdfPath={`/documents/deliveries/${id}/pdf`}
      pdfFields={[{ key: "dispatch_date", label: "Dispatch date" }]}
      downloadName={`DeliveryChallan_${data?.delivery_number ?? id}.pdf`}
      loading={isLoading}
      error={isError}
      facts={[
        { label: "Customer", value: data?.customer_name },
        { label: "Dispatch date", value: fmtDate(data?.delivery_date) },
        { label: "Purpose", value: data ? (PURPOSE_LABEL[data.purpose] ?? data.purpose) : null },
        { label: "Transporter", value: data?.transporter },
        { label: "LR / Vehicle", value: [data?.lr_number, data?.vehicle_number].filter(Boolean).join(" · ") || null },
      ]}
      extra={
        data ? (
          <div className="space-y-4">
            {slipErr && <p role="alert" className="text-sm text-destructive">{slipErr}</p>}
            <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
              <span><span className="text-muted-foreground">Sales order:</span>{" "}
                <Link href={`/sales/orders/${data.sales_order_id}`} className="text-primary hover:underline">{data.sales_order_number ?? "open"}</Link></span>
              {(data.carton_count != null || data.package_count != null) && (
                <span><span className="text-muted-foreground">Packing:</span>{" "}
                  {[data.carton_count != null && `${data.carton_count} cartons`, data.package_count != null && `${data.package_count} packages`].filter(Boolean).join(", ")}</span>
              )}
              {(data.gross_weight || data.net_weight) && (
                <span><span className="text-muted-foreground">Weight:</span>{" "}
                  {[data.gross_weight && `gross ${qty(data.gross_weight)} kg`, data.net_weight && `net ${qty(data.net_weight)} kg`].filter(Boolean).join(", ")}</span>
              )}
            </div>
            <div className="rounded-2xl border border-border bg-card overflow-hidden">
              <div className="px-4 py-3 border-b border-border">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Items</p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-3 py-2 font-medium">Product</th>
                      <th className="text-left px-3 py-2 font-medium">Size / Colour</th>
                      <th className="text-left px-3 py-2 font-medium">Lot</th>
                      <th className="text-right px-3 py-2 font-medium">Qty</th>
                      <th className="text-right px-3 py-2 font-medium">Weight</th>
                      <th className="text-right px-3 py-2 font-medium">Returned</th>
                      <th className="text-left px-3 py-2 font-medium">Returnable</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((it) => (
                      <tr key={it.id} className="border-t border-border">
                        <td className="px-3 py-2 font-medium">{it.product_name ?? "—"}{it.sku ? ` (${it.sku})` : ""}</td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {[it.size_name, it.colour_name].filter(Boolean).join(" · ") || "—"}
                        </td>
                        <td className="px-3 py-2 text-muted-foreground">{it.lot_number ?? "—"}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{qty(it.quantity)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{it.weight_kg ? `${qty(it.weight_kg)} kg` : "—"}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{Number(it.returned_qty) > 0 ? qty(it.returned_qty) : "—"}</td>
                        <td className="px-3 py-2">{it.returnable ? "Yes" : "No"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {data.returns.length > 0 && (
              <div className="rounded-2xl border border-border bg-card overflow-hidden">
                <div className="px-4 py-3 border-b border-border">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Linked Returns</p>
                </div>
                <div className="divide-y divide-border">
                  {data.returns.map((r) => (
                    <Link
                      key={r.id} href={`/sales/returns/${r.id}`}
                      className="flex items-center justify-between px-4 py-2.5 text-sm hover:bg-muted/50"
                    >
                      <span className="font-medium">{r.return_number}</span>
                      <span className="text-muted-foreground">{fmtDate(r.return_date)}</span>
                      <span className="text-muted-foreground">{r.reason ?? "—"}</span>
                    </Link>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : undefined
      }
    />
  );
}
