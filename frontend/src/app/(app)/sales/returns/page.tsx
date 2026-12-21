"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X, Printer } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate, formatRupees } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { fetchAll, localToday } from "@/components/sales/sales-lines";
import { DatePicker } from "@/components/shared/date-picker";
import { Can } from "@/lib/permissions";
import { DISPOSITION_OPTIONS, InvoiceReturnForm } from "@/components/sales/invoice-return-form";

const TEAL = "#8174F5";

const DISPOSITION_LABEL: Record<string, string> = Object.fromEntries(DISPOSITION_OPTIONS.map((o) => [o.value, o.label]));

type SalesReturn = {
  id: string;
  return_number: string;
  delivery_id: string | null;
  delivery_number: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  credit_note: { id: string; credit_note_number: string; total_amount: string } | null;
  customer_name: string | null;
  return_date: string;
  status: string;
  reason: string | null;
  items: { delivery_item_id: string | null; quantity: string; disposition: string }[];
};
type Row = SalesReturn & { pieces: number; dispositions: string };

interface ChallanLite {
  id: string; delivery_number: string; sales_order_number: string | null; customer_name: string | null;
  delivery_date: string;
  items: { id: string; quantity: string; returnable: boolean }[];
}
interface ChallanLine {
  id: string;
  product_id: string;
  product_name: string | null;
  sku?: string | null;
  variant_id: string | null;
  unit_id: string;
  quantity: string;
  returnable: boolean;
  returned_qty: string;
}
interface ChallanDetail {
  id: string; delivery_number: string; customer_id: string; customer_name: string | null;
  delivery_date: string; items: ChallanLine[];
}

const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 4 });

async function downloadReturnPdf(returnId: string, returnNumber: string) {
  const res = await api.get(`/documents/returns/${returnId}/pdf`, { responseType: "blob" });
  const blobUrl = URL.createObjectURL(new Blob([res.data], { type: "application/pdf" }));
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = `SalesReturn_${returnNumber}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

function PdfButton({ row }: { row: Row }) {
  const [state, setState] = useState<"" | "busy" | "failed">("");
  return (
    <button
      onClick={(e) => {
        e.stopPropagation();
        setState("busy");
        downloadReturnPdf(row.id, row.return_number).then(() => setState("")).catch(() => setState("failed"));
      }}
      disabled={state === "busy"}
      aria-label={`Download PDF of ${row.return_number}`}
      title={state === "failed" ? "The PDF could not be made. Try again." : "Download PDF"}
      className={`p-1.5 rounded-lg hover:bg-muted transition-colors ${state === "failed" ? "text-destructive" : "text-muted-foreground hover:text-foreground"}`}
    >
      <Printer className="h-3.5 w-3.5" />
      {state === "failed" && <span className="sr-only">PDF failed</span>}
    </button>
  );
}

const columns: Column<Row>[] = [
  { key: "return_number", header: "Return #", sortable: true },
  { key: "customer_name", header: "Customer", sortable: true, render: (row) => row.customer_name || "—" },
  { key: "invoice_number", header: "Invoice", sortable: true, render: (row) => row.invoice_number || "—" },
  { key: "delivery_number", header: "Challan", sortable: true, render: (row) => row.delivery_number || "—" },
  { key: "return_date", header: "Date", sortable: true, render: (row) => formatDate(row.return_date) },
  { key: "pieces", header: "Qty", sortable: true, className: "text-right", render: (row) => qty(row.pieces) },
  { key: "dispositions", header: "Disposition", sortable: true },
  { key: "credit_note", header: "Credit note", render: (row) => row.credit_note
      ? <span className="whitespace-nowrap">{row.credit_note.credit_note_number} · {formatRupees(row.credit_note.total_amount)}</span> : "—" },
  { key: "reason", header: "Reason", render: (row) => row.reason || "—" },
  { key: "id", header: "", className: "w-10", render: (row) => <PdfButton row={row} /> },
];

function AddReturnModal({ returns, onClose }: { returns: SalesReturn[]; onClose: () => void }) {
  const [mode, setMode] = useState<"invoice" | "challan">("invoice");
  const modes = [
    { value: "invoice" as const, label: "Invoice", hint: "credit note raised with it" },
    { value: "challan" as const, label: "Packing list", hint: "older invoices; no credit note" },
  ];
  return (
    <ModalShell onClose={onClose} maxWidth="max-w-4xl">
      <div className="flex items-center justify-between px-5 py-4 border-b">
        <h2 className="font-semibold text-base">New Sales Return</h2>
        <button onClick={onClose} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
      </div>
      <div className="px-5 pt-4">
        <div role="radiogroup" aria-label="Return against" className="inline-flex rounded-lg border border-input p-0.5 text-sm">
          {modes.map((m) => (
            <button key={m.value} type="button" role="radio" aria-checked={mode === m.value}
              onClick={() => setMode(m.value)}
              className={`px-3 py-1 rounded-md ${mode === m.value ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted"}`}>
              {m.label} <span className="text-[11px] opacity-80">· {m.hint}</span>
            </button>
          ))}
        </div>
      </div>
      {mode === "invoice" ? <InvoiceReturnForm onClose={onClose} /> : <ChallanReturnForm returns={returns} onClose={onClose} />}
    </ModalShell>
  );
}

