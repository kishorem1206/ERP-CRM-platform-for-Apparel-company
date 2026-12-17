// Company details checks, the same as the server's (app/schemas/company_details.py):
// used by the platform's company forms and the company's own Company Settings.
export const COMPANY_RULES: Record<string, { max: number; test?: (v: string) => boolean; message?: string; upper?: boolean }> = {
  name: { max: 200 },
  gstin: { max: 15, upper: true, test: (v) => /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(v), message: "GSTIN should be 15 characters like 33ABCDE1234F1Z5" },
  pan: { max: 10, upper: true, test: (v) => /^[A-Z]{5}\d{4}[A-Z]$/.test(v), message: "PAN should be 10 characters like ABCDE1234F" },
  address: { max: 500 },
  city: { max: 100 },
  state: { max: 100 },
  pincode: { max: 10, test: (v) => /^\d{6}$/.test(v), message: "Pincode should be 6 digits" },
  phone: { max: 20, test: (v) => /^\+?[\d\s-]{7,20}$/.test(v), message: "Phone should be digits (spaces, + and - allowed), 7 to 20 characters" },
  email: { max: 200, test: (v) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v), message: "Company email should be an email address" },
  website: { max: 200, test: (v) => /^https?:\/\/\S+$/i.test(v), message: "Website should start with http:// or https://" },
};

export const COMPANY_FIELD_MAX: Record<string, number> = Object.fromEntries(Object.entries(COMPANY_RULES).map(([k, r]) => [k, r.max]));

/** The first problem with the company fields (given as key + label), or null. */
export function checkCompanyFields(
  form: Record<string, string | null | undefined>,
  fields: { key: string; label: string; required?: boolean }[],
): string | null {
  for (const f of fields) {
    const raw = String(form[f.key] ?? "").trim();
    const rule = COMPANY_RULES[f.key];
    if (!raw) { if (f.required) return `${f.label} is required.`; continue; }
    if (!rule) continue;
    const v = rule.upper ? raw.toUpperCase() : raw;
    if (v.length > rule.max) return `${f.label} is too long (at most ${rule.max} characters).`;
    if (rule.test && !rule.test(v)) return `${rule.message}.`;
  }
  const g = String(form.gstin ?? "").trim().toUpperCase(), p = String(form.pan ?? "").trim().toUpperCase();
  if (g && p && g.slice(2, 12) !== p) return `PAN ${p} doesn't match the GSTIN (its PAN part is ${g.slice(2, 12)}).`;
  return null;
}
