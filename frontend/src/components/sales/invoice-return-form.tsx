"use client";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { fetchAll, localToday } from "@/components/sales/sales-lines";

const TEAL = "#8174F5";

export const DISPOSITION_OPTIONS = [
  { value: "usable_stock", label: "Usable stock", meta: "back to sellable stock" },
  { value: "resale_stock", label: "Resale stock", meta: "back to stock, secondary" },
  { value: "scrap", label: "Scrap", meta: "no stock value" },
  { value: "wastage", label: "Wastage", meta: "no stock value" },
];

interface InvoiceLite {
  id: string;
  invoice_number: string;
  customer_name: string | null;
  invoice_date: string;
  status: string;
  source: string | null;
  total_amount: string;
  balance_amount: string;
  buyer_pos?: string[];
}
interface ReturnableLine {
  invoice_item_id: string;
  line_no: number;
  delivery_number: string | null;
  product_name: string | null;
  sku: string | null;
  unit: string | null;
  invoiced: string;
  returned: string;
  left: string;
  taxable_amount: string;
  gst_rate: string;
  is_free: boolean;
  returnable: boolean;
}
interface Returnable {
  invoice_id: string;
  invoice_number: string;
  invoice_date: string;
  customer_name: string | null;
  igst: boolean;
  total_amount: string;
  balance_amount: string;
  credited_amount: string;
  lines: ReturnableLine[];
}

const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

/** A return against an invoice: pick the invoice, say how many of each line
 *  came back and where they go. The credit note is raised with it. */
