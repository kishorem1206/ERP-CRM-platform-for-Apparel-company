"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Pencil, X } from "lucide-react";
import api from "@/lib/api";
import { errorStatus, retryUnlessClientError } from "@/lib/api-error";
import { ModalPortal } from "@/components/shared/modal-portal";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { Can } from "@/lib/permissions";
import { parseApiError } from "@/lib/api-error";
import { SuppliesPicker } from "../_supplies-picker";
import {
  AddressFields, BanksEditor, ContactsEditor, VendorTypeSelect, addressFrom, addressPayload, bankRowsFrom, banksPayload,
  contactRowsFrom, contactsAndBanksError, contactsPayload, formatAddress, type VendorBankApi, type VendorContactApi,
} from "../_vendor-parts";
import { useVendorTypeLabel } from "@/lib/vendor-types";

const INDIGO = "#0049A7";

interface VendorDetail {
  code: string;
  name: string;
  gstin: string | null;
  pan: string | null;
  vendor_type: string;
  payment_terms: number;
  payable_opening_balance?: string;
  is_active: boolean;
  supplies_product_types: string[] | null;
  address_line1: string | null;
  address_line2: string | null;
  city: string | null;
  state: string | null;
  pincode: string | null;
  contacts: VendorContactApi[];
  bank_details: VendorBankApi[];
}

function EditVendorModal({ id, vendor, onClose }: { id: string; vendor: VendorDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    name: vendor.name,
    gstin: vendor.gstin ?? "",
    pan: vendor.pan ?? "",
    vendor_type: vendor.vendor_type,
    payment_terms: String(vendor.payment_terms),
    opening: String(Number(vendor.payable_opening_balance ?? 0)),
    is_active: vendor.is_active,
    supplies: vendor.supplies_product_types ?? ([] as string[]),
  });
  const [contacts, setContacts] = useState(() => contactRowsFrom(vendor.contacts));
  const [banks, setBanks] = useState(() => bankRowsFrom(vendor.bank_details));
  const [address, setAddress] = useState(() => addressFrom(vendor));
  const [error, setError] = useState("");

  const mut = useMutation({
    mutationFn: () =>
      api.patch(`/purchase/vendors/${id}`, {
        name: form.name,
        gstin: form.gstin || null,
        pan: form.pan || null,
        vendor_type: form.vendor_type,
        payment_terms: parseInt(form.payment_terms) || 30,
        payable_opening_balance: Number(form.opening) || 0,
        is_active: form.is_active,
        supplies_product_types: form.supplies.length ? form.supplies : null,
        ...addressPayload(address),
        contacts: contactsPayload(contacts),
        bank_details: banksPayload(banks),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["vendor-detail", id] });
      qc.invalidateQueries({ queryKey: ["vendors"] });
      onClose();
    },
    onError: (e: unknown) => setError(parseApiError(e, "Failed to update vendor")),
  });

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <ModalPortal>
      <div className="fixed inset-0 z-50 flex items-start justify-center p-6 overflow-y-auto [&>*]:my-auto bg-black/40 backdrop-blur-[2px]">
        <div className="bg-card border rounded-2xl shadow-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto">
          <div className="flex items-center justify-between px-5 py-4 border-b">
            <h2 className="font-semibold text-base">Edit Vendor</h2>
            <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
          </div>
          <form
            className="p-5 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              const rowsError = contactsAndBanksError(contacts, banks);
              setError(rowsError);
              if (!rowsError) mut.mutate();
            }}
          >
            <div>
              <label className="text-xs font-medium text-muted-foreground">Vendor Name</label>
              <input aria-label="Vendor Name" value={form.name} onChange={set("name")} placeholder="Optional — the main contact's name is used"
                className="mt-1 w-full rounded border border-input bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-medium text-muted-foreground">Type *</label>
                <div className="mt-1">
                  <VendorTypeSelect value={form.vendor_type} accent={INDIGO}
                    onChange={(v) => setForm((f) => ({ ...f, vendor_type: v }))} />
                </div>
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground">Status</label>
                <div className="mt-1">
                  <SearchableSelect
                    value={form.is_active ? "active" : "inactive"}
                    onChange={(v) => setForm((f) => ({ ...f, is_active: v === "active" }))}
                    accent={INDIGO}
                    options={[
                      { value: "active", label: "Active" },
                      { value: "inactive", label: "Inactive" },
                    ]}
                  />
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
                {mut.isPending ? "Saving…" : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </ModalPortal>
  );
}

