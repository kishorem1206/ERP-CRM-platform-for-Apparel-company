"use client";
import Link from "next/link";
import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AgeingSection, AdvancesSection, CashBankSection } from "@/components/finance/money-sections";
import { ReceiptsList } from "@/components/finance/receipts-list";
import { VendorPaymentsList } from "@/components/finance/vendor-payments-list";
import { CreditNotesList } from "@/components/finance/credit-notes-list";
import { DebitNotesList } from "@/components/finance/debit-notes-list";

const TABS = [
  { value: "receivables", label: "Receivables", note: "What customers owe, by age." },
  { value: "bill-to-bill", label: "Bill to Bill", note: "Money received from customers, settled against their oldest bills first." },
  { value: "payables", label: "Payables", note: "What we owe vendors, by age." },
  { value: "voucher", label: "Voucher", note: "Money paid to vendors, settled against their oldest GRNs first." },
  { value: "advances", label: "Advances & proforma", note: "Money received or paid before the bill, waiting to be applied." },
  { value: "notes", label: "Credit & debit notes", note: "Credit given to customers and money vendors owe back." },
  { value: "cash-bank", label: "Cash & bank", note: "Money in and out of each cash and bank account." },
] as const;
type Tab = (typeof TABS)[number]["value"];

function Money() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = (TABS.some((t) => t.value === params.get("tab")) ? params.get("tab") : "receivables") as Tab;
  const notes = params.get("notes") === "debit" ? "debit" : "credit";
  const go = (q: Record<string, string>) => router.replace(`/finance?${new URLSearchParams(q).toString()}`, { scroll: false });
  const current = TABS.find((t) => t.value === tab)!;
  return (
    <div className="p-8 space-y-6">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">MONEY</p>
          <h1 className="text-2xl font-bold tracking-tight">Money</h1>
          <p className="text-sm text-muted-foreground mt-1">{current.note}</p>
        </div>
        <Link href="/finance/gst" className="text-sm font-medium text-primary hover:underline">GST Register →</Link>
      </div>
      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap" role="tablist" aria-label="Money">
        {TABS.map((t) => (
          <button key={t.value} type="button" role="tab" aria-selected={tab === t.value} onClick={() => go({ tab: t.value })}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              tab === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={current.label}>
        {tab === "receivables" && <AgeingSection side="receivables" />}
        {tab === "bill-to-bill" && <ReceiptsList />}
        {tab === "payables" && <AgeingSection side="payables" />}
        {tab === "voucher" && <VendorPaymentsList />}
        {tab === "advances" && <AdvancesSection />}
        {tab === "notes" && (
          <div className="space-y-4">
            <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit" role="radiogroup" aria-label="Notes">
              {(["credit", "debit"] as const).map((k) => (
                <button key={k} type="button" role="radio" aria-checked={notes === k} onClick={() => go({ tab: "notes", notes: k })}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${notes === k ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
                  {k === "credit" ? "Credit notes (customers)" : "Debit notes (vendors)"}
                </button>
              ))}
            </div>
            {notes === "credit" ? <CreditNotesList /> : <DebitNotesList />}
          </div>
        )}
        {tab === "cash-bank" && <CashBankSection />}
      </div>
    </div>
  );
}

/** One page for money: receivables, Bill to Bill, payables, Voucher, advances,
 *  credit/debit notes, and cash & bank — each a tab (?tab=). */
export default function MoneyPage() {
  return <Suspense fallback={<div className="p-8 text-sm text-muted-foreground">Loading…</div>}><Money /></Suspense>;
}
