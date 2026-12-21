"use client";
import { useState, useEffect } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { Save } from "lucide-react";
import api from "@/lib/api";
import { Can } from "@/lib/permissions";
import { parseApiError } from "@/lib/api-error";
import { COMPANY_FIELD_MAX, checkCompanyFields } from "@/lib/company-fields";
import { BankAccountsCard } from "@/components/admin/bank-accounts";

const INDIGO   = "#0049A7";
const LAVENDER = "#0F78FF";
const BLUE     = "#0049A7";
const TEAL     = "#8174F5";

type CompanyData = {
  id: string;
  name: string;
  gstin: string | null;
  pan: string | null;
  address: string | null;
  city: string | null;
  state: string | null;
  state_code: number | null;
  pincode: string | null;
  phone: string | null;
  email: string | null;
  website: string | null;
  currency: string;
  fabric_variance_pct: number | null;
  negative_stock_allowed: boolean;
  bill_alert_days: number;
  invoice_terms: string | null;
};

type FormState = {
  name: string;
  gstin: string;
  pan: string;
  address: string;
  city: string;
  state: string;
  state_code: string;
  pincode: string;
  phone: string;
  email: string;
  website: string;
  fabric_variance_pct: string;
  negative_stock_allowed: boolean;
  bill_alert_days: string;
  invoice_terms: string;
};

function toForm(d: CompanyData): FormState {
  return {
    name: d.name ?? "",
    gstin: d.gstin ?? "",
    pan: d.pan ?? "",
    address: d.address ?? "",
    city: d.city ?? "",
    state: d.state ?? "",
    state_code: d.state_code != null ? String(d.state_code) : "",
    pincode: d.pincode ?? "",
    phone: d.phone ?? "",
    email: d.email ?? "",
    website: d.website ?? "",
    fabric_variance_pct: d.fabric_variance_pct != null ? String(d.fabric_variance_pct) : "3",
    negative_stock_allowed: d.negative_stock_allowed,
    bill_alert_days: String(d.bill_alert_days ?? 7),
    invoice_terms: d.invoice_terms ?? "",
  };
}

type FieldDef = { key: keyof FormState; label: string; required?: boolean; multiline?: boolean; type?: string };
type Section = { title: string; subtitle: string; fields: FieldDef[] };

const SECTIONS: Section[] = [
  {
    title: "Identity",
    subtitle: "Legal name and tax registration",
    fields: [
      { key: "name", label: "Company Name", required: true },
      { key: "gstin", label: "GSTIN" },
      { key: "pan", label: "PAN" },
    ],
  },
  {
    title: "Address",
    subtitle: "Registered office address",
    fields: [
      { key: "address", label: "Address", multiline: true },
      { key: "city", label: "City" },
      { key: "state", label: "State" },
      { key: "state_code", label: "State Code (GST)", type: "number" },
      { key: "pincode", label: "Pincode" },
    ],
  },
  {
    title: "Contact",
    subtitle: "Phone, email and web presence",
    fields: [
      { key: "phone", label: "Phone" },
      { key: "email", label: "Email" },
      { key: "website", label: "Website" },
    ],
  },
];

