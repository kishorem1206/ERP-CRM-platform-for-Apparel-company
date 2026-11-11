"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { FileSpreadsheet, FileText } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DateRangeBar, defaultRange } from "@/components/retail/date-range";
import { RETAIL_ACCENT, rupees, type RetailCustomer } from "@/lib/retail";

interface ReportMeta { key: string; title: string; description: string; needs_customer?: boolean; as_of?: boolean }
interface Column { key: string; header: string; type: string }
interface Report { title: string; subtitle: string; columns: Column[]; rows: Record<string, unknown>[]; totals: { label: string; value: string | number; type: string }[] }

function fmt(v: unknown, type: string): string {
  if (v === null || v === undefined || v === "") return "—";
  if (type === "money") return rupees(v as string, 2);
  if (type === "pct") return `${Number(v).toFixed(1)}%`;
  if (type === "qty") return String(Number(v));
  if (type === "date") return new Date(`${String(v).slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  return String(v);
}
const isNum = (t: string) => ["money", "pct", "qty", "int"].includes(t);

function Reports() {
  const router = useRouter();
  const params = useSearchParams();
  const selected = params?.get("r") ?? "daily_sales";
  const [[from, to], setRange] = useState(defaultRange);
  const [customerId, setCustomerId] = useState("");
  const [customerSearch, setCustomerSearch] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const list = useQuery({ queryKey: ["retail-report-list"], queryFn: async () => (await api.get("/retail/reports")).data.data as ReportMeta[] });
  const meta = (list.data ?? []).find((r) => r.key === selected);
  const customers = useQuery({
    queryKey: ["retail-customers", "report-pick", customerSearch],
    queryFn: async () => (await api.get("/retail/customers", { params: { search: customerSearch || undefined, page_size: 50, sort: "spending" } })).data.data as RetailCustomer[],
    enabled: !!meta?.needs_customer,
  });
  const ready = !!meta && (!meta.needs_customer || !!customerId);
  const query = { from_date: from, to_date: to, customer_id: customerId || undefined };
  const report = useQuery({
    queryKey: ["retail-report", selected, from, to, customerId],
    queryFn: async () => (await api.get(`/retail/reports/${selected}`, { params: query })).data.data as Report,
    enabled: ready,
    retry: false,
  });

  async function download(format: "xlsx" | "pdf") {
    setBusy(format);
    setError("");
    try {
      const res = await api.get(`/retail/reports/${selected}`, { params: { ...query, format }, responseType: "blob" });
      const disposition = String(res.headers["content-disposition"] ?? "");
      const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `${selected}.${format}`;
      const url = URL.createObjectURL(res.data as Blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(parseApiError(e, "Could not export this report."));
    } finally {
      setBusy("");
    }
  }

  const r = report.data;
  return (
    <div className="p-8 space-y-6">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETAIL</p>
        <h1 className="text-2xl font-bold tracking-tight">Retail Reports</h1>
        <p className="text-sm text-muted-foreground mt-1">Pick a report and a period. Every report exports to Excel and PDF with the same numbers you see.</p>
      </div>
      <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
        <nav className="space-y-1">
          {(list.data ?? []).map((m) => (
            <button key={m.key} onClick={() => router.replace(`/sales/retail/reports?r=${m.key}`)}
              className={`w-full text-left rounded-xl px-3 py-2 text-sm ${m.key === selected ? "bg-card border border-border font-semibold shadow-sm" : "text-muted-foreground hover:text-foreground hover:bg-muted/40"}`}>
              {m.title}
            </button>
          ))}
        </nav>
        <div className="space-y-4 min-w-0">
          {meta && (
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-lg font-semibold">{meta.title}</p>
                <p className="text-sm text-muted-foreground">{meta.description}</p>
              </div>
              <div className="flex gap-2">
                <button onClick={() => download("xlsx")} disabled={!ready || !!busy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold hover:bg-muted disabled:opacity-50">
                  <FileSpreadsheet className="h-3.5 w-3.5" /> {busy === "xlsx" ? "Preparing…" : "Excel"}
                </button>
                <button onClick={() => download("pdf")} disabled={!ready || !!busy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold hover:bg-muted disabled:opacity-50">
                  <FileText className="h-3.5 w-3.5" /> {busy === "pdf" ? "Preparing…" : "PDF"}
                </button>
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3">
            {meta?.as_of ? <p className="text-xs text-muted-foreground">Shows the position as of today.</p> : <DateRangeBar from={from} to={to} onChange={(f, t) => setRange([f, t])} />}
            {meta?.needs_customer && (
              <div className="w-72">
                <SearchableSelect value={customerId} onChange={setCustomerId} accent={RETAIL_ACCENT} placeholder="Pick a customer"
                  options={(customers.data ?? []).map((c) => ({ value: c.id, label: c.name, meta: c.mobile }))} />
              </div>
            )}
            {meta?.needs_customer && (
              <input className="rounded-lg border border-input bg-background px-3 py-1.5 text-xs" placeholder="Narrow the customer list…" value={customerSearch} onChange={(e) => setCustomerSearch(e.target.value)} />
            )}
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
          {report.isError && <p className="text-sm text-destructive">{parseApiError(report.error, "Could not run this report.")}</p>}
          {meta?.needs_customer && !customerId && <p className="text-sm text-muted-foreground">Pick a customer to see their history.</p>}
          {report.isLoading && ready && <p className="text-sm text-muted-foreground">Loading…</p>}
          {r && (
            <>
              {r.totals.length > 0 && (
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {r.totals.map((t) => (
                    <div key={t.label} className="rounded-2xl border border-border bg-card p-3">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{t.label}</p>
                      <p className="mt-0.5 text-lg font-semibold tabular-nums">{fmt(t.value, t.type)}</p>
                    </div>
                  ))}
                </div>
              )}
              <p className="text-xs text-muted-foreground">{r.subtitle} · {r.rows.length} row{r.rows.length === 1 ? "" : "s"}</p>
              <div className="bg-card border border-border rounded-2xl overflow-x-auto max-h-[60vh]">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-card">
                    <tr className="border-b border-border text-left text-xs text-muted-foreground">
                      {r.columns.map((c) => <th key={c.key} className={`px-3 py-2.5 font-medium whitespace-nowrap ${isNum(c.type) ? "text-right" : ""}`}>{c.header}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {r.rows.length === 0 && <tr><td colSpan={r.columns.length} className="px-3 py-6 text-center text-muted-foreground">Nothing for this period</td></tr>}
                    {r.rows.map((row, i) => (
                      <tr key={i} className="border-b border-border last:border-0">
                        {r.columns.map((c) => (
                          <td key={c.key} className={`px-3 py-2 whitespace-nowrap ${isNum(c.type) ? "text-right tabular-nums" : ""}`}>{fmt(row[c.key], c.type)}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default function RetailReportsPage() {
  return <Suspense fallback={null}><Reports /></Suspense>;
}
