"use client";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileDown, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";

export type BulkKind = "invoices" | "packing-lists" | "delivery-challans" | "order-forms"
  | "retail-bills" | "retail-estimates" | "retail-returns" | "retail-receipts" | "retail-orders" | "retail-packing-lists";

const KIND_LABEL: Record<BulkKind, string> = {
  invoices: "Invoices",
  "packing-lists": "Packing lists",
  "delivery-challans": "Delivery challans",
  "order-forms": "Order forms",
  "retail-bills": "Retail bills",
  "retail-estimates": "Retail estimates",
  "retail-returns": "Retail returns",
  "retail-receipts": "Receipts",
  "retail-orders": "Retail orders",
  "retail-packing-lists": "Retail packing lists",
};
const STATUSES: Record<BulkKind, { value: string; label: string }[]> = {
  invoices: [{ value: "unpaid", label: "Unpaid" }, { value: "partial", label: "Part paid" }, { value: "paid", label: "Paid" }, { value: "cancelled", label: "Cancelled" }],
  "packing-lists": [{ value: "dispatched", label: "Dispatched" }, { value: "cancelled", label: "Cancelled" }],
  "delivery-challans": [{ value: "dispatched", label: "Dispatched" }, { value: "cancelled", label: "Cancelled" }],
  "order-forms": [{ value: "confirmed", label: "Confirmed" }, { value: "partial", label: "Part packed" }, { value: "completed", label: "Completed" }, { value: "cancelled", label: "Cancelled" }],
  "retail-bills": [{ value: "paid", label: "Paid" }, { value: "partially_paid", label: "Part paid" }, { value: "unpaid", label: "Unpaid" }, { value: "cancelled", label: "Cancelled" }],
  "retail-estimates": [{ value: "draft", label: "Draft" }, { value: "sent", label: "Sent" }, { value: "accepted", label: "Accepted" }, { value: "rejected", label: "Rejected" }, { value: "converted", label: "Billed" }],
  "retail-returns": [],
  "retail-receipts": [{ value: "active", label: "Active" }, { value: "cancelled", label: "Cancelled" }],
  "retail-orders": [{ value: "open", label: "Open" }, { value: "partial", label: "Part packed" }, { value: "completed", label: "Completed" }, { value: "cancelled", label: "Cancelled" }],
  "retail-packing-lists": [{ value: "packed", label: "Packed" }, { value: "invoiced", label: "Invoiced" }, { value: "cancelled", label: "Cancelled" }],
};
const inputCls = "h-11 w-full rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring";

/** "Bulk PDF" button: opens the filters and downloads every matching document
 *  as one PDF (to print) or a ZIP of separate PDFs. */
export function BulkPdfButton({ kinds, className }: { kinds: BulkKind[]; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}
        className={className ?? "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm font-medium hover:bg-muted"}>
        <FileDown className="h-4 w-4" /> Bulk PDF
      </button>
      {open && <BulkPdfDialog kinds={kinds} onClose={() => setOpen(false)} />}
    </>
  );
}

