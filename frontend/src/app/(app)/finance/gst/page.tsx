"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { exportRowsToCsv } from "@/lib/csv-export";
import { DataTable, Column } from "@/components/shared/data-table";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";

const BLUE = "#0049A7";
const TEAL = "#8174F5";

type Tax = { taxable_amount: string; cgst_amount: string; sgst_amount: string; igst_amount: string; total_amount: string };
type OutputRow = Tax & { invoice_date: string; invoice_number: string; customer_name: string; gstin: string | null };
type CreditRow = Tax & {
  credit_note_date: string; credit_note_number: string; customer_name: string; gstin: string | null; invoice_number: string | null;
};
type InputRow = Tax & {
  entry_date: string; entry_number: string; vendor_name: string; gstin: string | null; invoice_number: string | null;
};
type Tab = "output" | "credit" | "input";

const n = (v: unknown) => Number(v ?? 0) || 0;
const taxOf = (r: Tax) => n(r.cgst_amount) + n(r.sgst_amount) + n(r.igst_amount);
const r2 = (v: number) => Math.round(v * 100) / 100;
const pad = (x: number) => String(x).padStart(2, "0");
const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** The last 24 months, newest first, as return periods. */
function monthOptions() {
  const now = new Date();
  return Array.from({ length: 24 }, (_, i) => {
    const first = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const last = new Date(first.getFullYear(), first.getMonth() + 1, 0);
    return {
      value: `${iso(first)}|${iso(last)}`,
      label: first.toLocaleDateString("en-IN", { month: "long", year: "numeric" }),
      meta: i === 0 ? "This month" : undefined,
    };
  });
}
const CUSTOM = "custom";

const money = (key: keyof Tax) => ({
  key, className: "text-right", sortable: true,
  header: { taxable_amount: "Taxable", cgst_amount: "CGST", sgst_amount: "SGST", igst_amount: "IGST", total_amount: "Total" }[key],
  render: (r: Tax) => formatRupees(r[key]),
});
const taxCols = (["taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"] as const).map(money);

const outputColumns: Column<OutputRow>[] = [
  { key: "invoice_date", header: "Date", sortable: true, render: (r) => formatDate(r.invoice_date) },
  { key: "invoice_number", header: "Invoice No.", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "gstin", header: "GSTIN", render: (r) => r.gstin || <span className="text-muted-foreground">Unregistered</span> },
  ...taxCols,
];
const creditColumns: Column<CreditRow>[] = [
  { key: "credit_note_date", header: "Date", sortable: true, render: (r) => formatDate(r.credit_note_date) },
  { key: "credit_note_number", header: "Credit Note", sortable: true },
  { key: "invoice_number", header: "Against Invoice", render: (r) => r.invoice_number || <span className="text-muted-foreground">On account</span> },
  { key: "customer_name", header: "Customer", sortable: true },
  { key: "gstin", header: "GSTIN", render: (r) => r.gstin || <span className="text-muted-foreground">Unregistered</span> },
  ...taxCols,
];
const inputColumns: Column<InputRow>[] = [
  { key: "entry_date", header: "Date", sortable: true, render: (r) => formatDate(r.entry_date) },
  { key: "entry_number", header: "GRN No.", sortable: true },
  { key: "vendor_name", header: "Vendor", sortable: true },
  { key: "gstin", header: "GSTIN", render: (r) => r.gstin || <span className="text-muted-foreground">Unregistered</span> },
  { key: "invoice_number", header: "Vendor Bill", render: (r) => r.invoice_number || "—" },
  ...taxCols,
];

const TABS: { value: Tab; label: string }[] = [
  { value: "output", label: "Sales (output tax)" },
  { value: "credit", label: "Credit notes" },
  { value: "input", label: "Purchases (input tax)" },
];

function useRegister<T>(path: string, from: string, to: string) {
  return useQuery({
    queryKey: ["gst", path, from, to],
    queryFn: async () => (await api.get(`/finance/gst/${path}`, { params: { from_date: from, to_date: to } })).data.data as T[],
    enabled: !!from && !!to && from <= to,
  });
}

