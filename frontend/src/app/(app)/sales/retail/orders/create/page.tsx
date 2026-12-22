"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { BillEditor } from "@/components/retail/bill-editor";
import { Can } from "@/lib/permissions";
import type { RetailOrder } from "@/lib/retail";

function OrderForm() {
  const edit = useSearchParams()?.get("edit");
  const existing = useQuery({
    queryKey: ["retail-order", edit],
    queryFn: async () => (await api.get(`/retail/orders/${edit}`)).data.data as RetailOrder,
    enabled: !!edit,
  });
  if (edit && !existing.data) return <p className="text-sm text-muted-foreground">Loading…</p>;
  return <BillEditor mode="order" order={existing.data ?? null} />;
}

export default function RetailOrderCreatePage() {
  return (
    <div className="p-6 lg:p-8 space-y-5">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETAIL / ORDERS</p>
        <h1 className="text-2xl font-bold tracking-tight">Retail Order</h1>
        <p className="text-sm text-muted-foreground mt-1">MRP prices include GST. Stock is held for the order and leaves when it&apos;s packed; coupons and points apply on the invoice.</p>
      </div>
      <Can perm="retail.create">
        <Suspense fallback={null}><OrderForm /></Suspense>
      </Can>
    </div>
  );
}