function BulkPdfDialog({ kinds, onClose }: { kinds: BulkKind[]; onClose: () => void }) {
  const [kind, setKind] = useState<BulkKind>(kinds[0]);
  const [customer, setCustomer] = useState("");
  const [agent, setAgent] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [minAmt, setMinAmt] = useState("");
  const [maxAmt, setMaxAmt] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [format, setFormat] = useState<"pdf" | "zip">("pdf");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const retail = kind.startsWith("retail-");

  // Customers differ between retail and the rest; the status list differs per kind.
  useEffect(() => { setCustomer(""); setAgent(""); setStatus(""); }, [retail]);
  useEffect(() => { setStatus(""); }, [kind]);

  const options = useQuery({
    queryKey: ["bulk-pdf-options", retail ? "retail" : "sales"],
    queryFn: async () => (await api.get("/documents/bulk/options", { params: { kind } })).data.data as {
      customers: { id: string; name: string }[]; agents: { id: string; name: string }[];
    },
  });
  const params = {
    customer_id: customer || undefined, agent_id: agent || undefined,
    from_date: from || undefined, to_date: to || undefined,
    min_amount: minAmt || undefined, max_amount: maxAmt || undefined,
    status: status || undefined, search: search.trim() || undefined,
  };
  const [debounced, setDebounced] = useState(JSON.stringify(params));
  const key = JSON.stringify(params);
  useEffect(() => { const t = setTimeout(() => setDebounced(key), 300); return () => clearTimeout(t); }, [key]);
  const count = useQuery({
    queryKey: ["bulk-pdf-count", kind, debounced],
    queryFn: async () => (await api.get(`/documents/bulk/${kind}/count`, { params: JSON.parse(debounced) })).data.data as {
      count: number; limit: number; numbers: string[];
    },
    retry: false,
  });
  const n = count.data?.count ?? 0;
  const tooMany = !!count.data && n > count.data.limit;

  async function download() {
    setBusy(true);
    setError("");
    try {
      const res = await api.get(`/documents/bulk/${kind}`, { params: { ...params, format }, responseType: "blob", timeout: 600000 });
      const name = /filename="([^"]+)"/.exec(String(res.headers["content-disposition"] ?? ""))?.[1] ?? `${kind}.${format}`;
      const url = URL.createObjectURL(res.data as Blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      // The error body comes back as a Blob: read it to show the message.
      const data = (e as { response?: { data?: unknown } })?.response?.data;
      let msg = "";
      if (data instanceof Blob) {
        try {
          const j = JSON.parse(await data.text());
          msg = j?.error?.message ?? j?.detail ?? "";
        } catch { /* not JSON */ }
      }
      setError(msg || parseApiError(e, "Could not download the PDFs."));
    } finally {
      setBusy(false);
    }
  }

  const clear = () => { setCustomer(""); setAgent(""); setFrom(""); setTo(""); setMinAmt(""); setMaxAmt(""); setStatus(""); setSearch(""); };
  const Label = ({ children }: { children: React.ReactNode }) => <label className="block text-xs font-medium text-muted-foreground mb-1">{children}</label>;

  return (
    <ModalShell onClose={onClose} maxWidth="max-w-2xl">
      <div className="flex items-center justify-between border-b border-border px-5 py-3">
        <h2 className="text-base font-semibold">Bulk PDF download</h2>
        <button type="button" onClick={onClose} aria-label="Close" className="p-1 text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="space-y-4 px-5 py-4">
        {kinds.length > 1 && (
          <div className="flex flex-wrap gap-1 rounded-xl bg-muted/50 p-1" role="tablist" aria-label="Document type">
            {kinds.map((k) => (
              <button key={k} type="button" role="tab" aria-selected={kind === k} onClick={() => setKind(k)}
                className={`flex-1 rounded-lg px-3 py-1.5 text-sm font-medium ${kind === k ? "bg-background shadow-sm" : "text-muted-foreground"}`}>
                {KIND_LABEL[k]}
              </button>
            ))}
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className={retail ? "sm:col-span-2" : ""}>
            <Label>Customer</Label>
            <SearchableSelect value={customer} onChange={(v) => setCustomer(v || "")} placeholder="All customers" clearable
              options={(options.data?.customers ?? []).map((c) => ({ value: c.id, label: c.name }))} />
          </div>
          {!retail && (
            <div>
              <Label>Agent</Label>
              <SearchableSelect value={agent} onChange={(v) => setAgent(v || "")} placeholder="All agents" clearable
                options={(options.data?.agents ?? []).map((a) => ({ value: a.id, label: a.name }))} />
            </div>
          )}
          <div>
            <Label>From date</Label>
            <div className="[&_button]:h-11"><DatePicker value={from} onChange={(v) => setFrom(v || "")} max={to || undefined} placeholder="Any date" /></div>
          </div>
          <div>
            <Label>To date</Label>
            <div className="[&_button]:h-11"><DatePicker value={to} onChange={(v) => setTo(v || "")} min={from || undefined} placeholder="Any date" /></div>
          </div>
          <div>
            <Label>{kind === "retail-packing-lists" ? "Pieces from" : "Amount from (₹)"}</Label>
            <input type="number" min="0" value={minAmt} onChange={(e) => setMinAmt(e.target.value)} className={inputCls} placeholder="Any" aria-label={kind === "retail-packing-lists" ? "Pieces from" : "Amount from"} />
          </div>
          <div>
            <Label>{kind === "retail-packing-lists" ? "Pieces up to" : "Amount up to (₹)"}</Label>
            <input type="number" min="0" value={maxAmt} onChange={(e) => setMaxAmt(e.target.value)} className={inputCls} placeholder="Any" aria-label={kind === "retail-packing-lists" ? "Pieces up to" : "Amount up to"} />
          </div>
          {STATUSES[kind].length > 0 && (
            <div>
              <Label>Status</Label>
              <SearchableSelect value={status} onChange={(v) => setStatus(v || "")} placeholder="Any status" clearable options={STATUSES[kind]} />
            </div>
          )}
          <div className={STATUSES[kind].length > 0 ? "" : "sm:col-span-2"}>
            <Label>Number contains</Label>
            <input value={search} onChange={(e) => setSearch(e.target.value)} className={inputCls}
              placeholder={kind === "order-forms" ? "Order or buyer PO no." : kind === "retail-receipts" ? "Receipt no." : "Document no."} aria-label="Number contains" />
          </div>
        </div>
        {(kind === "packing-lists" || kind === "delivery-challans") && (
          <p className="text-[11px] text-muted-foreground">Amount is the packed goods&apos; value; the agent is the order form&apos;s.</p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border px-4 py-3">
          <div className="text-sm" aria-live="polite" aria-label="Matching documents">
            {count.isLoading ? "Counting…" : count.isError ? <span className="text-destructive">{parseApiError(count.error, "Could not count.")}</span> : (
              <>
                <b>{n}</b> {KIND_LABEL[kind].toLowerCase()} match
                {n > 0 && count.data!.numbers.length > 0 && (
                  <span className="block text-[11px] text-muted-foreground truncate max-w-[22rem]">
                    {count.data!.numbers.join(", ")}{n > count.data!.numbers.length ? ", …" : ""}
                  </span>
                )}
                {tooMany && <span className="block text-[11px] text-destructive">At most {count.data!.limit} at a time — narrow the filters.</span>}
              </>
            )}
          </div>
          <button type="button" onClick={clear} className="text-xs underline text-muted-foreground">Clear filters</button>
        </div>

        <div className="flex flex-wrap gap-4 text-sm" role="radiogroup" aria-label="File type">
          <label className="flex items-center gap-2">
            <input type="radio" checked={format === "pdf"} onChange={() => setFormat("pdf")} /> One PDF (to print)
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={format === "zip"} onChange={() => setFormat("zip")} /> ZIP (a PDF each)
          </label>
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-5 py-3">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm">Close</button>
        <button type="button" onClick={download} disabled={busy || !n || tooMany}
          className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground disabled:opacity-50">
          <FileDown className="h-4 w-4" />
          {busy ? `Preparing ${n}…` : `Download ${n || ""}`.trim()}
        </button>
      </div>
    </ModalShell>
  );
}