function ChallanReturnForm({ returns, onClose }: { returns: SalesReturn[]; onClose: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [deliveryId, setDeliveryId] = useState("");
  const [returnDate, setReturnDate] = useState(localToday());
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [itemQtys, setItemQtys] = useState<Record<string, string>>({});
  const [itemDisposition, setItemDisposition] = useState<Record<string, string>>({});
  const [error, setError] = useState("");

  const { data: challans } = useQuery({
    queryKey: ["deliveries", "all"],
    queryFn: () => fetchAll<ChallanLite>("/sales/deliveries"),
  });
  const { data: detail, isLoading: detailLoading, isError: detailError } = useQuery({
    queryKey: ["delivery-detail-for-return", deliveryId],
    queryFn: async () => (await api.get(`/sales/deliveries/${deliveryId}`)).data.data as ChallanDetail,
    enabled: !!deliveryId,
  });

  // Only challans with something returnable still out.
  const options = useMemo(() => {
    const back = new Map<string, number>();
    for (const r of returns) for (const it of r.items ?? []) {
      if (it.delivery_item_id) back.set(it.delivery_item_id, (back.get(it.delivery_item_id) ?? 0) + Number(it.quantity));
    }
    return (challans ?? [])
      .map((c) => ({ c, left: (c.items ?? []).filter((i) => i.returnable).reduce((t, i) => t + Math.max(Number(i.quantity) - (back.get(i.id) ?? 0), 0), 0) }))
      .filter((x) => x.left > 0)
      .map(({ c, left }) => ({
        value: c.id,
        label: `${c.delivery_number} · ${c.customer_name ?? ""}`,
        meta: `${formatDate(c.delivery_date)}${c.sales_order_number ? ` · ${c.sales_order_number}` : ""} · ${qty(left)} returnable`,
      }));
  }, [challans, returns]);

  const items = detail?.items ?? [];
  const leftOf = (it: ChallanLine) => it.returnable ? Math.max(Number(it.quantity) - Number(it.returned_qty || 0), 0) : 0;
  const chosen = items.filter((it) => Number(itemQtys[it.id] ?? 0) > 0);

  const problem = (() => {
    if (!deliveryId) return "Choose the packing list the goods came back from.";
    if (!returnDate) return "Enter the return date.";
    if (detail && returnDate < detail.delivery_date) return `The return date can't be before the packing list date (${formatDate(detail.delivery_date)}).`;
    for (const it of items) {
      const raw = itemQtys[it.id];
      if (raw === undefined || raw === "") continue;
      const v = Number(raw);
      if (!Number.isFinite(v) || v < 0) return `${it.product_name ?? "A line"}: enter a quantity of 0 or more.`;
      if (v > leftOf(it)) return `${it.product_name ?? "A line"}: only ${qty(leftOf(it))} can be returned, but ${qty(v)} was entered.`;
    }
    if (detail && chosen.length === 0) return "Enter how many came back on at least one line.";
    return "";
  })();

  const mut = useMutation({
    mutationFn: () =>
      api.post("/sales/returns", {
        delivery_id: deliveryId,
        customer_id: detail?.customer_id ?? null,
        return_date: returnDate,
        reason: reason.trim() || null,
        notes: notes.trim() || null,
        items: chosen.map((it) => ({
          delivery_item_id: it.id,
          product_id: it.product_id,
          variant_id: it.variant_id,
          unit_id: it.unit_id,
          quantity: Number(itemQtys[it.id]),
          disposition: itemDisposition[it.id] ?? "usable_stock",
        })),
      }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["sales-returns"] });
      qc.invalidateQueries({ queryKey: ["deliveries"] });
      qc.invalidateQueries({ queryKey: ["doc-delivery"] });
      onClose();
      const id = res.data?.data?.id;
      if (id) router.push(`/sales/returns/${id}`);
    },
    onError: (e: unknown) => setError(parseApiError(e, "The return could not be saved.")),
  });

  return (
      <form
        aria-label="Return against a packing list"
        className="p-5 space-y-4"
        onSubmit={(e) => { e.preventDefault(); setError(""); if (!problem) mut.mutate(); }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label className="text-xs font-medium text-muted-foreground">Packing List *</label>
            <SearchableSelect
              value={deliveryId}
              onChange={(v) => { setDeliveryId(v); setItemQtys({}); setItemDisposition({}); setError(""); }}
              placeholder="Select packing list…"
              accent={TEAL}
              options={options}
              clearable
            />
            {challans && options.length === 0 && (
              <p className="mt-1 text-xs text-muted-foreground">No packing lists have anything left to return.</p>
            )}
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground">Return Date *</label>
            <DatePicker value={returnDate} onChange={(v) => setReturnDate(v)} required />
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground" htmlFor="sr-reason">Reason</label>
            <input id="sr-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="e.g. Size mismatch, damaged in transit" />
          </div>
        </div>

        {deliveryId && (
          <div>
            <span className="text-xs font-medium text-muted-foreground">
              Items on {detail?.delivery_number ?? "the packing list"}{detail?.customer_name ? ` · ${detail.customer_name}` : ""}
            </span>
            {detailLoading ? (
              <p className="text-xs text-muted-foreground mt-2">Loading items…</p>
            ) : detailError ? (
              <p className="text-xs text-destructive mt-2">The challan&apos;s items could not be loaded.</p>
            ) : items.length === 0 ? (
              <p className="text-xs text-muted-foreground mt-2">No items on this challan.</p>
            ) : (
              <div className="border rounded mt-2">
                <table className="w-full text-xs table-fixed">
                  <colgroup>
                    <col /><col className="w-20" /><col className="w-20" /><col className="w-16" /><col className="w-24" /><col className="w-44" />
                  </colgroup>
                  <thead className="bg-muted/50">
                    <tr>
                      <th className="text-left px-2 py-1.5 font-medium">Product</th>
                      <th className="text-right px-2 py-1.5 font-medium">Delivered</th>
                      <th className="text-right px-2 py-1.5 font-medium">Returned</th>
                      <th className="text-right px-2 py-1.5 font-medium">Left</th>
                      <th className="text-right px-2 py-1.5 font-medium">Return Qty</th>
                      <th className="text-left px-2 py-1.5 font-medium">Disposition</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((it) => {
                      const left = leftOf(it);
                      const off = !it.returnable || left <= 0;
                      const v = itemQtys[it.id];
                      const over = v !== undefined && v !== "" && (Number(v) > left || Number(v) < 0);
                      return (
                        <tr key={it.id} className={`border-t ${off ? "opacity-50" : ""}`}>
                          <td className="px-2 py-1 truncate">
                            {it.product_name ?? "—"}
                            {it.sku && <div className="text-[11px] text-muted-foreground truncate">SKU {it.sku}</div>}
                            {!it.returnable && <div className="text-[11px] text-muted-foreground">Not returnable</div>}
                          </td>
                          <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(it.quantity)}</td>
                          <td className="px-2 py-1 text-right text-muted-foreground tabular-nums">{qty(it.returned_qty || 0)}</td>
                          <td className="px-2 py-1 text-right tabular-nums">{qty(left)}</td>
                          <td className="px-2 py-1">
                            <input
                              type="number" min="0" max={left} step="any"
                              aria-label={`Return quantity for ${it.product_name ?? "line"}`}
                              aria-invalid={over || undefined}
                              disabled={off}
                              value={v ?? ""}
                              onChange={(e) => setItemQtys((q) => ({ ...q, [it.id]: e.target.value }))}
                              className={`w-full rounded border bg-background px-1.5 py-1 text-xs text-right focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50 ${over ? "border-destructive" : "border-input"}`}
                            />
                          </td>
                          <td className="px-2 py-1">
                            <SearchableSelect
                              value={itemDisposition[it.id] ?? "usable_stock"}
                              onChange={(d) => setItemDisposition((m) => ({ ...m, [it.id]: d || "usable_stock" }))}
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
            <p className="mt-1 text-[11px] text-muted-foreground">Usable and resale stock go back to the challan&apos;s warehouse at the cost they left at; scrap and wastage are recorded without stock.</p>
          </div>
        )}

        <div>
          <label className="text-xs font-medium text-muted-foreground" htmlFor="sr-notes">Notes</label>
          <textarea id="sr-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={5000}
            className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring resize-none" />
        </div>
        {problem && !error && <p className="text-xs text-muted-foreground">{problem}</p>}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
          <button
            type="submit"
            disabled={mut.isPending || !!problem}
            className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60"
          >
            {mut.isPending ? "Saving…" : "Create Return"}
          </button>
        </div>
      </form>
  );
}

export default function SalesReturnsPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["sales-returns", "all"],
    queryFn: () => fetchAll<SalesReturn>("/sales/returns"),
  });

  const rows = useMemo<Row[]>(() => {
    const s = search.trim().toLowerCase();
    return (data ?? [])
      .filter((r) => !s || [r.return_number, r.customer_name, r.delivery_number, r.invoice_number, r.credit_note?.credit_note_number, r.reason]
        .some((v) => (v ?? "").toLowerCase().includes(s)))
      .map((r) => ({
        ...r,
        pieces: (r.items ?? []).reduce((t, i) => t + Number(i.quantity), 0),
        dispositions: Array.from(new Set((r.items ?? []).map((i) => DISPOSITION_LABEL[i.disposition] ?? i.disposition))).join(", ") || "—",
      }));
  }, [data, search]);

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddReturnModal returns={data ?? []} onClose={() => setShowAdd(false)} />}

      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETURNS</p>
          <h1 className="text-2xl font-bold tracking-tight">Sales Returns</h1>
          <p className="text-sm text-muted-foreground mt-1">Goods coming back against an invoice, with their credit note, or against a packing list. Each line goes to usable stock, resale stock, scrap or wastage.</p>
        </div>
        <Can perm="sales.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
          style={{ background: TEAL }}
        >
          <Plus className="h-4 w-4" /> New Return
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL RETURNS</p>
            <p className="text-sm font-medium mt-0.5">{rows.length} record{rows.length !== 1 ? "s" : ""}</p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search return, customer, invoice, challan, credit note"
            aria-label="Search sales returns"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={rows}
            loading={isLoading}
            rowKey={(row) => row.id}
            onRowClick={(row) => router.push(`/sales/returns/${row.id}`)}
            emptyMessage={search.trim() ? `No returns match "${search.trim()}".` : "No sales returns yet. Use New Return when goods come back against an invoice."}
            error={isError ? parseApiError(error, "The sales returns could not be loaded.") : null}
            onRetry={() => refetch()}
          />
        </div>
      </div>
    </div>
  );
}