export function InvoiceReturnForm({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [invoiceId, setInvoiceId] = useState("");
  const [returnDate, setReturnDate] = useState(localToday());
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [disp, setDisp] = useState<Record<string, string>>({});
  const [error, setError] = useState("");

  const { data: invoices, isError: listError } = useQuery({
    queryKey: ["invoices", "for-return"],
    queryFn: () => fetchAll<InvoiceLite>("/sales/invoices"),
  });
  const { data: detail, isLoading, isError } = useQuery({
    queryKey: ["invoice-returnable", invoiceId],
    queryFn: async () => (await api.get(`/sales/invoices/${invoiceId}/returnable`)).data.data as Returnable,
    enabled: !!invoiceId,
  });

  // Invoices that keep their own lines; older ones go back by packing list.
  const options = useMemo(() => (invoices ?? [])
    .filter((i) => i.status !== "cancelled" && i.source === "packing_lists")
    .map((i) => ({
      value: i.id,
      label: `${i.invoice_number} · ${i.customer_name ?? ""}`,
      meta: [formatDate(i.invoice_date), (i.buyer_pos ?? []).length ? `PO ${(i.buyer_pos ?? []).join(", ")}` : "",
        formatRupees(i.total_amount)].filter(Boolean).join(" · "),
    })), [invoices]);

  const lines = detail?.lines ?? [];
  const leftOf = (l: ReturnableLine) => (l.returnable ? Number(l.left) : 0);
  const chosen = lines.filter((l) => Number(qtys[l.invoice_item_id] ?? 0) > 0);

  // What the credit note will come to (the server works it out exactly).
  const credit = chosen.reduce((t, l) => {
    const q = Number(qtys[l.invoice_item_id]);
    const taxable = (Number(l.taxable_amount) * q) / Number(l.invoiced || 1);
    return t + taxable * (1 + Number(l.gst_rate) / 100);
  }, 0);
  const balance = Math.max(Number(detail?.balance_amount ?? 0), 0);
  const settles = Math.min(credit, balance);

  const problem = (() => {
    if (!invoiceId) return "Choose the invoice the goods were billed on.";
    if (!returnDate) return "Enter the return date.";
    if (detail && returnDate < detail.invoice_date) return `The return date can't be before the invoice date (${formatDate(detail.invoice_date)}).`;
    for (const l of lines) {
      const raw = qtys[l.invoice_item_id];
      if (raw === undefined || raw === "") continue;
      const v = Number(raw);
      if (!Number.isFinite(v) || v < 0) return `${l.product_name ?? "A line"}: enter a quantity of 0 or more.`;
      if (v > leftOf(l)) return `${l.product_name ?? "A line"}: only ${qty(leftOf(l))} can be returned, but ${qty(v)} was entered.`;
    }
    if (detail && chosen.length === 0) return "Enter how many came back on at least one line.";
    return "";
  })();

  const mut = useMutation({
    mutationFn: () => api.post("/sales/returns/from-invoice", {
      invoice_id: invoiceId,
      return_date: returnDate,
      reason: reason.trim() || null,
      notes: notes.trim() || null,
      items: chosen.map((l) => ({
        invoice_item_id: l.invoice_item_id,
        quantity: Number(qtys[l.invoice_item_id]),
        disposition: disp[l.invoice_item_id] ?? "usable_stock",
      })),
    }),
    onSuccess: (res) => {
      for (const k of ["sales-returns", "invoices", "invoice", "invoice-returnable", "credit-notes", "deliveries"]) {
        qc.invalidateQueries({ queryKey: [k] });
      }
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/returns/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The return could not be saved.")),
  });

  return (
    <form className="p-5 space-y-4" aria-label="Return against an invoice"
      onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
      <div className="grid grid-cols-2 gap-3">
        <div className="col-span-2">
          <label className="text-xs font-medium text-muted-foreground">Invoice *</label>
          <SearchableSelect
            value={invoiceId}
            onChange={(v) => { setInvoiceId(v); setQtys({}); setDisp({}); setError(""); }}
            placeholder="Search invoice no., customer or buyer PO…"
            accent={TEAL}
            options={options}
            clearable
          />
          {listError && <p className="mt-1 text-xs text-destructive">The invoices could not be loaded.</p>}
          {invoices && options.length === 0 && (
            <p className="mt-1 text-xs text-muted-foreground">No invoices made from packing lists yet.</p>
          )}
          <p className="mt-1 text-[11px] text-muted-foreground">Older invoices (made from a challan or a whole order) are returned by packing list.</p>
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground">Return Date *</label>
          <DatePicker value={returnDate} onChange={(v) => setReturnDate(v)} required />
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="sri-reason">Reason</label>
          <input id="sri-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="e.g. Size mismatch, damaged in transit" />
        </div>
      </div>

      {invoiceId && (
        <div>
          <span className="text-xs font-medium text-muted-foreground">
            Lines of {detail?.invoice_number ?? "the invoice"}{detail?.customer_name ? ` · ${detail.customer_name}` : ""}
            {detail ? ` · balance ${formatRupees(detail.balance_amount)}` : ""}
          </span>
          {isLoading ? (
            <p className="text-xs text-muted-foreground mt-2">Loading lines…</p>
          ) : isError ? (
            <p className="text-xs text-destructive mt-2">The invoice&apos;s lines could not be loaded.</p>
          ) : (
            <div className="border rounded mt-2 overflow-x-auto">
              <table className="w-full text-xs table-fixed" aria-label="Invoice lines">
                <colgroup>
                  <col /><col className="w-20" /><col className="w-16" /><col className="w-16" /><col className="w-14" />
                  <col className="w-20" /><col className="w-20" /><col className="w-40" />
                </colgroup>
                <thead className="bg-muted/50">
                  <tr>
                    <th className="text-left px-2 py-1.5 font-medium">Product</th>
                    <th className="text-left px-2 py-1.5 font-medium">P.List</th>
                    <th className="text-right px-2 py-1.5 font-medium">Invoiced</th>
                    <th className="text-right px-2 py-1.5 font-medium">Returned</th>
                    <th className="text-right px-2 py-1.5 font-medium">Left</th>
                    <th className="text-right px-2 py-1.5 font-medium">Rate</th>
                    <th className="text-right px-2 py-1.5 font-medium">Return Qty</th>
                    <th className="text-left px-2 py-1.5 font-medium">Disposition</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l) => {
                    const left = leftOf(l);
                    const off = left <= 0;
                    const v = qtys[l.invoice_item_id];
                    const over = v !== undefined && v !== "" && (Number(v) > left || Number(v) < 0);
                    const rate = Number(l.invoiced) ? Number(l.taxable_amount) / Number(l.invoiced) : 0;
                    return (
                      <tr key={l.invoice_item_id} className={`border-t ${off ? "opacity-50" : ""}`}>
                        <td className="px-2 py-1 truncate">
                          {l.product_name ?? "—"}
                          {l.sku && <div className="text-[11px] text-muted-foreground truncate">SKU {l.sku}</div>}
                          {!l.returnable && <div className="text-[11px] text-muted-foreground">Not returnable</div>}
                          {l.is_free && <div className="text-[11px] text-muted-foreground">Free</div>}
                        </td>
                        <td className="px-2 py-1 text-muted-foreground truncate">{l.delivery_number ?? "—"}</td>
                        <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(l.invoiced)}</td>
                        <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(l.returned)}</td>
                        <td className="px-2 py-1 text-right tabular-nums">{qty(left)}</td>
                        <td className="px-2 py-1 text-right tabular-nums">{formatRupees(rate)}</td>
                        <td className="px-2 py-1">
                          <input
                            type="number" min="0" max={left} step="any"
                            aria-label={`Return quantity for ${l.product_name ?? "line"}${l.sku ? ` ${l.sku}` : ""}`}
                            aria-invalid={over || undefined}
                            disabled={off}
                            value={v ?? ""}
                            onChange={(e) => setQtys((q) => ({ ...q, [l.invoice_item_id]: e.target.value }))}
                            className={`w-full rounded border bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50 ${over ? "border-destructive" : "border-input"}`}
                          />
                        </td>
                        <td className="px-2 py-1">
                          <SearchableSelect
                            value={disp[l.invoice_item_id] ?? "usable_stock"}
                            onChange={(d) => setDisp((m) => ({ ...m, [l.invoice_item_id]: d || "usable_stock" }))}
                            options={DISPOSITION_OPTIONS}
                            accent={TEAL}
                            disabled={off}
                            clearable={false}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {chosen.length > 0 && (
            <div className="mt-2 rounded border border-border bg-muted/30 px-3 py-2 text-xs space-y-0.5" aria-label="Credit note" role="status">
              <p><span className="font-medium">Credit note:</span> about {formatRupees(credit)} incl. {detail?.igst ? "IGST" : "CGST + SGST"}</p>
              <p className="text-muted-foreground">
                {settles > 0 ? `${formatRupees(settles)} comes off the invoice's balance` : "Nothing is owed on the invoice"}
                {credit - settles > 0.005 ? `; ${formatRupees(credit - settles)} stays as credit on the customer's account.` : "."}
              </p>
            </div>
          )}
          <p className="mt-1 text-[11px] text-muted-foreground">Usable and resale stock go back to the packing list&apos;s warehouse at the cost they left at; scrap and wastage are recorded without stock.</p>
        </div>
      )}

      <div>
        <label className="text-xs font-medium text-muted-foreground" htmlFor="sri-notes">Notes</label>
        <textarea id="sri-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
          className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
      </div>
      {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
        <button type="submit" disabled={mut.isPending || !!problem}
          className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
          {mut.isPending ? "Saving…" : "Create Return & Credit Note"}
        </button>
      </div>
    </form>
  );
}

interface InvoiceReturnRow {
  id: string;
  return_number: string;
  return_date: string;
  items: { quantity: string }[];
  credit_note: { id: string; credit_note_number: string; total_amount: string; on_account: string } | null;
}

/** The returns made against an invoice, each with its credit note. */
export function InvoiceReturnsList({ invoiceId }: { invoiceId: string }) {
  const { data } = useQuery({
    queryKey: ["sales-returns", "invoice", invoiceId],
    queryFn: async () => (await api.get("/sales/returns", { params: { invoice_id: invoiceId, page_size: 200 } })).data.data as InvoiceReturnRow[],
  });
  if (!data?.length) return null;
  return (
    <section aria-label="Returns" className="basis-full mt-2 rounded-lg border border-border px-3 py-2">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-1">Returns</p>
      <ul className="space-y-0.5 text-xs">
        {data.map((r) => (
          <li key={r.id} className="flex flex-wrap gap-x-3">
            <a href={`/sales/returns/${r.id}`} className="text-primary hover:underline font-medium">{r.return_number}</a>
            <span className="text-muted-foreground">{formatDate(r.return_date)}</span>
            <span>{qty(r.items.reduce((t, i) => t + Number(i.quantity), 0))} pcs</span>
            {r.credit_note
              ? <span><a href={`/finance/credit-notes/${r.credit_note.id}`} className="text-primary hover:underline">{r.credit_note.credit_note_number}</a>{" "}{formatRupees(r.credit_note.total_amount)}
                  {Number(r.credit_note.on_account) > 0 && <span className="text-muted-foreground"> ({formatRupees(r.credit_note.on_account)} on account)</span>}</span>
              : <span className="text-muted-foreground">No credit (free goods)</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}
