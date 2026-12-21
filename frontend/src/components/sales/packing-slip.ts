import api from "@/lib/api";

/** Downloads a server-made PDF under the name the server gives it. */
export async function downloadPdf(path: string, fallbackName: string) {
  const res = await api.get(path, { responseType: "blob" });
  const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
  const disposition = res.headers["content-disposition"] as string | undefined;
  const match = disposition?.match(/filename="?([^"]+)"?/);
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = match?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

// The printed Packing List of a packing list (delivery).
export function downloadPackingSlip(deliveryId: string, deliveryNumber: string) {
  return downloadPdf(`/sales/deliveries/${deliveryId}/packing-slip`, `PackingList_${deliveryNumber}.pdf`);
}

// The order form for the team, without prices.
export function downloadWorkCopy(orderId: string, ref: string) {
  return downloadPdf(`/sales/orders/${orderId}/work-copy`, `WorkCopy_${ref}.pdf`);
}
