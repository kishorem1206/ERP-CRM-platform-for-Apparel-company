"use client";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Landmark, Pencil, Plus, Wallet, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { SearchableSelect } from "@/components/shared/searchable-select";

const INDIGO = "#0049A7";
const IFSC = /^[A-Z]{4}0[A-Z0-9]{6}$/;

export type BankAccount = {
  id: string;
  name: string;
  kind: "bank" | "cash";
  bank_name: string | null;
  branch: string | null;
  account_number: string | null;
  ifsc: string | null;
  account_holder: string | null;
  is_default: boolean;
  show_on_invoice: boolean;
  is_active: boolean;
};

type Draft = Omit<BankAccount, "id" | "bank_name" | "branch" | "account_number" | "ifsc" | "account_holder"> & {
  bank_name: string; branch: string; account_number: string; ifsc: string; account_holder: string;
};

const EMPTY: Draft = {
  name: "", kind: "bank", bank_name: "", branch: "", account_number: "", ifsc: "", account_holder: "",
  is_default: false, show_on_invoice: true, is_active: true,
};

function toDraft(a: BankAccount): Draft {
  return {
    name: a.name, kind: a.kind, bank_name: a.bank_name ?? "", branch: a.branch ?? "",
    account_number: a.account_number ?? "", ifsc: a.ifsc ?? "", account_holder: a.account_holder ?? "",
    is_default: a.is_default, show_on_invoice: a.show_on_invoice, is_active: a.is_active,
  };
}

/** The same checks as the server, so the reason shows before sending. */
function problem(d: Draft): string | null {
  if (!d.name.trim()) return "Enter a name for the account.";
  if (d.kind === "cash") return null;
  if (!d.bank_name.trim()) return "Enter the bank's name.";
  if (!/^\d{6,18}$/.test(d.account_number.trim())) return "The account no. must be 6 to 18 digits.";
  if (!IFSC.test(d.ifsc.trim().toUpperCase()))
    return "The IFSC must be 11 characters: 4 letters, a 0, then 6 letters or digits (e.g. IOBA0001330).";
  if (d.is_default && !d.is_active) return "An inactive account can't be the default.";
  return null;
}

/** Bank and cash accounts: where money is received and paid. The default
 *  bank account marked for invoices prints on the tax invoice. */
