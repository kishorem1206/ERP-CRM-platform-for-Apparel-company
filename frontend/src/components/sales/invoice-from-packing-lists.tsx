"use client";
// New invoice from packing lists: pick the customer, load its packing lists
// not yet invoiced (each one a bundle), give a discount % per line and any
// other entries, fill the transport details, and save. The server works out
// every amount (POST /sales/invoices/from-packing-lists/preview) - this form
// only edits the choices and shows what it comes to.
import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { fetchAll, localToday } from "@/components/sales/sales-lines";
import { ChargeRow, OrderCharges, chargePayload, chargeProblem } from "@/components/sales/order-charges";
import { downloadPdf } from "@/components/sales/packing-slip";

const INDIGO = "#0049A7";
const n = (v: unknown) => Number(v ?? 0) || 0;
const qtyText = (v: unknown) => String(Number(v ?? 0));

interface Customer { id: string; legal_name: string }
interface PendingPL {
  id: string; delivery_number: string; delivery_date: string; sales_order_id: string;
  order_number: string | null; customer_po_number: string | null; qty: string;
  bundle_weight_kg: string | null; transport_name: string | null; destination: string | null;
}
interface PreviewItem {
  delivery_id: string; delivery_number: string | null; delivery_item_id: string;
  product_name: string | null; sku: string | null; hsn_code: string | null;
  quantity: string; unit_price: string; gross_amount: string; order_discount_amount: string;
  discount_pct: string; discount_amount: string; charge_share_amount: string; taxable_amount: string;
  gst_rate: string; cgst_amount: string; sgst_amount: string; igst_amount: string; total_amount: string; is_free: boolean;
}
interface Preview {
  items: PreviewItem[];
  charges: { applied_amount: string }[];
  buyer_pos: string[];
  subtotal: string; discount_amount: string; charges_amount: string; taxable_amount: string;
  cgst_amount: string; sgst_amount: string; igst_amount: string; round_off: string; total_amount: string;
  total_qty: string; bundles: number; total_weight_kg: string | null; intrastate: boolean;
  transport_name: string | null; destination: string | null; due_date: string | null; advances_available: string;
}

const input = "mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const label = "text-xs font-medium text-muted-foreground";