export default function GSTRegisterPage() {
  const months = useMemo(monthOptions, []);
  const [period, setPeriod] = useState(months[0].value);
  const [customFrom, setCustomFrom] = useState(months[0].value.split("|")[0]);
  const [customTo, setCustomTo] = useState(months[0].value.split("|")[1]);
  const [tab, setTab] = useState<Tab>("output");
  const [search, setSearch] = useState("");

  const [from, to] = period === CUSTOM ? [customFrom, customTo] : period.split("|");
  const badRange = !!from && !!to && from > to;
  const output = useRegister<OutputRow>("output", from, to);
  const credit = useRegister<CreditRow>("credit-notes", from, to);
  const input = useRegister<InputRow>("input", from, to);

  const outputTax = r2((output.data ?? []).reduce((s, r) => s + taxOf(r), 0));
  const creditTax = r2((credit.data ?? []).reduce((s, r) => s + taxOf(r), 0));
  const inputTax = r2((input.data ?? []).reduce((s, r) => s + taxOf(r), 0));
  const netOutput = r2(outputTax - creditTax);
  const net = r2(netOutput - inputTax);
  const loaded = output.isSuccess && credit.isSuccess && input.isSuccess;
  const failed = [output, credit, input].find((q) => q.isError);

  const current = tab === "output" ? output : tab === "credit" ? credit : input;
  const term = search.trim().toLowerCase();
  const rows = useMemo(() => {
    const data = (current.data ?? []) as (Tax & Record<string, unknown>)[];
    if (!term) return data;
    const keys = ["invoice_number", "credit_note_number", "entry_number", "customer_name", "vendor_name", "gstin"];
    return data.filter((r) => keys.some((k) => String(r[k] ?? "").toLowerCase().includes(term)));
  }, [current.data, term]);
  const totals = (["taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"] as const)
    .map((k) => [k, r2(rows.reduce((s, r) => s + n(r[k]), 0))] as const);

  const periodLabel = period === CUSTOM ? `${formatDate(from)} – ${formatDate(to)}` : months.find((m) => m.value === period)?.label ?? "";
  const download = () => {
    const base = tab === "output"
      ? [{ key: "invoice_date", header: "Date" }, { key: "invoice_number", header: "Invoice No" }, { key: "customer_name", header: "Customer" }]
      : tab === "credit"
        ? [{ key: "credit_note_date", header: "Date" }, { key: "credit_note_number", header: "Credit Note" }, { key: "invoice_number", header: "Against Invoice" }, { key: "customer_name", header: "Customer" }]
        : [{ key: "entry_date", header: "Date" }, { key: "entry_number", header: "GRN No" }, { key: "vendor_name", header: "Vendor" }, { key: "invoice_number", header: "Vendor Bill" }];
    exportRowsToCsv(`GST_${tab}_${from}_${to}`, [
      ...base, { key: "gstin", header: "GSTIN" },
      { key: "taxable_amount", header: "Taxable" }, { key: "cgst_amount", header: "CGST" }, { key: "sgst_amount", header: "SGST" },
      { key: "igst_amount", header: "IGST" }, { key: "total_amount", header: "Total" },
    ], rows);
  };

  const cardValue = (v: number) => (loaded ? formatRupees(Math.abs(v)) : failed ? "—" : "…");

  return (
    <div className="p-8 space-y-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">FINANCE / GST</p>
          <h1 className="text-2xl font-bold tracking-tight">GST Summary</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Tax on sales, credit notes and purchases for a return period.
          </p>
        </div>
        <div className="flex items-end gap-2 flex-wrap">
          <div className="w-56">
            <label className="block text-xs font-medium text-muted-foreground mb-1">Period</label>
            <SearchableSelect
              value={period}
              onChange={(v) => setPeriod(v || months[0].value)}
              placeholder="Select period…"
              accent={BLUE}
              clearable={false}
              options={[...months, { value: CUSTOM, label: "Custom range…" }]}
            />
          </div>
          {period === CUSTOM && (
            <>
              <div className="w-40">
                <label className="block text-xs font-medium text-muted-foreground mb-1">From</label>
                <DatePicker value={customFrom} onChange={setCustomFrom} />
              </div>
              <div className="w-40">
                <label className="block text-xs font-medium text-muted-foreground mb-1">To</label>
                <DatePicker value={customTo} onChange={setCustomTo} />
              </div>
            </>
          )}
        </div>
      </div>
      {badRange && <p className="text-sm text-red-600" role="alert">The From date is after the To date.</p>}
      {failed && (
        <div className="flex items-center gap-3 text-sm text-red-600" role="alert">
          {parseApiError(failed.error, "The GST registers could not be loaded.")}
          <button onClick={() => { output.refetch(); credit.refetch(); input.refetch(); }}
            className="px-3 py-1 rounded-lg border border-red-300 text-xs font-semibold hover:bg-red-50">Try again</button>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4" data-testid="gst-cards">
        <div className="bg-card border border-border rounded-2xl p-6">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">OUTPUT TAX</p>
          <p className="text-2xl font-bold tracking-tight tabular-nums mt-1" style={{ color: BLUE }} data-testid="card-output">{cardValue(netOutput)}</p>
          <p className="text-xs text-muted-foreground mt-1">
            {loaded ? <>On sales {formatRupees(outputTax)}{creditTax ? <> less credit notes {formatRupees(creditTax)}</> : null}</> : "GST charged on sales"}
          </p>
        </div>
        <div className="bg-card border border-border rounded-2xl p-6">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">INPUT TAX CREDIT</p>
          <p className="text-2xl font-bold tracking-tight tabular-nums mt-1" style={{ color: TEAL }} data-testid="card-input">{cardValue(inputTax)}</p>
          <p className="text-xs text-muted-foreground mt-1">GST paid on purchases (GRNs)</p>
        </div>
        <div className="bg-card border border-border rounded-2xl p-6">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{net >= 0 ? "NET GST PAYABLE" : "CREDIT CARRIED FORWARD"}</p>
          <p className="text-2xl font-bold tracking-tight tabular-nums mt-1" style={{ color: net >= 0 ? "#1D0DB0" : "#0F78FF" }} data-testid="card-net">{cardValue(net)}</p>
          <p className="text-xs text-muted-foreground mt-1">Output tax less input credit · {periodLabel}</p>
        </div>
      </div>

      <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.value}
            role="tab"
            aria-selected={tab === t.value}
            onClick={() => { setTab(t.value); setSearch(""); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
              tab === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">
              {tab === "output" ? "SALES REGISTER" : tab === "credit" ? "CREDIT NOTES REGISTER" : "PURCHASE REGISTER"} · {periodLabel}
            </p>
            <p className="text-sm font-medium mt-0.5">
              {rows.length} {tab === "output" ? "invoice" : tab === "credit" ? "credit note" : "GRN"}{rows.length !== 1 ? "s" : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="search"
              className="w-64 rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="Search number, party, GSTIN"
              aria-label="Search register"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button
              onClick={download}
              disabled={rows.length === 0}
              className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-sm font-semibold border border-input hover:bg-muted disabled:opacity-50"
            >
              <Download className="h-4 w-4" /> Download CSV
            </button>
          </div>
        </div>
        <div className="p-6 space-y-3">
          {tab === "output" ? (
            <DataTable columns={outputColumns} data={rows as OutputRow[]} loading={output.isLoading} rowKey={(r) => r.invoice_number}
              emptyMessage={term ? `No invoices match "${search.trim()}".` : "No invoices in this period."}
              error={output.isError ? parseApiError(output.error, "The sales register could not be loaded.") : null} onRetry={() => output.refetch()} />
          ) : tab === "credit" ? (
            <DataTable columns={creditColumns} data={rows as CreditRow[]} loading={credit.isLoading} rowKey={(r) => r.credit_note_number}
              emptyMessage={term ? `No credit notes match "${search.trim()}".` : "No credit notes in this period."}
              error={credit.isError ? parseApiError(credit.error, "The credit notes could not be loaded.") : null} onRetry={() => credit.refetch()} />
          ) : (
            <DataTable columns={inputColumns} data={rows as InputRow[]} loading={input.isLoading} rowKey={(r) => r.entry_number}
              emptyMessage={term ? `No GRNs match "${search.trim()}".` : "No GRNs in this period."}
              error={input.isError ? parseApiError(input.error, "The purchase register could not be loaded.") : null} onRetry={() => input.refetch()} />
          )}
          {rows.length > 0 && (
            <div className="flex flex-wrap justify-end gap-x-6 gap-y-1 text-sm font-semibold border-t border-border pt-3" data-testid="register-totals">
              <span className="mr-auto">Total · {rows.length} row{rows.length !== 1 ? "s" : ""}</span>
              {totals.map(([k, v]) => (
                <span key={k}><span className="text-muted-foreground font-normal">{({ taxable_amount: "Taxable", cgst_amount: "CGST", sgst_amount: "SGST", igst_amount: "IGST", total_amount: "Total" })[k]}:</span> {formatRupees(v)}</span>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