export function BankAccountsCard() {
  const qc = useQueryClient();
  const { can } = usePermissions();
  const canEdit = can("admin.settings");
  const [showInactive, setShowInactive] = useState(false);
  const [editing, setEditing] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const { data: accounts = [], isLoading, isError } = useQuery<BankAccount[]>({
    queryKey: ["bank-accounts", showInactive],
    queryFn: async () => (await api.get("/admin/bank-accounts", { params: { include_inactive: showInactive } })).data.data,
  });

  const save = useMutation({
    mutationFn: async () => {
      if (!editing) return;
      const d = editing.draft;
      const bad = problem(d);
      if (bad) throw new Error(bad);
      const body = d.kind === "cash"
        ? { name: d.name, kind: "cash", is_active: d.is_active }
        : { ...d, ifsc: d.ifsc.trim().toUpperCase(), account_number: d.account_number.trim() };
      return editing.id ? api.put(`/admin/bank-accounts/${editing.id}`, body) : api.post("/admin/bank-accounts", body);
    },
    onSuccess: () => {
      setNotice(editing?.id ? "Account saved." : "Account added.");
      setTimeout(() => setNotice(""), 4000);
      setEditing(null);
      setError("");
      qc.invalidateQueries({ queryKey: ["bank-accounts"] });
    },
    onError: (e) => setError(e instanceof Error && !("response" in e) ? e.message : parseApiError(e, "The account could not be saved.")),
  });

  function set<K extends keyof Draft>(key: K, value: Draft[K]) {
    setEditing((cur) => cur && { ...cur, draft: { ...cur.draft, [key]: value } });
  }

  const d = editing?.draft;
  const input = "w-full border rounded-xl px-3 py-2 text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary/40";

  return (
    <section aria-label="Bank and cash accounts" className="bg-card border border-border rounded-2xl p-6 space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">BANK &amp; CASH ACCOUNTS</p>
          <p className="text-sm font-medium mt-0.5">Where money is received and paid</p>
          <p className="text-xs text-muted-foreground mt-1">The default bank account marked &quot;On invoice&quot; prints on the tax invoice. The transporter&apos;s copy never shows bank details.</p>
        </div>
        {canEdit && (
          <button type="button" onClick={() => { setError(""); setEditing({ id: null, draft: { ...EMPTY, is_default: !accounts.some((a) => a.kind === "bank" && a.is_default) } }); }}
            className="shrink-0 inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold text-white" style={{ background: INDIGO }}>
            <Plus className="h-3.5 w-3.5" /> Add account
          </button>
        )}
      </div>
      {notice && <p role="status" className="text-sm text-blue-700">{notice}</p>}
      <label className="inline-flex items-center gap-2 text-xs text-muted-foreground">
        <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive accounts
      </label>

      {isLoading ? <p className="text-sm text-muted-foreground">Loading…</p>
        : isError ? <p role="alert" className="text-sm text-destructive">The accounts could not be loaded.</p>
        : accounts.length === 0 ? <p className="text-sm text-muted-foreground">No accounts yet.</p>
        : (
          <table aria-label="Accounts" className="w-full text-sm">
            <thead>
              <tr className="text-left text-[11px] uppercase tracking-wide text-muted-foreground border-b">
                <th className="py-2 pr-2">Account</th><th className="py-2 pr-2">Bank / A/c no.</th><th className="py-2 pr-2">IFSC</th>
                <th className="py-2 pr-2">Status</th>{canEdit && <th className="py-2" />}
              </tr>
            </thead>
            <tbody>
              {accounts.map((a) => (
                <tr key={a.id} className="border-b last:border-0 align-top">
                  <td className="py-2 pr-2">
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      {a.kind === "cash" ? <Wallet className="h-3.5 w-3.5 text-muted-foreground" /> : <Landmark className="h-3.5 w-3.5 text-muted-foreground" />}
                      {a.name}
                    </span>
                  </td>
                  <td className="py-2 pr-2 text-muted-foreground">
                    {a.kind === "cash" ? "Cash" : <>{a.bank_name}{a.branch ? `, ${a.branch}` : ""}<br /><span className="font-mono text-foreground">{a.account_number}</span></>}
                  </td>
                  <td className="py-2 pr-2 font-mono">{a.ifsc ?? "—"}</td>
                  <td className="py-2 pr-2 space-x-1">
                    {a.is_default && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-bold uppercase text-indigo-700">Default</span>}
                    {a.show_on_invoice && a.kind === "bank" && <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-bold uppercase text-blue-700">On invoice</span>}
                    {!a.is_active && <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-bold uppercase text-muted-foreground">Inactive</span>}
                  </td>
                  {canEdit && (
                    <td className="py-2 text-right">
                      <button type="button" aria-label={`Edit ${a.name}`} onClick={() => { setError(""); setEditing({ id: a.id, draft: toDraft(a) }); }}
                        className="rounded-lg p-1.5 hover:bg-muted"><Pencil className="h-3.5 w-3.5" /></button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}

      {editing && d && (
        <ModalShell onClose={() => setEditing(null)}>
          <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }} aria-label={editing.id ? "Edit account" : "Add account"}>
            <div className="flex items-center justify-between px-5 py-4 border-b">
              <h2 className="font-semibold text-base">{editing.id ? "Edit account" : "Add account"}</h2>
              <button type="button" onClick={() => setEditing(null)} aria-label="Close" className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
            </div>
            <div className="px-5 py-4 space-y-3">
              <div>
                <span className="block text-xs font-medium mb-1 text-muted-foreground">Type</span>
                {editing.id ? (
                  <p className="text-sm">{d.kind === "cash" ? "Cash" : "Bank"} <span className="text-xs text-muted-foreground">(can&apos;t be changed; add a new account instead)</span></p>
                ) : (
                  <div aria-label="Account type">
                    <SearchableSelect value={d.kind} onChange={(v) => set("kind", (v || "bank") as Draft["kind"])} clearable={false}
                      options={[{ value: "bank", label: "Bank" }, { value: "cash", label: "Cash" }]} />
                  </div>
                )}
              </div>
              <div>
                <label htmlFor="ba-name" className="block text-xs font-medium mb-1 text-muted-foreground">Name *</label>
                <input id="ba-name" maxLength={100} value={d.name} onChange={(e) => set("name", e.target.value)} className={input}
                  placeholder={d.kind === "cash" ? "e.g. Cash in hand" : "e.g. IOB Current A/c"} />
              </div>
              {d.kind === "bank" && (
                <>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="ba-bank" className="block text-xs font-medium mb-1 text-muted-foreground">Bank *</label>
                      <input id="ba-bank" maxLength={150} value={d.bank_name} onChange={(e) => set("bank_name", e.target.value)} className={input} />
                    </div>
                    <div>
                      <label htmlFor="ba-branch" className="block text-xs font-medium mb-1 text-muted-foreground">Branch</label>
                      <input id="ba-branch" maxLength={150} value={d.branch} onChange={(e) => set("branch", e.target.value)} className={input} />
                    </div>
                    <div>
                      <label htmlFor="ba-number" className="block text-xs font-medium mb-1 text-muted-foreground">Account no. *</label>
                      <input id="ba-number" inputMode="numeric" maxLength={18} value={d.account_number}
                        onChange={(e) => set("account_number", e.target.value.replace(/\s/g, ""))} className={`${input} font-mono`} />
                    </div>
                    <div>
                      <label htmlFor="ba-ifsc" className="block text-xs font-medium mb-1 text-muted-foreground">IFSC *</label>
                      <input id="ba-ifsc" maxLength={11} value={d.ifsc} onChange={(e) => set("ifsc", e.target.value.toUpperCase().trim())}
                        className={`${input} font-mono`} placeholder="IOBA0001330" />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="ba-holder" className="block text-xs font-medium mb-1 text-muted-foreground">Account name (if not the company&apos;s)</label>
                    <input id="ba-holder" maxLength={200} value={d.account_holder} onChange={(e) => set("account_holder", e.target.value)} className={input} />
                  </div>
                  <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.is_default} onChange={(e) => set("is_default", e.target.checked)} /> Default account</label>
                  <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.show_on_invoice} onChange={(e) => set("show_on_invoice", e.target.checked)} /> Print on the tax invoice</label>
                </>
              )}
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.is_active} onChange={(e) => set("is_active", e.target.checked)} /> Active</label>
              {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t">
              <button type="button" onClick={() => setEditing(null)} className="rounded-xl border px-4 py-2 text-sm">Cancel</button>
              <button type="submit" disabled={save.isPending} className="rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" style={{ background: INDIGO }}>
                {save.isPending ? "Saving…" : "Save account"}
              </button>
            </div>
          </form>
        </ModalShell>
      )}
    </section>
  );
}