export function InvoiceFromPackingLists({ onClose, presetDelivery = "" }: { onClose: () => void; presetDelivery?: string }) {
  const qc = useQueryClient();
  const router = useRouter();
  const today = localToday();
  const [customerId, setCustomerId] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [invoiceDate, setInvoiceDate] = useState(today);
  const [dueDate, setDueDate] = useState("");
  const [dueTouched, setDueTouched] = useState(false);
  const [discounts, setDiscounts] = useState<Record<string, string>>({});
  const [charges, setChargesState] = useState<ChargeRow[]>([]);
  const setCharges = (fn: (p: ChargeRow[]) => ChargeRow[]) => setChargesState(fn);
  const [tab, setTab] = useState<"items" | "other">("items");
  const [transport, setTransport] = useState("");
  const [destination, setDestination] = useState("");
  const [lrNumber, setLrNumber] = useState("");
  const [lrDate, setLrDate] = useState("");
  const [lrAmount, setLrAmount] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [received, setReceived] = useState("");
  const [receivedMode, setReceivedMode] = useState("cash");
  const [notes, setNotes] = useState("");
  const [printAfter, setPrintAfter] = useState(true);
  const [error, setError] = useState("");

  const { data: customers } = useQuery({
    queryKey: ["customers-list", "all"],
    queryFn: () => fetchAll<Customer>("/sales/customers"),
  });
  const { data: context } = useQuery({
    queryKey: ["order-form-context", customerId],
    queryFn: () => api.get("/sales/orders/form-context", { params: { customer_id: customerId } })
      .then((r) => r.data.data as { unpaid_balance: string }),
    enabled: !!customerId,
  });
  const { data: pending, isLoading: pendingLoading } = useQuery({
    queryKey: ["pending-packing-lists", customerId],
    queryFn: () => api.get("/sales/invoices/pending-packing-lists", { params: { customer_id: customerId } })
      .then((r) => r.data.data as PendingPL[]),
    enabled: !!customerId,
  });

  // "Create Invoice" on a packing list opens this with its customer and that list.
  const [presetDone, setPresetDone] = useState(!presetDelivery);
  useEffect(() => {
    if (presetDone) return;
    api.get(`/sales/deliveries/${presetDelivery}`).then((r) => {
      const d = r.data.data as { customer_id: string };
      setCustomerId(d.customer_id);
      setSelected([presetDelivery]);
    }).catch((e) => setError(parseApiError(e, "That packing list could not be loaded.")))
      .finally(() => setPresetDone(true));
  }, [presetDelivery, presetDone]);
  // A preset packing list that turns out to be billed already.
  useEffect(() => {
    if (!pending || !presetDelivery || !presetDone) return;
    if (selected.includes(presetDelivery) && !pending.some((p) => p.id === presetDelivery)) {
      setSelected((s) => s.filter((x) => x !== presetDelivery));
      setError("That packing list is already invoiced.");
    }
  }, [pending, presetDelivery, presetDone, selected]);

  function chooseCustomer(id: string) {
    setCustomerId(id); setSelected([]); setDiscounts({}); setError("");
  }
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const allPicked = !!pending?.length && pending.every((p) => selected.includes(p.id));
  // Discounts only for lines of the packing lists still chosen.
  const [itemPL, setItemPL] = useState<Record<string, string>>({});
  useEffect(() => {
    setDiscounts((d) => {
      const keep = Object.fromEntries(Object.entries(d).filter(([item]) => !itemPL[item] || selected.includes(itemPL[item])));
      return Object.keys(keep).length === Object.keys(d).length ? d : keep;
    });
  }, [selected, itemPL]);

  // Local checks before asking the server.
  const discountProblem = Object.entries(discounts).find(([, v]) => v.trim() !== "" && !(Number(v) >= 0 && Number(v) <= 100));
  const chargeIssue = charges.map((c, i) => chargeProblem(c, i + 1)).find(Boolean) ?? "";
  const localProblem =
    !customerId ? "Choose the customer."
    : selected.length === 0 ? "Load at least one packing list."
    : !invoiceDate ? "Enter the invoice date."
    : discountProblem ? "A discount % must be between 0 and 100."
    : chargeIssue ? chargeIssue
    : dueDate && dueDate < invoiceDate ? "The due date can't be before the invoice date."
    : lrAmount.trim() !== "" && !(Number(lrAmount) >= 0) ? "The LR amount must be 0 or more."
    : received.trim() !== "" && !(Number(received) >= 0) ? "The received amount must be 0 or more."
    : "";

  const body = useMemo(() => ({
    customer_id: customerId,
    delivery_ids: selected,
    invoice_date: invoiceDate,
    due_date: dueTouched ? (dueDate || null) : null,
    line_discounts: Object.entries(discounts)
      .filter(([, v]) => v.trim() !== "" && Number(v) > 0)
      .map(([id, v]) => ({ delivery_item_id: id, discount_pct: Number(v) })),
    charges: charges.map(chargePayload),
    transport_name: transport.trim() || null,
    destination: destination.trim() || null,
    lr_number: lrNumber.trim() || null,
    lr_date: lrDate || null,
    lr_amount: lrAmount.trim() === "" ? null : Number(lrAmount),
    vehicle_number: vehicle.trim().toUpperCase() || null,
    notes: notes.trim() || null,
  }), [customerId, selected, invoiceDate, dueDate, dueTouched, discounts, charges, transport, destination,
       lrNumber, lrDate, lrAmount, vehicle, notes]);

  // What it comes to: asked of the server a moment after the last change.
  const previewKey = JSON.stringify({ ...body, notes: null });
  const [debounced, setDebounced] = useState(previewKey);
  useEffect(() => { const t = setTimeout(() => setDebounced(previewKey), 300); return () => clearTimeout(t); }, [previewKey]);
  const { data: preview, error: previewError, isFetching } = useQuery({
    queryKey: ["invoice-preview", debounced],
    queryFn: () => api.post("/sales/invoices/from-packing-lists/preview", JSON.parse(debounced))
      .then((r) => r.data.data as Preview),
    enabled: !localProblem && debounced === previewKey,
    retry: false,
    placeholderData: (prev) => prev,
  });
  const shown = !localProblem && selected.length ? preview : undefined;
  useEffect(() => {
    if (!preview) return;
    setItemPL((m) => {
      const add = preview.items.filter((i) => m[i.delivery_item_id] !== i.delivery_id);
      return add.length ? { ...m, ...Object.fromEntries(add.map((i) => [i.delivery_item_id, i.delivery_id])) } : m;
    });
  }, [preview]);

  // The due date follows the customer's credit days until it is set by hand.
  useEffect(() => {
    if (!dueTouched && shown) setDueDate(shown.due_date ?? "");
  }, [shown, dueTouched]);

  const previewProblem = previewError && !localProblem ? parseApiError(previewError, "The invoice could not be worked out.") : "";
  const problem = localProblem || previewProblem;

  const mut = useMutation({
    mutationFn: async () => {
      const r = await api.post("/sales/invoices/from-packing-lists", {
        ...body,
        received_amount: received.trim() === "" ? null : Number(received),
        received_mode: receivedMode,
      });
      return r.data.data as { id: string; invoice_number: string };
    },
    onSuccess: async (inv) => {
      qc.invalidateQueries({ queryKey: ["invoices"] });
      qc.invalidateQueries({ queryKey: ["deliveries"] });
      qc.invalidateQueries({ queryKey: ["pending-packing-lists"] });
      let printFailed = false;
      if (printAfter) {
        await downloadPdf(`/documents/invoices/${inv.id}/pdf`, `Invoice_${inv.invoice_number}.pdf`).catch(() => { printFailed = true; });
      }
      onClose();
      router.push(`/sales/invoices/${inv.id}${printFailed ? "?print_error=1" : ""}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The invoice could not be saved.")),
  });

  const igst = !!shown && !shown.intrastate;
  const tax = shown ? n(shown.cgst_amount) + n(shown.sgst_amount) + n(shown.igst_amount) : 0;
  const weights = (pending ?? []).filter((p) => selected.includes(p.id) && p.bundle_weight_kg != null)
    .map((p) => qtyText(p.bundle_weight_kg));

  return (
    <form className="p-5 space-y-4" onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}>
      <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
        <div className="md:col-span-2">
          <label className={label}>Customer *</label>
          <SearchableSelect value={customerId} onChange={chooseCustomer} placeholder="Select customer…" accent={INDIGO}
            options={(customers ?? []).map((c) => ({ value: c.id, label: c.legal_name }))} />
          {customerId && context && (
            <p className="mt-1 text-xs">
              <span className="text-muted-foreground">Outstanding: </span>
              <span className={n(context.unpaid_balance) > 0 ? "text-destructive font-semibold" : ""} aria-label="Customer outstanding">
                {formatRupees(context.unpaid_balance)}
              </span>
            </p>
          )}
        </div>
        <div>
          <label className={label}>Invoice Date *</label>
          <DatePicker value={invoiceDate} onChange={(v) => setInvoiceDate(v)} required />
        </div>
        <div>
          <label className={label}>Due Date</label>
          <DatePicker value={dueDate} onChange={(v) => { setDueTouched(true); setDueDate(v); }} />
          {!dueTouched && shown?.due_date && <p className="mt-1 text-[11px] text-muted-foreground">From the customer&apos;s credit days</p>}
        </div>
      </div>

      {customerId && (
        <section aria-label="Packing lists to bill" className="border rounded-lg">
          <div className="flex items-center justify-between px-3 py-2 border-b bg-muted/30">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Packing lists not yet invoiced</h3>
            {!!pending?.length && (
              <button type="button" className="text-xs text-primary hover:underline"
                onClick={() => setSelected(allPicked ? [] : pending.map((p) => p.id))}>
                {allPicked ? "Clear all" : "Load all"}
              </button>
            )}
          </div>
          {pendingLoading ? <p className="px-3 py-3 text-xs text-muted-foreground">Loading…</p>
            : !pending?.length ? <p className="px-3 py-3 text-xs text-muted-foreground">No packing lists left to invoice for this customer.</p>
            : (
              <table className="w-full text-xs">
                <thead className="text-muted-foreground">
                  <tr className="text-left">
                    <th className="px-3 py-1.5 w-8"></th><th className="px-2 py-1.5">Packing list</th><th className="px-2 py-1.5">Date</th>
                    <th className="px-2 py-1.5">Buyer PO</th><th className="px-2 py-1.5 text-right">Qty</th><th className="px-2 py-1.5 text-right">Bundle weight</th>
                  </tr>
                </thead>
                <tbody>
                  {pending.map((p) => (
                    <tr key={p.id} className="border-t hover:bg-muted/30 cursor-pointer" onClick={() => toggle(p.id)}>
                      <td className="px-3 py-1.5">
                        <input type="checkbox" checked={selected.includes(p.id)} onChange={() => toggle(p.id)}
                          onClick={(e) => e.stopPropagation()} aria-label={`Bill packing list ${p.delivery_number}`} />
                      </td>
                      <td className="px-2 py-1.5 font-medium">{p.delivery_number}</td>
                      <td className="px-2 py-1.5">{formatDate(p.delivery_date)}</td>
                      <td className="px-2 py-1.5">{p.customer_po_number || p.order_number || "—"}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{qtyText(p.qty)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{p.bundle_weight_kg != null ? `${qtyText(p.bundle_weight_kg)} kg` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
        </section>
      )}

      {selected.length > 0 && (
        <>
          <div className="flex gap-1 p-1 bg-muted/50 rounded-lg w-fit" role="tablist" aria-label="Invoice sections">
            {([["items", "Items"], ["other", "Other details"]] as const).map(([v, l]) => (
              <button key={v} type="button" role="tab" aria-selected={tab === v} onClick={() => setTab(v)}
                className={`px-3 py-1 rounded-md text-xs font-semibold ${tab === v ? "bg-card shadow-sm text-foreground" : "text-muted-foreground"}`}>{l}</button>
            ))}
          </div>

          {tab === "items" ? (
            <div className="space-y-4">
              <div className="border rounded overflow-auto max-h-[40vh]">
                <table className="w-full min-w-[960px] text-xs" aria-label="Invoice lines">
                  <thead className="bg-muted/50 sticky top-0">
                    <tr className="text-left">
                      <th className="px-2 py-1.5">PL</th><th className="px-2 py-1.5">Item</th><th className="px-2 py-1.5">HSN</th>
                      <th className="px-2 py-1.5 text-right">Qty</th><th className="px-2 py-1.5 text-right">Rate</th>
                      <th className="px-2 py-1.5 text-right">Amount</th><th className="px-2 py-1.5 text-right">Order disc.</th>
                      <th className="px-2 py-1.5 text-right w-20">Disc %</th><th className="px-2 py-1.5 text-right">Taxable</th>
                      <th className="px-2 py-1.5 text-right">GST</th><th className="px-2 py-1.5 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {!shown && <tr><td colSpan={11} className="px-2 py-3 text-center text-muted-foreground">{isFetching ? "Working out…" : problem || "—"}</td></tr>}
                    {shown?.items.map((it) => {
                      const name = it.sku || it.product_name || "Item";
                      return (
                        <tr key={it.delivery_item_id} className="border-t">
                          <td className="px-2 py-1">{it.delivery_number}</td>
                          <td className="px-2 py-1">
                            <div className="font-medium">{it.product_name}</div>
                            <div className="text-muted-foreground">{it.sku}{it.is_free && <span className="ml-1 rounded bg-emerald-100 text-emerald-800 px-1">Free</span>}</div>
                          </td>
                          <td className="px-2 py-1">{it.hsn_code || "—"}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{qtyText(it.quantity)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(it.unit_price)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(it.gross_amount)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{n(it.order_discount_amount) ? `− ${formatRupees(it.order_discount_amount)}` : "—"}</td>
                          <td className="px-2 py-1 text-right">
                            <input type="number" min="0" max="100" step="0.01" disabled={it.is_free}
                              aria-label={`Discount % for ${name}`}
                              value={discounts[it.delivery_item_id] ?? ""}
                              onChange={(e) => setDiscounts((d) => ({ ...d, [it.delivery_item_id]: e.target.value }))}
                              className="w-16 text-right rounded border border-input bg-background px-1.5 py-0.5 text-xs disabled:opacity-40" />
                          </td>
                          <td className="px-2 py-1 text-right tabular-nums">{formatRupees(it.taxable_amount)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{qtyText(it.gst_rate)}%</td>
                          <td className="px-2 py-1 text-right tabular-nums font-medium">{formatRupees(it.total_amount)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Other entries</h3>
                <OrderCharges charges={charges} setCharges={setCharges} accent={INDIGO} allowCoupons={false} scope="invoice"
                  applied={shown?.charges.map((c) => c.applied_amount) ?? null} />
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div><label className={label} htmlFor="inv-transport">Transport</label>
                <input id="inv-transport" className={input} maxLength={150} value={transport} placeholder={shown?.transport_name ?? ""}
                  onChange={(e) => setTransport(e.target.value)} /></div>
              <div><label className={label} htmlFor="inv-dest">Goods to (destination)</label>
                <input id="inv-dest" className={input} maxLength={150} value={destination} placeholder={shown?.destination ?? ""}
                  onChange={(e) => setDestination(e.target.value)} /></div>
              <div><label className={label} htmlFor="inv-vehicle">Vehicle no.</label>
                <input id="inv-vehicle" className={`${input} uppercase`} maxLength={30} value={vehicle} onChange={(e) => setVehicle(e.target.value)} /></div>
              <div><label className={label} htmlFor="inv-lr">LR no.</label>
                <input id="inv-lr" className={input} maxLength={100} value={lrNumber} onChange={(e) => setLrNumber(e.target.value)} /></div>
              <div><label className={label}>LR date</label>
                <DatePicker value={lrDate} onChange={(v) => setLrDate(v)} /></div>
              <div><label className={label} htmlFor="inv-lr-amt">LR amount (₹)</label>
                <input id="inv-lr-amt" type="number" min="0" step="0.01" className={input} value={lrAmount} onChange={(e) => setLrAmount(e.target.value)} /></div>
              <div className="md:col-span-3 grid grid-cols-3 gap-3 rounded-lg border bg-muted/30 px-3 py-2 text-sm" aria-label="Bundles">
                <div><span className="text-muted-foreground text-xs block">No. of bundles</span>{shown?.bundles ?? selected.length}</div>
                <div><span className="text-muted-foreground text-xs block">Bundle weights</span>{weights.length ? `${weights.join(", ")} kg` : "—"}</div>
                <div><span className="text-muted-foreground text-xs block">Total weight</span>{shown?.total_weight_kg != null ? `${qtyText(shown.total_weight_kg)} kg` : "—"}</div>
              </div>
              <div className="md:col-span-3"><label className={label} htmlFor="inv-notes">Notes</label>
                <textarea id="inv-notes" rows={2} maxLength={5000} value={notes} onChange={(e) => setNotes(e.target.value)} className={`${input} resize-none`} /></div>
            </div>
          )}

          <div className="rounded-lg border bg-muted/30 px-4 py-3" aria-label="Invoice totals">
            <div className="grid grid-cols-3 md:grid-cols-8 gap-3 text-sm">
              <Fig label="Count" value={shown ? String(shown.items.length) : "—"} />
              <Fig label="Qty" value={shown ? qtyText(shown.total_qty) : "—"} />
              <Fig label="Sub total" value={shown ? formatRupees(shown.subtotal) : "—"} />
              <Fig label="Discount" value={shown ? formatRupees(shown.discount_amount) : "—"} />
              <Fig label="Taxable" value={shown ? formatRupees(shown.taxable_amount) : "—"} />
              <Fig label={igst ? "IGST" : "CGST + SGST"} value={shown ? formatRupees(tax) : "—"} />
              <Fig label="Round off" value={shown ? formatRupees(shown.round_off) : "—"} />
              <Fig label="Net total" value={shown ? formatRupees(shown.total_amount) : "—"} strong />
            </div>
            {shown && n(shown.advances_available) > 0 && (
              <p className="mt-2 text-xs text-muted-foreground">
                {formatRupees(shown.advances_available)} received in advance on these order forms will be applied to this invoice.
              </p>
            )}
            {shown && shown.buyer_pos.length > 0 && (
              <p className="mt-1 text-xs text-muted-foreground">Buyer order no.: {shown.buyer_pos.join(", ")}</p>
            )}
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className={label} htmlFor="inv-received">Received now (₹)</label>
              <input id="inv-received" type="number" min="0" step="0.01" value={received} onChange={(e) => setReceived(e.target.value)}
                className={`${input} w-40`} />
            </div>
            <div className="w-40">
              <label className={label}>Mode</label>
              <SearchableSelect value={receivedMode} onChange={(v) => setReceivedMode(v || "cash")} accent={INDIGO} placeholder="Mode…"
                options={[["cash", "Cash"], ["upi", "UPI"], ["neft", "NEFT"], ["rtgs", "RTGS"], ["cheque", "Cheque"], ["other", "Other"]]
                  .map(([value, l]) => ({ value, label: l }))} />
            </div>
            <label className="flex items-center gap-2 text-sm ml-auto">
              <input type="checkbox" checked={printAfter} onChange={(e) => setPrintAfter(e.target.checked)} />
              Print the invoice after saving
            </label>
          </div>
        </>
      )}

      {problem && !error && <p className="text-xs text-muted-foreground" role={previewProblem ? "alert" : undefined}>{problem}</p>}
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" onClick={onClose} className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
        <button type="submit" disabled={mut.isPending || !!problem || !shown || isFetching}
          className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
          {mut.isPending ? "Saving…" : "Create Invoice"}
        </button>
      </div>
    </form>
  );
}

function Fig({ label: l, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div>
      <div className="text-[11px] text-muted-foreground">{l}</div>
      <div className={`tabular-nums ${strong ? "font-bold text-base" : "font-medium"}`}>{value}</div>
    </div>
  );
}
