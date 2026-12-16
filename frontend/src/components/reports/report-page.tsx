"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileDown, Download } from "lucide-react";
import api from "@/lib/api";
import { DataTable, Column } from "@/components/shared/data-table";
import { DateRangeFilter, RangePreset, todayString } from "@/components/shared/date-picker";
import { SearchableSelect, SelectOption } from "@/components/shared/searchable-select";
import { exportRowsToCsv, CsvColumn } from "@/lib/csv-export";
import { parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { formatDate } from "@/lib/format";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

const INDIGO = "#0049A7";

const REPORT_PRESETS: RangePreset[] = [
  { label: "7D", value: 7 },
  { label: "30D", value: 30 },
  { label: "90D", value: 90 },
  { label: "YTD", value: "ytd" },
];

export interface ReportFilterConfig {
  key: string;
  label: string;
  options: SelectOption[];
  width?: string;
}

export interface ReportTotalConfig {
  key: string;
  label: string;
  format?: (v: number) => string;
}

interface ReportPageProps<T extends Record<string, unknown>> {
  breadcrumb: string;
  title: string;
  description: string;
  queryKey: string;
  endpoint: string;
  dateRange?: boolean;
  filters?: ReportFilterConfig[];
  columns: Column<T>[];
  csvColumns?: CsvColumn[];
  totals?: ReportTotalConfig[];
  accent?: string;
  /** Shown between the totals and the table (a chart, say), from the rows on screen. */
  extra?: (rows: T[]) => ReactNode;
  /** The endpoint pages its results: fetch every page, not just the first. */
  paged?: boolean;
}

export function ReportPage<T extends Record<string, unknown>>({
  breadcrumb, title, description, queryKey, endpoint,
  dateRange = true, filters = [], columns, csvColumns, totals, accent = INDIGO, extra, paged = false,
}: ReportPageProps<T>) {
  const today = todayString();
  const now = new Date();
  const firstOfMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-01`;
  const [from, setFrom] = useState(firstOfMonth);
  const [to, setTo] = useState(today);
  const [filterValues, setFilterValues] = useState<Record<string, string>>({});
  const [pdfBusy, setPdfBusy] = useState(false);

  const [search, setSearch] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: [queryKey, dateRange ? from : null, dateRange ? to : null, filterValues],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (dateRange) {
        params.from_date = from;
        params.to_date = to;
      }
      filters.forEach((f) => {
        if (filterValues[f.key]) params[f.key] = filterValues[f.key];
      });
      if (!paged) {
        const res = await api.get(endpoint, { params });
        return (res.data.data ?? []) as T[];
      }
      const all: T[] = [];
      for (let page = 1; page <= 200; page++) {
        const res = await api.get(endpoint, { params: { ...params, page, page_size: 500 } });
        const batch = (res.data.data ?? []) as T[];
        all.push(...batch);
        if (batch.length === 0 || all.length >= Number(res.data.meta?.total ?? all.length)) break;
      }
      return all;
    },
    retry: retryUnlessClientError,
  });

  // Search across every text the row carries (numbers, names, statuses…).
  const term = search.trim().toLowerCase();
  const rows = useMemo(() => {
    const all = data ?? [];
    if (!term) return all;
    return all.filter((r) => Object.values(r).some((v) => typeof v === "string" && v.toLowerCase().includes(term)));
  }, [data, term]);
  // Dates read as dates: a column without its own renderer that holds YYYY-MM-DD.
  const shownColumns = useMemo(() => columns.map((c) => (c.render ? c : {
    ...c,
    render: (r: T) => {
      const v = r[c.key as keyof T];
      return typeof v === "string" && ISO_DATE.test(v) ? formatDate(v) : (v as ReactNode) ?? "—";
    },
  })), [columns]);

  const totalValues = totals?.map((t) => ({
    ...t,
    value: rows.reduce((acc, r) => acc + Number(r[t.key] ?? 0), 0),
  }));

  const pdfColumns = csvColumns ?? columns.map((c) => ({ key: String(c.key), header: c.header }));

  async function handleExportPdf() {
    setPdfBusy(true);
    try {
      const subtitleParts: string[] = [];
      if (dateRange) subtitleParts.push(`${formatDate(from)} to ${formatDate(to)}`);
      if (term) subtitleParts.push(`Search: ${search.trim()}`);
      Object.entries(filterValues).forEach(([key, val]) => {
        if (!val) return;
        const f = filters.find((x) => x.key === key);
        const opt = f?.options.find((o) => o.value === val);
        if (f && opt) subtitleParts.push(`${f.label}: ${opt.label}`);
      });
      const res = await api.post(
        "/reports/export/pdf",
        {
          title,
          subtitle: subtitleParts.join("  •  "),
          columns: pdfColumns,
          rows,
          totals: totalValues?.map((t) => ({
            label: t.label,
            value: t.format ? t.format(t.value) : t.value.toLocaleString("en-IN"),
          })) ?? [],
        },
        { responseType: "blob" },
      );
      const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
      const disposition = res.headers["content-disposition"] as string | undefined;
      const match = disposition?.match(/filename="?([^"]+)"?/);
      const filename = match?.[1] ?? `${title.replace(/\s+/g, "_")}.pdf`;
      const a = document.createElement("a");
      a.href = blobUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
    } finally {
      setPdfBusy(false);
    }
  }

  return (
    <div className="p-8 space-y-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            {breadcrumb}
          </p>
          <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
          <p className="text-sm text-muted-foreground mt-1">{description}</p>
        </div>

        <div className="flex items-end gap-2 flex-wrap">
          {filters.map((f) => (
            <div key={f.key} style={{ width: f.width ?? "180px" }}>
              <SearchableSelect
                value={filterValues[f.key] ?? ""}
                onChange={(v) => setFilterValues((s) => ({ ...s, [f.key]: v }))}
                placeholder={f.label}
                accent={accent}
                options={[{ value: "", label: `All — ${f.label}` }, ...f.options]}
              />
            </div>
          ))}

          {dateRange && (
            <div className="flex-shrink-0">
              <DateRangeFilter
                from={from} to={to} accent={accent} presets={REPORT_PRESETS}
                onChange={(f, t) => { setFrom(f); setTo(t); }}
              />
            </div>
          )}

          <button
            onClick={() => refetch()}
            className="px-3 py-2.5 rounded-xl text-xs font-semibold text-white transition-all hover:opacity-90 active:scale-95 flex-shrink-0"
            style={{ background: accent }}
          >
            Apply
          </button>

          <button
            onClick={() => exportRowsToCsv(title.replace(/\s+/g, "_"), pdfColumns, rows)}
            disabled={rows.length === 0}
            className="flex items-center gap-1.5 px-3 py-2.5 rounded-xl text-xs font-semibold border border-border transition-all hover:bg-muted/50 disabled:opacity-40 flex-shrink-0"
          >
            <Download className="h-3.5 w-3.5" /> CSV
          </button>

          <button
            onClick={handleExportPdf}
            disabled={rows.length === 0 || pdfBusy}
            className="flex items-center gap-1.5 px-3 py-2.5 rounded-xl text-xs font-semibold border border-border transition-all hover:bg-muted/50 disabled:opacity-40 flex-shrink-0"
          >
            <FileDown className="h-3.5 w-3.5" /> {pdfBusy ? "Generating…" : "PDF"}
          </button>
        </div>
      </div>

      {isError && (
        <div className="flex items-center gap-3 text-sm text-red-600" role="alert">
          {parseApiError(error, "This report could not be loaded.")}
          <button onClick={() => refetch()} className="px-3 py-1 rounded-lg border border-red-300 text-xs font-semibold hover:bg-red-50">
            Try again
          </button>
        </div>
      )}

      {totalValues && totalValues.length > 0 && rows.length > 0 && (
        <div data-testid="report-totals" className={`grid grid-cols-1 sm:grid-cols-2 gap-4 ${totalValues.length >= 4 ? "lg:grid-cols-4" : "lg:grid-cols-3"}`}>
          {totalValues.map((t) => (
            <div key={t.key} className="bg-card border border-border rounded-2xl p-6">
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">
                {t.label}
              </p>
              <p className="text-2xl font-bold tracking-tight tabular-nums mt-1">
                {t.format ? t.format(t.value) : t.value.toLocaleString("en-IN")}
              </p>
            </div>
          ))}
        </div>
      )}

      {extra && rows.length > 0 && extra(rows)}

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">RESULTS</p>
            <p className="text-sm font-medium mt-0.5">
              {data ? `${rows.length}${term ? ` of ${data.length}` : ""} record${rows.length !== 1 ? "s" : ""}` : isError ? "—" : "Loading…"}
            </p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search this report"
            aria-label="Search this report"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="p-0">
          <DataTable
            columns={shownColumns}
            data={rows}
            loading={isLoading}
            emptyMessage={term ? `Nothing matches "${search.trim()}".` : "Nothing in this period."}
            error={isError ? parseApiError(error, "This report could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
