"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, X } from "lucide-react";
import api from "@/lib/api";
import { DataTable, Column } from "@/components/shared/data-table";
import { StatusBadge } from "@/components/shared/status-badge";
import { ModalPortal } from "@/components/shared/modal-portal";
import { Can } from "@/lib/permissions";
import { SuppliesPicker } from "./_supplies-picker";
import {
  AddressFields, BanksEditor, ContactsEditor, VendorTypeSelect, addressPayload, banksPayload, contactsAndBanksError,
  contactsPayload, emptyAddress, emptyContact, type BankRow, type ContactRow,
} from "./_vendor-parts";
import { useVendorTypeLabel, useVendorTypes } from "@/lib/vendor-types";

const LAVENDER = "#0F78FF";

interface Vendor {
  id: string;
  code: string;
  name: string;
  gstin: string | null;
  pan: string | null;
  vendor_type: string;
  payment_terms: number;
  is_active: boolean;
}

const columnsFor = (typeLabel: (code: string) => string): Column<Record<string, unknown>>[] => [
  { key: "code", header: "Code", sortable: true },
  { key: "name", header: "Vendor Name", sortable: true },
  {
    key: "vendor_type",
    header: "Type",
    render: (row) => (
      <span className="text-xs text-muted-foreground">
        {typeLabel(row.vendor_type as string)}
      </span>
    ),
  },
  { key: "gstin", header: "GSTIN", render: (row) => (row.gstin as string) || "—" },
  { key: "pan", header: "PAN", render: (row) => (row.pan as string) || "—" },
  {
    key: "payment_terms",
    header: "Payment Terms",
    render: (row) => `${row.payment_terms} days`,
    className: "text-right",
  },
  {
    key: "is_active",
    header: "Status",
    render: (row) => <StatusBadge status={row.is_active ? "active" : "inactive"} />,
  },
];

const EMPTY = {
  code: "",
  name: "",
  gstin: "",
  pan: "",
  vendor_type: "supplier",
  payment_terms: "30",
  opening: "",
  supplies: [] as string[],
};

function parseApiError(e: unknown, fallback: string): string {
  const data = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
  if (!data) return fallback;
  const err = data.error;
  if (typeof err === "string") return err;
  if (err && typeof (err as { message?: string }).message === "string")
    return (err as { message: string }).message;
  const detail = data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0)
    return (detail as Array<{ msg: string }>)[0]?.msg ?? fallback;
  return fallback;
}

function autoCode(name: string): string {
  const prefix = name.trim().toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 4) || "V";
  return `${prefix}-${Math.floor(1000 + Math.random() * 9000)}`;
}

function AddVendorModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  const [contacts, setContacts] = useState<ContactRow[]>(() => [emptyContact(true)]);
  const [banks, setBanks] = useState<BankRow[]>([]);
  const [address, setAddress] = useState(emptyAddress);
  const [error, setError] = useState("");

  const mut = useMutation({
    mutationFn: (body: typeof EMPTY) =>
      api.post("/purchase/vendors", {
        ...body,
        ...addressPayload(address),
        payment_terms: parseInt(body.payment_terms) || 30,
        payable_opening_balance: Number(body.opening) || 0,
        gstin: body.gstin || null,
        pan: body.pan || null,
        supplies_product_types: body.supplies.length ? body.supplies : null,
        contacts: contactsPayload(contacts),
        bank_details: banksPayload(banks),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["vendors"] });
      onClose();
    },
    onError: (e: unknown) => {
      setError(parseApiError(e, "Failed to create vendor"));
    },
  });

  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <ModalPortal>
    <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
      <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="font-semibold text-base">New Vendor</h2>
          <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <form
          className="p-5 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            const rowsError = contactsAndBanksError(contacts, banks);
            setError(rowsError);
            if (rowsError) return;
            const mainContact = contacts.find((c) => c.is_primary && c.name.trim()) ?? contacts.find((c) => c.name.trim());
            const finalForm = { ...form, code: form.code || autoCode(form.name || mainContact?.name || "V") };
            setForm(finalForm);
            mut.mutate(finalForm);
          }}
        >
          <div>
            <label className="text-xs font-medium text-muted-foreground">Vendor Name</label>
            <input aria-label="Vendor Name" value={form.name}
              onChange={(e) => {
                const name = e.target.value;
                setForm((f) => ({ ...f, name, code: f.code || autoCode(name) }));
              }}
              className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="Vendor company name (optional — the main contact's name is used)" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Code</label>
              <div className="flex gap-1 mt-1">
                <input aria-label="Code" value={form.code} onChange={set("code")}
                  className="w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  placeholder="Made for you if left blank" />
                <button type="button"
                  onClick={() => setForm((f) => ({ ...f, code: autoCode(f.name || contacts.find((c) => c.name.trim())?.name || "V") }))}
                  className="shrink-0 px-2 py-1 rounded border border-input text-xs hover:bg-muted text-muted-foreground"
                  title="Auto-generate">
                  ↻
                </button>
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Type *</label>
              <div className="mt-1">
                <VendorTypeSelect value={form.vendor_type} accent={LAVENDER}
                  onChange={(v) => setForm((f) => ({ ...f, vendor_type: v }))} />
              </div>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">GSTIN</label>
              <input aria-label="GSTIN" value={form.gstin} onChange={set("gstin")}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                placeholder="22AAAAA0000A1Z5" />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">PAN</label>
              <input aria-label="PAN" value={form.pan} onChange={set("pan")}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                placeholder="AAAAA0000A" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-muted-foreground">Payment Terms (days)</label>
              <input aria-label="Payment Terms (days)" type="number" min="0" value={form.payment_terms} onChange={set("payment_terms")}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Opening balance we owe (₹)</label>
              <input aria-label="Opening balance we owe" type="number" min="0" step="0.01" value={form.opening} onChange={set("opening")}
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm text-right focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
          </div>
          <SuppliesPicker value={form.supplies} onChange={(v) => setForm((f) => ({ ...f, supplies: v }))} />
          <div className="border-t border-border pt-3"><AddressFields value={address} onChange={setAddress} /></div>
          <div className="border-t border-border pt-3"><ContactsEditor rows={contacts} onChange={setContacts} /></div>
          <div className="border-t border-border pt-3"><BanksEditor rows={banks} onChange={setBanks} /></div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={onClose}
              className="px-4 py-1.5 rounded border border-input text-sm hover:bg-muted">Cancel</button>
            <button type="submit" disabled={mut.isPending}
              className="px-4 py-1.5 rounded bg-primary text-primary-foreground text-sm hover:bg-primary/90 disabled:opacity-60">
              {mut.isPending ? "Saving…" : "Save Vendor"}
            </button>
          </div>
        </form>
      </div>
    </div>
    </ModalPortal>
  );
}

export default function VendorsPage() {
  const router = useRouter();
  const [typeFilter, setTypeFilter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [showAdd, setShowAdd] = useState(false);
  const vendorTypes = useVendorTypes();
  const typeLabel = useVendorTypeLabel();
  const columns = columnsFor(typeLabel);
  const typeFilters = [{ label: "All", value: "" }, ...(vendorTypes.data ?? []).map((t) => ({ label: t.name, value: t.code }))];

  const { data, isLoading } = useQuery({
    queryKey: ["vendors", typeFilter, search, page],
    queryFn: async () => {
      const params = new URLSearchParams({ page: String(page), page_size: "50" });
      if (typeFilter) params.set("vendor_type", typeFilter);
      if (search) params.set("search", search);
      const res = await api.get(`/purchase/vendors?${params}`);
      return res.data;
    },
  });

  const vendors: Vendor[] = data?.data ?? [];
  const total: number = data?.meta?.total ?? 0;

  return (
    <div className="p-8 space-y-8">
      {showAdd && <AddVendorModal onClose={() => setShowAdd(false)} />}

      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PURCHASE / VENDORS</p>
          <h1 className="text-2xl font-bold tracking-tight">Vendors</h1>
          <p className="text-sm text-muted-foreground mt-1">Yarn mills, fabric suppliers, job workers, agents, and trim vendors.</p>
        </div>
        <Can perm="purchase.create"><button
          onClick={() => setShowAdd(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
          style={{ background: LAVENDER }}
        >
          <Plus className="h-4 w-4" /> New Vendor
        </button></Can>
      </div>

      {/* Search + filter strip */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            className="rounded-lg border border-input bg-background pl-8 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search vendors…"
            aria-label="Search vendors"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
          />
        </div>
        <div className="flex flex-wrap items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit">
          {typeFilters.map((f) => (
            <button
              key={f.value}
              onClick={() => { setTypeFilter(f.value); setPage(1); }}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
                typeFilter === f.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
        <span className="text-sm text-muted-foreground ml-1">{total} vendors</span>
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">VENDOR DIRECTORY</p>
            <p className="text-sm font-medium mt-0.5">
              {typeFilter ? typeLabel(typeFilter) : "All types"}
            </p>
          </div>
        </div>
        <DataTable
          columns={columns}
          data={vendors as unknown as Record<string, unknown>[]}
          loading={isLoading}
          onRowClick={(row) => router.push(`/purchase/vendors/${row.id as string}`)}
          emptyMessage="No vendors found"
        />
      </div>
    </div>
  );
}
