"use client";
import { useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, Copy, KeyRound } from "lucide-react";
import platformApi, { platformError } from "@/lib/platform-api";
import { COMPANY_FIELDS, FIELD_MAX, companyFieldsError, inputClass } from "../shared";

type Created = { company: { id: string; name: string }; admin_email: string; temporary_password: string };

export default function NewCompanyPage() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Record<string, string>>({ admin_email: "", admin_full_name: "" });
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [created, setCreated] = useState<Created | null>(null);
  const [copied, setCopied] = useState(false);

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const fieldError = companyFieldsError(form);
    if (fieldError) return setError(fieldError);
    if (!form.admin_email?.trim()) return setError("The Company Admin's email is required.");
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.admin_email.trim())) return setError("The Company Admin's email isn't a valid email address.");
    setSaving(true);
    try {
      const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v.trim() !== ""));
      const res = await platformApi.post("/companies", body);
      setCreated(res.data.data);
      queryClient.invalidateQueries({ queryKey: ["platform-companies"] });
    } catch (err) {
      setError(platformError(err, "Could not create the company."));
    } finally {
      setSaving(false);
    }
  }

  async function copy() {
    if (!created) return;
    await navigator.clipboard.writeText(created.temporary_password);
    setCopied(true);
  }

  if (created) {
    return (
      <div className="max-w-lg space-y-4">
        <h1 className="text-xl font-semibold">{created.company.name} is ready</h1>
        <div className="bg-card border rounded-xl p-6 space-y-4">
          <p className="text-sm">Give these sign-in details to the Company Admin:</p>
          <div className="space-y-1">
            <div className="text-xs text-muted-foreground">Email</div>
            <div className="font-medium">{created.admin_email}</div>
          </div>
          <div className="space-y-1">
            <div className="text-xs text-muted-foreground">Temporary password</div>
            <div className="flex items-center gap-2">
              <code className="px-3 py-2 rounded-md bg-muted font-mono text-base tracking-wide">{created.temporary_password}</code>
              <button onClick={copy} className="flex items-center gap-1 px-3 py-2 rounded-md border text-sm hover:bg-muted">
                {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
          </div>
          <p className="flex items-start gap-2 text-xs text-violet-600 bg-violet-50 dark:bg-violet-950/30 border border-violet-200 dark:border-violet-800 rounded-md px-3 py-2">
            <KeyRound className="w-4 h-4 flex-shrink-0" />
            Shown only once. It is not stored anywhere you can read it again. On first sign-in they must choose their own password.
          </p>
          <p className="text-xs text-muted-foreground">
            The starter setup is ready: units, stores, processes, document numbering, categories, trim types, colours,
            sizes, the CRM pipeline and retail settings. No data from any other company was copied.
          </p>
        </div>
        <div className="flex gap-2">
          <Link href={`/platform/companies/${created.company.id}`} className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium">
            Open company
          </Link>
          <Link href="/platform/companies" className="px-3 py-2 rounded-md border text-sm">Back to companies</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-2xl space-y-4">
      <Link href="/platform/companies" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:underline">
        <ArrowLeft className="w-4 h-4" /> Companies
      </Link>
      <h1 className="text-xl font-semibold">New company</h1>
      <form onSubmit={submit} className="space-y-6">
        <section className="bg-card border rounded-xl p-6 space-y-4">
          <h2 className="font-medium">Company details</h2>
          <div className="grid grid-cols-2 gap-4">
            {COMPANY_FIELDS.map((f) => (
              <div key={f.key} className={`space-y-1 ${f.multiline || f.key === "name" ? "col-span-2" : ""}`}>
                <label htmlFor={`co-${f.key}`} className="text-sm font-medium">
                  {f.label}
                  {f.required && <span className="text-violet-500"> *</span>}
                </label>
                {f.multiline ? (
                  <textarea id={`co-${f.key}`} rows={2} maxLength={FIELD_MAX[f.key]} value={form[f.key] ?? ""} onChange={set(f.key)} className={inputClass} />
                ) : (
                  <input id={`co-${f.key}`} maxLength={FIELD_MAX[f.key]} value={form[f.key] ?? ""} onChange={set(f.key)} className={inputClass} />
                )}
              </div>
            ))}
          </div>
        </section>
        <section className="bg-card border rounded-xl p-6 space-y-4">
          <div>
            <h2 className="font-medium">First Company Admin</h2>
            <p className="text-xs text-muted-foreground">
              They manage this company&apos;s users and data. A temporary password is generated for them.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1">
              <label htmlFor="co-admin-email" className="text-sm font-medium">Admin email<span className="text-violet-500"> *</span></label>
              <input id="co-admin-email" type="email" maxLength={254} value={form.admin_email} onChange={set("admin_email")} className={inputClass} />
            </div>
            <div className="space-y-1">
              <label htmlFor="co-admin-name" className="text-sm font-medium">Admin full name</label>
              <input id="co-admin-name" maxLength={200} value={form.admin_full_name} onChange={set("admin_full_name")} className={inputClass} />
            </div>
          </div>
        </section>
        {error && (
          <p className="text-sm text-violet-600 bg-violet-50 dark:bg-violet-950/30 border border-violet-200 dark:border-violet-800 rounded-md px-3 py-2">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={saving}
          className="px-4 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium hover:bg-primary/90 disabled:opacity-60"
        >
          {saving ? "Creating…" : "Create company"}
        </button>
      </form>
    </div>
  );
}
