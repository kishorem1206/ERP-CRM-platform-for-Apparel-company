"use client";
// "Import buyer order": read the buyer's order (CSV or .xlsx) into order
// form lines. The server matches each row to an SKU, or says why it couldn't;
// nothing is saved until the order form is.
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { FileUp, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatRupees } from "@/lib/format";
import { ModalShell } from "@/components/shared/modal-shell";

export interface ImportedLine {
  row: number; product_id: string; variant_id: string | null; sku: string | null; product_name: string;
  colour_name: string | null; size_name: string | null; unit_id: string | null; hsn_code: string | null;
  gst_rate: string | null; quantity: string; rate: string; rate_source: string; file_rate: string | null;
  pieces_per_box: number | null;
}
interface Preview {
  po_number: string | null; po_date: string | null; po_taken: boolean; rows_read: number; total_qty: string;
  lines: ImportedLine[]; unmatched: { row: number; text: string; reason: string }[];
}
export interface ImportChoice {
  lines: ImportedLine[];
  useBuyerRates: boolean;
  poNumber: string | null;
  poDate: string | null;
  file: File | null;
}

const num = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

export function OrderImport({
  customerId, priceListId, orderDate, currentPo, accent, onAdd, onClose,
}: {
  customerId: string; priceListId: string; orderDate: string; currentPo: string; accent: string;
  onAdd: (choice: ImportChoice) => void; onClose: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [data, setData] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [usePo, setUsePo] = useState(false);
  const [useDate, setUseDate] = useState(false);
  const [buyerRates, setBuyerRates] = useState(false);
  const [attach, setAttach] = useState(true);

  const read = useMutation({
    mutationFn: async (f: File) => {
      const fd = new FormData();
      fd.append("file", f);
      if (customerId) fd.append("customer_id", customerId);
      if (priceListId) fd.append("price_list_id", priceListId);
      if (orderDate) fd.append("order_date", orderDate);
      return (await api.post("/sales/orders/import-preview", fd, { headers: { "Content-Type": "multipart/form-data" } })).data.data as Preview;
    },
    onMutate: () => { setError(""); setData(null); },
    onSuccess: (d) => {
      setData(d);
      setUsePo(!!d.po_number && !currentPo.trim() && !d.po_taken);
      setUseDate(false);
    },
    onError: (e) => setError(parseApiError(e, "The file could not be read.")),
  });

  const template = async () => {
    try {
      const blob = (await api.get("/sales/orders/import-template", { responseType: "blob" })).data as Blob;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = "buyer-order-template.csv"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      setError(parseApiError(e, "The template could not be downloaded."));
    }
  };

  const hasBuyerRates = !!data?.lines.some((l) => l.file_rate != null);
  const differs = data?.lines.filter((l) => l.file_rate != null && Number(l.file_rate) !== Number(l.rate)).length ?? 0;

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-4xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">Import buyer order</h2>
        <button type="button" onClick={onClose} aria-label="Close import" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-5 space-y-4">
        <p className="text-xs text-muted-foreground">
          Upload the buyer&apos;s order as Excel (.xlsx) or CSV, up to 5 MB. It needs a <b>Qty</b> column and an <b>SKU</b> column,
          or <b>Product</b> with <b>Colour</b> and <b>Size</b>. A PO number and date above the table are picked up too.{" "}
          <button type="button" onClick={template} className="text-primary hover:underline">Download the template</button>
        </p>
        <label className="flex items-center gap-3 rounded border border-dashed border-input px-4 py-3 cursor-pointer hover:bg-muted/40">
          <FileUp className="h-5 w-5" style={{ color: accent }} />
          <span className="text-sm">{file ? file.name : "Choose the buyer's order file…"}</span>
          <input type="file" aria-label="Buyer order file" accept=".xlsx,.csv" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) { setFile(f); read.mutate(f); } e.target.value = ""; }} />
          {read.isPending && <span className="text-xs text-muted-foreground ml-auto">Reading…</span>}
        </label>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}

        {data && (
          <>
            <p className="text-sm" aria-label="Import summary">
              Read <b>{data.rows_read}</b> rows: <b className="text-emerald-700">{data.lines.length} matched</b> ({num(data.total_qty)} pcs)
              {data.unmatched.length > 0 && <>, <b className="text-amber-700">{data.unmatched.length} not matched</b></>}.
            </p>
            {(data.po_number || data.po_date) && (
              <div className="space-y-1 text-sm">
                {data.po_number && (
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={usePo} onChange={(e) => setUsePo(e.target.checked)} className="rounded border-input" />
                    Use buyer PO <b>{data.po_number}</b> as the order form&apos;s number
                    {currentPo.trim() && <span className="text-xs text-muted-foreground">(replaces {currentPo.trim()})</span>}
                  </label>
                )}
                {data.po_taken && (
                  <p role="alert" className="text-xs text-amber-700 pl-6">PO {data.po_number} is already booked for this customer.</p>
                )}
                {data.po_date && (
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={useDate} onChange={(e) => setUseDate(e.target.checked)} className="rounded border-input" />
                    Use the PO date <b>{new Date(data.po_date + "T00:00:00").toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" })}</b> as the create date
                  </label>
                )}
              </div>
            )}

            {data.lines.length > 0 && (
              <div className="border rounded overflow-auto max-h-64">
                <table className="w-full text-xs" aria-label="Matched rows">
                  <thead className="bg-muted/50 sticky top-0">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Row</th>
                      <th className="text-left px-2 py-1.5 font-medium">SKU</th>
                      <th className="text-left px-2 py-1.5 font-medium">Product</th>
                      <th className="text-left px-2 py-1.5 font-medium">Colour / Size</th>
                      <th className="text-right px-2 py-1.5 font-medium">Qty</th>
                      <th className="text-right px-2 py-1.5 font-medium">List rate</th>
                      {hasBuyerRates && <th className="text-right px-2 py-1.5 font-medium">Buyer&apos;s rate</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {data.lines.map((l, i) => (
                      <tr key={i} className="border-t">
                        <td className="px-2 py-1 text-muted-foreground">{l.row}</td>
                        <td className="px-2 py-1 font-mono">{l.sku}</td>
                        <td className="px-2 py-1">{l.product_name}</td>
                        <td className="px-2 py-1">{[l.colour_name, l.size_name].filter(Boolean).join(" / ") || "—"}</td>
                        <td className="px-2 py-1 text-right tabular-nums">{num(l.quantity)}</td>
                        <td className="px-2 py-1 text-right tabular-nums">{l.rate_source === "not_found" ? "—" : formatRupees(l.rate)}</td>
                        {hasBuyerRates && (
                          <td className={`px-2 py-1 text-right tabular-nums ${l.file_rate != null && Number(l.file_rate) !== Number(l.rate) ? "text-amber-700 font-medium" : ""}`}>
                            {l.file_rate != null ? formatRupees(l.file_rate) : "—"}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {hasBuyerRates && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={buyerRates} onChange={(e) => setBuyerRates(e.target.checked)} className="rounded border-input" />
                Use the buyer&apos;s rates where the file has them
                {differs > 0 && <span className="text-xs text-amber-700">({differs} differ from the price list)</span>}
              </label>
            )}

            {data.unmatched.length > 0 && (
              <div className="border border-amber-300 rounded overflow-auto max-h-48">
                <table className="w-full text-xs" aria-label="Rows not matched">
                  <thead className="bg-amber-50 sticky top-0">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Row</th>
                      <th className="text-left px-2 py-1.5 font-medium">In the file</th>
                      <th className="text-left px-2 py-1.5 font-medium">Why it wasn&apos;t added</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.unmatched.map((u, i) => (
                      <tr key={i} className="border-t">
                        <td className="px-2 py-1 text-muted-foreground">{u.row}</td>
                        <td className="px-2 py-1">{u.text}</td>
                        <td className="px-2 py-1 text-amber-800">{u.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={attach} onChange={(e) => setAttach(e.target.checked)} className="rounded border-input" />
              Attach this file to the order form when it is saved
            </label>
          </>
        )}

        <div className="flex items-center justify-end gap-3 border-t pt-3">
          <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button type="button" disabled={!data || data.lines.length === 0}
            onClick={() => data && onAdd({
              lines: data.lines, useBuyerRates: buyerRates,
              poNumber: usePo ? data.po_number : null, poDate: useDate ? data.po_date : null,
              file: attach ? file : null,
            })}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
            {data && data.lines.length > 0 ? `Add ${data.lines.length} line${data.lines.length === 1 ? "" : "s"} to the order form` : "Add to the order form"}
          </button>
        </div>
      </div>
    </ModalShell>
  );
}
