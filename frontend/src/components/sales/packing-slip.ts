import api from "@/lib/api";

// Downloads the server-generated Packing Slip PDF (ERP Upgrade §4).
export async function downloadPackingSlip(deliveryId: string, deliveryNumber: string) {
  const res = await api.get(`/sales/deliveries/${deliveryId}/packing-slip`, { responseType: "blob" });
  const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
  const disposition = res.headers["content-disposition"] as string | undefined;
  const match = disposition?.match(/filename="?([^"]+)"?/);
  const filename = match?.[1] ?? `PackingSlip_${deliveryNumber}.pdf`;
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}
