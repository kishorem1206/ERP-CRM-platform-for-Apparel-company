"use client";
// An order form's other entries: named % or fixed discounts and charges on
// the paid lines, and retail coupon codes. The server works out what each
// comes to (POST /sales/orders/totals) and spreads it over the lines before
// tax; this only edits the list and shows those amounts.
import { useState } from "react";
import { Trash2 } from "lucide-react";
import { formatRupees } from "@/lib/format";
import { SearchableSelect } from "@/components/shared/searchable-select";

export interface ChargeRow {
  name: string;
  kind: "discount" | "charge";
  basis: "pct" | "amount";
  value: string;
  coupon_code?: string;
}

export const emptyCharge = (): ChargeRow => ({ name: "", kind: "discount", basis: "pct", value: "" });

/** The body the API takes for an entry. */
export const chargePayload = (c: ChargeRow) =>
  c.coupon_code
    ? { coupon_code: c.coupon_code, kind: "discount" as const }
    : { name: c.name.trim(), kind: c.kind, ...(c.basis === "pct" ? { pct: Number(c.value) } : { amount: Number(c.value) }) };

export function chargeProblem(c: ChargeRow, n: number): string {
  if (c.coupon_code) return "";
  const label = c.name.trim() || `Entry ${n}`;
  if (!c.name.trim()) return `Entry ${n}: give it a name`;
  const v = c.value.trim() === "" ? NaN : Number(c.value);
  if (c.basis === "pct" && !(v > 0 && v <= 100)) return `${label}: % must be more than 0 and at most 100`;
  if (c.basis === "amount" && !(v > 0)) return `${label}: amount must be more than 0`;
  return "";
}

const cell = "rounded border border-input bg-background px-1.5 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-ring";

export function OrderCharges({
  charges, setCharges, applied, accent, allowCoupons = true, scope = "order",
}: {
  charges: ChargeRow[];
  setCharges: (fn: (prev: ChargeRow[]) => ChargeRow[]) => void;
  /** What each entry came to, in order, from the server (when known). */
  applied?: (string | number)[] | null;
  accent: string;
  /** Coupons go on the order form only. */
  allowCoupons?: boolean;
  scope?: "order" | "invoice";
}) {
  const [coupon, setCoupon] = useState("");
  const [couponNote, setCouponNote] = useState("");
  const update = (i: number, patch: Partial<ChargeRow>) =>
    setCharges((prev) => prev.map((c, idx) => (idx === i ? { ...c, ...patch } : c)));

  const addCoupon = () => {
    const code = coupon.trim().toUpperCase();
    if (!code) return;
    if (charges.some((c) => c.coupon_code === code)) {
      setCouponNote(`Coupon ${code} is already on this order form.`);
      return;
    }
    setCharges((prev) => [...prev, { name: `Coupon ${code}`, kind: "discount", basis: "pct", value: "", coupon_code: code }]);
    setCoupon("");
    setCouponNote("");
  };

  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">
        Discounts and charges on the whole {scope === "invoice" ? "invoice (e.g. an open discount or freight)" : "order (e.g. a trade discount or freight)"}. Each is shared out over the priced
        items in proportion to their value, before tax. Free items aren&apos;t affected.
      </p>
      <div className="border rounded overflow-auto">
        <table className="w-full min-w-[640px] table-fixed text-xs">
          <colgroup>
            <col className="w-[34%]" /><col className="w-[18%]" /><col className="w-[16%]" /><col className="w-[14%]" /><col className="w-[14%]" /><col className="w-[4%]" />
          </colgroup>
          <thead className="bg-muted/50">
            <tr>
              <th className="text-left px-2 py-1.5 font-medium">Entry</th>
              <th className="text-left px-2 py-1.5 font-medium">Type</th>
              <th className="text-left px-2 py-1.5 font-medium">By</th>
              <th className="text-right px-2 py-1.5 font-medium">Value</th>
              <th className="text-right px-2 py-1.5 font-medium">Amount</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {charges.length === 0 && (
              <tr><td colSpan={6} className="px-2 py-3 text-center text-muted-foreground">No discounts or charges.</td></tr>
            )}
            {charges.map((c, i) => {
              const amt = applied?.[i];
              return (
                <tr key={i} className="border-t align-top">
                  {c.coupon_code ? (
                    <>
                      <td className="px-2 py-1.5 font-medium">{c.name}</td>
                      <td className="px-2 py-1.5 text-muted-foreground">Discount</td>
                      <td className="px-2 py-1.5 text-muted-foreground" colSpan={2}>Set by the coupon</td>
                    </>
                  ) : (
                    <>
                      <td className="px-2 py-1">
                        <input value={c.name} maxLength={100} aria-label={`Entry ${i + 1} name`} placeholder="e.g. Trade discount"
                          onChange={(e) => update(i, { name: e.target.value })} className={`w-full ${cell}`} />
                      </td>
                      <td className="px-2 py-1">
                        <SearchableSelect value={c.kind} accent={accent} placeholder="Type…"
                          onChange={(v) => update(i, { kind: (v || "discount") as ChargeRow["kind"] })}
                          options={[{ value: "discount", label: "Discount" }, { value: "charge", label: "Charge" }]} />
                      </td>
                      <td className="px-2 py-1">
                        <SearchableSelect value={c.basis} accent={accent} placeholder="By…"
                          onChange={(v) => update(i, { basis: (v || "pct") as ChargeRow["basis"] })}
                          options={[{ value: "pct", label: "% of items" }, { value: "amount", label: "₹ amount" }]} />
                      </td>
                      <td className="px-2 py-1">
                        <input type="number" min="0" step="0.01" max={c.basis === "pct" ? 100 : undefined} value={c.value}
                          aria-label={`Entry ${i + 1} value`} onChange={(e) => update(i, { value: e.target.value })}
                          className={`w-full text-right ${cell}`} />
                      </td>
                    </>
                  )}
                  <td className={`px-2 py-1.5 text-right tabular-nums ${c.kind === "discount" ? "text-emerald-700" : ""}`}>
                    {amt != null ? `${c.kind === "discount" ? "−" : "+"} ${formatRupees(Number(amt))}` : "—"}
                  </td>
                  <td className="px-1 py-1">
                    <button type="button" aria-label={`Remove entry ${i + 1}`} onClick={() => setCharges((p) => p.filter((_, idx) => idx !== i))}
                      className="mt-1 text-muted-foreground hover:text-destructive">
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => setCharges((p) => [...p, emptyCharge()])} disabled={charges.length >= 20}
          className="text-xs text-primary hover:underline disabled:opacity-50">+ Add discount / charge</button>
        {allowCoupons && <>
        <span className="text-muted-foreground text-xs">or</span>
        <input value={coupon} maxLength={50} aria-label="Coupon code" placeholder="Coupon code"
          onChange={(e) => { setCoupon(e.target.value); setCouponNote(""); }}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addCoupon(); } }}
          className={`w-40 uppercase ${cell}`} />
        <button type="button" onClick={addCoupon} disabled={!coupon.trim() || charges.length >= 20}
          className="text-xs font-semibold px-2.5 py-1 rounded border border-input hover:bg-muted disabled:opacity-50">Apply coupon</button>
        {couponNote && <span role="alert" className="text-xs text-destructive">{couponNote}</span>}
        </>}
      </div>
    </div>
  );
}