export default function VendorDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [showEdit, setShowEdit] = useState(false);
  const typeLabel = useVendorTypeLabel();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["vendor-detail", id],
    queryFn: () => api.get(`/purchase/vendors/${id}`).then((r) => r.data.data as VendorDetail),
    retry: retryUnlessClientError,
  });
  const notFound = errorStatus(error) === 404;

  const card = "rounded-2xl border border-border bg-card p-5";
  const label = "text-[11px] font-semibold uppercase tracking-wider text-muted-foreground";

  return (
    <div className="p-8 space-y-6">
      {showEdit && data && (
        <EditVendorModal id={id} vendor={data} onClose={() => setShowEdit(false)} />
      )}
      <div className="flex items-center gap-3 justify-between">
        <div className="flex items-center gap-3">
          <Link href="/purchase/vendors" className="rounded-lg p-2 hover:bg-muted" aria-label="Back">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Vendor</p>
            <h1 className="text-2xl font-bold tracking-tight">{data?.name ?? (isLoading ? "Loading…" : "—")}</h1>
          </div>
        </div>
        {data && (
          <Can perm="purchase.edit">
            <button
              onClick={() => setShowEdit(true)}
              className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
              style={{ background: INDIGO }}
            >
              <Pencil className="h-3.5 w-3.5" /> Edit Vendor
            </button>
          </Can>
        )}
      </div>

      {isError ? (
        <div className={card + " text-sm text-muted-foreground"} role="alert">
          {notFound ? "Vendor not found. It may belong to another company, or the link is wrong." : "This vendor could not be loaded."}
        </div>
      ) : data && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
            {[
              ["Code", data.code], ["Type", typeLabel(data.vendor_type)], ["GSTIN", data.gstin], ["PAN", data.pan],
              ["Payment terms", `${data.payment_terms} days`],
              ["Opening balance", Number(data.payable_opening_balance ?? 0) ? `₹${Number(data.payable_opening_balance).toLocaleString("en-IN", { minimumFractionDigits: 2 })}` : "—"],
            ].map(([k, v]) => (
              <div key={k as string} className={card + " min-w-0"}>
                <p className={label}>{k}</p>
                <p className="mt-1 truncate font-semibold">{(v as string) || "—"}</p>
              </div>
            ))}
          </div>

          <div className={card}>
            <p className={label}>Address</p>
            <p className="mt-1 text-sm">{formatAddress(data) || "—"}</p>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className={card}>
              <p className="text-sm font-semibold mb-3" style={{ color: INDIGO }}>Contacts</p>
              {data.contacts.length === 0 && <p className="text-sm text-muted-foreground">No contacts added.</p>}
              {data.contacts.map((c, i) => (
                <div key={i} className="border-t border-border py-2 first:border-t-0">
                  <p className="font-medium">
                    {c.name}
                    {c.designation && <span className="ml-1.5 text-xs font-normal text-muted-foreground">· {c.designation}</span>}
                    {c.is_primary && <span className="ml-2 text-[10px] font-bold uppercase text-indigo-700">Primary</span>}
                  </p>
                  <p className="text-xs text-muted-foreground">{[c.phone, c.email].filter(Boolean).join(" · ") || "—"}</p>
                  {c.notes && <p className="text-xs text-muted-foreground mt-0.5 italic">{c.notes}</p>}
                </div>
              ))}
            </div>
            <div className={card}>
              <p className="text-sm font-semibold mb-3" style={{ color: INDIGO }}>Bank details</p>
              {data.bank_details.length === 0 && <p className="text-sm text-muted-foreground">No bank details added.</p>}
              {data.bank_details.map((b, i) => (
                <div key={i} className="border-t border-border py-2 first:border-t-0 text-sm">
                  <p className="font-medium">
                    {b.bank_name || "—"}
                    {b.branch && <span className="ml-1.5 text-xs font-normal text-muted-foreground">· {b.branch}</span>}
                    {b.is_primary && <span className="ml-2 text-[10px] font-bold uppercase text-indigo-700">Primary</span>}
                  </p>
                  <p className="text-xs text-muted-foreground">A/c {b.account_number || "—"} · IFSC {b.ifsc || "—"}</p>
                  {b.account_name && <p className="text-xs text-muted-foreground">{b.account_name}</p>}
                  {b.notes && <p className="text-xs text-muted-foreground mt-0.5 italic">{b.notes}</p>}
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