export default function CompanySettingsPage() {
  const [form, setForm] = useState<FormState | null>(null);
  const [success, setSuccess] = useState("");
  const [error, setError] = useState("");

  const { data, isLoading } = useQuery<CompanyData>({
    queryKey: ["admin-company"],
    queryFn: async () => {
      const res = await api.get("/admin/company");
      return res.data.data;
    },
  });

  useEffect(() => {
    if (data && !form) setForm(toForm(data));
  }, [data, form]);

  const gstinValid = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test((form?.gstin ?? "").trim().toUpperCase());
  const saveMut = useMutation({
    mutationFn: async () => {
      if (!form) return;
      // Same checks as the server, so the reason shows before sending.
      const problem = checkCompanyFields(form as unknown as Record<string, string>, SECTIONS.flatMap((s) => s.fields)
        .filter((f) => f.key !== "state_code").map((f) => ({ key: f.key, label: f.label, required: f.required })));
      if (problem) throw new Error(problem);
      const variance = form.fabric_variance_pct.trim() === "" ? null : Number(form.fabric_variance_pct);
      if (variance !== null && (variance < 0 || variance > 20)) throw new Error("Fabric variance should be between 0% and 20%.");
      const { negative_stock_allowed: _unused, ...rest } = form;
      void _unused;
      return api.put("/admin/company", {
        ...rest,
        // The GSTIN decides the state code; it is only entered without a GSTIN.
        state_code: gstinValid ? undefined : (form.state_code ? Number(form.state_code) : null),
        fabric_variance_pct: variance,
        bill_alert_days: form.bill_alert_days ? Number(form.bill_alert_days) : null,
        invoice_terms: form.invoice_terms.trim() || null,
      });
    },
    onSuccess: (res) => {
      if (res?.data?.data) setForm(toForm(res.data.data as CompanyData));
      setSuccess("Settings saved.");
      setError("");
      setTimeout(() => setSuccess(""), 4000);
    },
    onError: (e) => { setSuccess(""); setError(e instanceof Error && !("response" in e) ? e.message : parseApiError(e, "Failed to save settings.")); },
  });

  function set(key: keyof FormState, val: string | boolean) {
    setForm((f) => f && { ...f, [key]: val });
  }

  if (isLoading || !form) {
    return <div className="p-8 text-muted-foreground text-sm">Loading…</div>;
  }

  return (
    <div className="p-8 space-y-8 max-w-2xl">
      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            ADMIN / COMPANY
          </p>
          <h1 className="text-2xl font-bold tracking-tight">Company Settings</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Legal name, GSTIN, address, contact details and operational defaults.
          </p>
        </div>
      </div>

      {success && (
        <div className="rounded-2xl bg-blue-50 dark:bg-blue-950/30 border border-blue-200 text-blue-800 dark:text-blue-400 px-4 py-3 text-sm">
          {success}
        </div>
      )}
      {error && (
        <div className="rounded-2xl bg-violet-50 dark:bg-violet-950/30 border border-violet-200 text-violet-700 px-4 py-3 text-sm">
          {error}
        </div>
      )}

      {SECTIONS.map(({ title, subtitle, fields }) => (
        <div key={title} className="bg-card border border-border rounded-2xl p-6 space-y-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{title.toUpperCase()}</p>
            <p className="text-sm font-medium mt-0.5">{subtitle}</p>
          </div>
          {fields.map(({ key, label, required, multiline, type }) => (
            <div key={key}>
              <label htmlFor={`cs-${key}`} className="block text-xs font-medium mb-1 text-muted-foreground">
                {label}{required && " *"}
              </label>
              {key === "state_code" && gstinValid ? (
                <p id={`cs-${key}`} className="text-sm py-2">
                  {(form.gstin ?? "").trim().slice(0, 2)} <span className="text-xs text-muted-foreground">(from the GSTIN)</span>
                </p>
              ) : multiline ? (
                <textarea
                  id={`cs-${key}`}
                  maxLength={COMPANY_FIELD_MAX[key]}
                  value={String(form[key] ?? "")}
                  onChange={(e) => set(key, e.target.value)}
                  rows={3}
                  className="w-full border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40 resize-none"
                />
              ) : (
                <input
                  id={`cs-${key}`}
                  maxLength={COMPANY_FIELD_MAX[key]}
                  type={type ?? "text"}
                  value={String(form[key] ?? "")}
                  onChange={(e) => set(key, e.target.value)}
                  className="w-full border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40"
                />
              )}
            </div>
          ))}
        </div>
      ))}

      <div className="bg-card border border-border rounded-2xl p-6 space-y-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">OPERATIONAL</p>
          <p className="text-sm font-medium mt-0.5">Inventory and variance controls</p>
        </div>
        <div>
          <label htmlFor="cs-fabric-variance" className="block text-xs font-medium mb-1 text-muted-foreground">Fabric Variance % (allowed wastage)</label>
          <input
            id="cs-fabric-variance"
            type="number" step="0.01" min="0" max="20"
            value={form.fabric_variance_pct}
            onChange={(e) => set("fabric_variance_pct", e.target.value)}
            className="w-40 border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40"
          />
          <p className="text-xs text-muted-foreground mt-1">The default wastage on a lot&apos;s cost when its style gives no fabric excess %, and the tolerance for new lots&apos; stages that have none.</p>
        </div>
        <div>
          <label htmlFor="cs-bill-alert" className="block text-xs font-medium mb-1 text-muted-foreground">Bill / invoice alert after (days)</label>
          <input
            id="cs-bill-alert"
            type="number" step="1" min="1" max="365"
            value={form.bill_alert_days}
            onChange={(e) => set("bill_alert_days", e.target.value)}
            className="w-40 border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40"
          />
          <p className="text-xs text-muted-foreground mt-1">Alert when a job-work challan's vendor bill is still missing this many days after material was sent out.</p>
        </div>

      </div>

      <div className="bg-card border border-border rounded-2xl p-6 space-y-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">INVOICE</p>
          <p className="text-sm font-medium mt-0.5">What the printed invoice says</p>
        </div>
        <div>
          <label htmlFor="cs-invoice-terms" className="block text-xs font-medium mb-1 text-muted-foreground">Terms &amp; conditions</label>
          <textarea
            id="cs-invoice-terms"
            maxLength={2000}
            rows={4}
            value={form.invoice_terms}
            onChange={(e) => set("invoice_terms", e.target.value)}
            placeholder={"e.g. Goods once sold will not be taken back.\nSubject to Tiruppur jurisdiction."}
            className="w-full border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40 resize-y"
          />
          <p className="text-xs text-muted-foreground mt-1">Printed at the foot of every tax invoice, one line per line. {form.invoice_terms.length}/2000</p>
        </div>
      </div>

      <div className="flex justify-end">
        <Can perm="admin.settings"><button
          onClick={() => saveMut.mutate()}
          disabled={saveMut.isPending}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-50"
          style={{ background: INDIGO }}
        >
          <Save className="h-4 w-4" />
          {saveMut.isPending ? "Saving…" : "Save Settings"}
        </button></Can>
      </div>

      <BankAccountsCard />
    </div>
  );
}
