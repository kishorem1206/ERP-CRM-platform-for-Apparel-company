"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { COLLECTION_MODES } from "@/components/retail/bill-editor";
import { RETAIL_ACCENT, newClientRef, rupees, type BillPreview, type RetailPackingList } from "@/lib/retail";

const inputCls = "h-10 rounded-lg border border-input bg-background px-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
type Preview = BillPreview & { advance_available: string; advance_used: string; balance_after_advance: string };

/** One retail invoice from one customer's packed lists, at the order prices.
 *  Coupon, points and round off apply here; the order's advance pays first. */
export function InvoiceFromPacking({ lists, onClose }: { lists: RetailPackingList[]; onClose: () => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const ref = useRef(newClientRef());
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [mode, setMode] = useState<"cash" | "credit">("credit");
  const [paidNow, setPaidNow] = useState("");
  const [collection, setCollection] = useState("cash");
  const [couponInput, setCouponInput] = useState("");
  const [coupon, setCoupon] = useState("");
  const [pointsInput, setPointsInput] = useState("");
  const [points, setPoints] = useState(0);
  const [roSign, setRoSign] = useState<1 | -1 | null>(null);
  const [roText, setRoText] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const customRo = roSign != null && roText.trim() !== "" ? Math.round(roSign * Number(roText) * 100) / 100 : null;
  const roBad = customRo != null && (Number.isNaN(customRo) || Math.abs(customRo) > 5);
  const body = {
    packing_list_ids: lists.map((l) => l.id), invoice_date: date || null, payment_mode: mode,
    coupon_code: coupon || null, redeem_points: points, notes: notes || null,
    ...(customRo != null && !roBad ? { round_off: customRo } : {}),
  };
  const key = JSON.stringify(body);
  const [debounced, setDebounced] = useState(key);
  useEffect(() => { const t = setTimeout(() => setDebounced(key), 300); return () => clearTimeout(t); }, [key]);
  const preview = useQuery({
    queryKey: ["retail-pl-invoice-preview", debounced],
    queryFn: async () => (await api.post("/retail/packing-lists/invoice/preview", JSON.parse(debounced))).data.data as Preview,
    retry: false,
  });
  const p = preview.data && !preview.isError ? preview.data : null;
  const previewError = preview.isError ? parseApiError(preview.error, "Could not work out this invoice.") : "";
  const autoRo = p ? Number(p.round_off) : 0;
  const shownSign = roSign ?? (autoRo > 0 ? 1 : -1);
  const shownRo = roSign != null ? roText : Math.abs(autoRo).toFixed(2);
  const total = p ? Number(p.total_amount) : 0;
  const advanceUsed = p ? Number(p.advance_used) : 0;
  const balance = p ? Number(p.balance_after_advance) : 0;

  const save = useMutation({
    mutationFn: async () => (await api.post("/retail/packing-lists/invoice", {
      ...body, client_ref: ref.current, collection_mode: collection,
      amount_paid_now: mode === "credit" && paidNow ? Number(paidNow) : null,
    })).data.data as { id: string },
    onSuccess: (inv) => {
      ["retail-packing-lists", "retail-packing-list", "retail-orders", "retail-order", "retail-invoices"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      router.push(`/sales/retail/invoices/${inv.id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "Could not make the invoice.")),
  });
  function submit() {
    setError("");
    if (roBad) return setError("Round off can be at most ₹5 either way.");
    if (previewError) return setError(previewError);
    if (mode === "credit" && Number(paidNow) > balance) return setError(`Paid now can't be more than the ${rupees(balance)} left after the advance.`);
    save.mutate();
  }
  const customer = lists[0];

  return (
    <ModalShell maxWidth="max-w-lg" onClose={onClose}>
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold">Make invoice · {customer?.customer_name}</h2>
        <button onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
      </div>
      <div className="p-5 space-y-4 max-h-[72vh] overflow-y-auto">
        <p className="text-xs text-muted-foreground">
          {lists.map((l) => l.packing_number).join(", ")} · priced as ordered. The stock already left when these were packed.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs text-muted-foreground">Invoice date
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className={`${inputCls} mt-1 w-full`} />
          </label>
          <div>
            <p className="text-xs text-muted-foreground mb-1">Payment</p>
            <div className="grid grid-cols-2 gap-1 rounded-xl bg-muted/50 p-1 h-10">
              {(["cash", "credit"] as const).map((m) => (
                <button key={m} type="button" onClick={() => setMode(m)} className="rounded-lg text-sm font-semibold"
                  style={mode === m ? { background: RETAIL_ACCENT, color: "#fff" } : { color: "hsl(var(--muted-foreground))" }}>
                  {m === "cash" ? "Cash" : "Credit"}
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="flex gap-2">
            <input value={couponInput} onChange={(e) => setCouponInput(e.target.value.toUpperCase())} placeholder="Coupon code" aria-label="Coupon code" className={`${inputCls} min-w-0 flex-1 uppercase`} />
            {coupon ? <button type="button" onClick={() => { setCoupon(""); setCouponInput(""); }} className="px-3 rounded-lg border text-xs">Remove</button>
              : <button type="button" disabled={!couponInput.trim()} onClick={() => setCoupon(couponInput.trim())}
                  className="px-3 rounded-lg text-xs font-semibold text-white disabled:opacity-40" style={{ background: RETAIL_ACCENT }}>Apply</button>}
          </div>
          <div className="flex gap-2">
            <input type="number" min="0" step="1" value={pointsInput} onChange={(e) => setPointsInput(e.target.value)} placeholder="Points" aria-label="Points to redeem" className={`${inputCls} min-w-0 flex-1`} />
            {points ? <button type="button" onClick={() => { setPoints(0); setPointsInput(""); }} className="px-3 rounded-lg border text-xs">Remove</button>
              : <button type="button" disabled={!(Number(pointsInput) > 0)} onClick={() => setPoints(Math.floor(Number(pointsInput)))}
                  className="px-3 rounded-lg text-xs font-semibold text-white disabled:opacity-40" style={{ background: RETAIL_ACCENT }}>Redeem</button>}
          </div>
        </div>

        <dl className="space-y-1 text-sm rounded-xl border border-border p-3">
          {preview.isLoading && <p className="text-xs text-muted-foreground">Working it out…</p>}
          {p && (
            <>
              <Row label="MRP value" value={rupees(p.gross_amount)} />
              {Number(p.discount_amount) > 0 && <Row label="Discount" value={`− ${rupees(p.discount_amount)}`} />}
              {Number(p.coupon_discount) > 0 && <Row label={`Coupon ${p.coupon_code ?? ""}`} value={`− ${rupees(p.coupon_discount)}`} />}
              {Number(p.points_discount) > 0 && <Row label={`Points (${p.points_redeemed})`} value={`− ${rupees(p.points_discount)}`} />}
              <Row muted label="Taxable value" value={rupees(p.taxable_amount)} />
              <Row muted label="GST (incl.)" value={rupees(Number(p.cgst_amount) + Number(p.sgst_amount))} />
            </>
          )}
          <div className="flex items-center justify-between gap-2 text-muted-foreground text-xs">
            <dt>Round off <span className="text-[10px]">(up to ₹5)</span></dt>
            <dd className="flex items-center gap-1">
              {roSign != null && <button type="button" onClick={() => { setRoSign(null); setRoText(""); }} className="px-1.5 text-[11px] underline">Auto</button>}
              <button type="button" aria-label="Round off sign" onClick={() => { setRoSign(shownSign === -1 ? 1 : -1); setRoText(shownRo); }}
                className="h-7 w-7 rounded-md border border-input text-sm font-semibold text-foreground">{shownSign === -1 ? "−" : "+"}</button>
              <input type="number" min="0" max="5" step="0.01" aria-label="Round off" value={shownRo}
                onChange={(e) => { setRoSign(shownSign); setRoText(e.target.value); }}
                className="h-7 w-20 rounded-md border border-input bg-background px-2 text-right text-xs" />
            </dd>
          </div>
          {roBad && <p className="text-[11px] text-destructive text-right">Round off can be at most ₹5 either way.</p>}
          <div className="flex items-baseline justify-between border-t border-border pt-2">
            <span className="font-semibold">Total</span><span className="text-xl font-bold tabular-nums">{p ? rupees(total) : "—"}</span>
          </div>
          {p && advanceUsed > 0 && (
            <>
              <Row label="Paid by advance" value={`− ${rupees(advanceUsed)}`} />
              <Row label={mode === "cash" ? "To collect now" : "Balance"} value={rupees(balance)} />
            </>
          )}
        </dl>
        {previewError && <p className="text-xs text-destructive">{previewError}</p>}

        {mode === "credit" && balance > 0 && (
          <label className="flex items-center justify-between gap-3 text-sm">Paid now (₹)
            <input type="number" min="0" value={paidNow} onChange={(e) => setPaidNow(e.target.value)} placeholder="0" className={`${inputCls} w-32 text-right`} />
          </label>
        )}
        {((mode === "cash" && balance > 0) || Number(paidNow) > 0) && (
          <div className="flex items-center justify-between gap-3 text-sm">Received by
            <div className="w-40"><SearchableSelect value={collection} onChange={(v) => setCollection(v || "cash")} accent={RETAIL_ACCENT} options={COLLECTION_MODES} /></div>
          </div>
        )}
        <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notes (optional)" aria-label="Invoice notes" className={`${inputCls} w-full`} />
        {error && <p className="text-sm text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-2 px-5 py-4 border-t">
        <button onClick={onClose} className="px-4 py-2 rounded-xl border text-sm">Cancel</button>
        <button onClick={submit} disabled={save.isPending || !p} className="px-4 py-2 rounded-xl text-sm font-semibold text-white disabled:opacity-50" style={{ background: RETAIL_ACCENT }}>
          {save.isPending ? "Saving…" : `Create invoice${p ? ` · ${rupees(total)}` : ""}`}
        </button>
      </div>
    </ModalShell>
  );
}

function Row({ label, value, muted }: { label: string; value: string; muted?: boolean }) {
  return (
    <div className={`flex justify-between ${muted ? "text-muted-foreground text-xs" : ""}`}>
      <dt>{label}</dt><dd className="tabular-nums">{value}</dd>
    </div>
  );
}
