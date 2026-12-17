"use client";
import { StatusBadge } from "@/components/shared/status-badge";
import { COMPANY_FIELD_MAX, checkCompanyFields } from "@/lib/company-fields";

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Company fields the Platform Owner can enter or edit.
export const COMPANY_FIELDS: { key: string; label: string; required?: boolean; multiline?: boolean }[] = [
  { key: "name", label: "Company name", required: true },
  { key: "gstin", label: "GSTIN" },
  { key: "pan", label: "PAN" },
  { key: "address", label: "Address", multiline: true },
  { key: "city", label: "City" },
  { key: "state", label: "State" },
  { key: "pincode", label: "Pincode" },
  { key: "phone", label: "Phone" },
  { key: "email", label: "Company email" },
  { key: "website", label: "Website" },
];

/** The first problem with the company fields, or null (same checks as the server). */
export function companyFieldsError(form: Record<string, string | null | undefined>): string | null {
  return checkCompanyFields(form, COMPANY_FIELDS);
}

export const FIELD_MAX = COMPANY_FIELD_MAX;

export const inputClass =
  "w-full border rounded-md px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";

export function CompanyStatus({ status }: { status: string }) {
  return status === "suspended" ? <StatusBadge status="cancelled" label="Suspended" /> : <StatusBadge status="active" />;
}
