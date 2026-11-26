"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { ModalShell } from "@/components/shared/modal-shell";
import { CREATE_CANCELLED, SearchableSelect } from "@/components/shared/searchable-select";

const inputCls =
  "mt-1 w-full rounded-lg border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring";
const GST_RATES = ["0", "0.25", "3", "5", "12", "18", "28"];

interface Pending { text: string; resolve: (id: string) => void; reject: (e: Error) => void }

/**
 * "+ Add" for an HSN Code dropdown: asks for the code, a description and its
 * GST rate, saves it to the shared HSN list and selects it.
 */
export function useQuickHsn() {
  const { can } = usePermissions();
  const [pending, setPending] = useState<Pending | null>(null);
  const onCreate = can("master_data.create")
    ? (text: string) => new Promise<string>((resolve, reject) => setPending({ text, resolve, reject }))
    : undefined;
  const modal = pending ? (
    <QuickHsnForm
      key={pending.text}
      typed={pending.text}
      onSaved={(id) => { pending.resolve(id); setPending(null); }}
      onCancel={() => { pending.reject(new Error(CREATE_CANCELLED)); setPending(null); }}
    />
  ) : null;
  return { onCreate, modal };
}

function QuickHsnForm({ typed, onSaved, onCancel }: { typed: string; onSaved: (id: string) => void; onCancel: () => void }) {
  const qc = useQueryClient();
  const code = typed.match(/^\s*(\d{2,8})\b/)?.[1] ?? "";
  const [hsn, setHsn] = useState(code);
  const [description, setDescription] = useState(code ? typed.replace(code, "").replace(/^[\s—-]+/, "").trim() : typed.trim());
  const [gst, setGst] = useState("5");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (!/^\d{2,8}$/.test(hsn.trim())) { setError("An HSN code is 2 to 8 digits"); return; }
    setSaving(true);
    setError("");
    try {
      const res = await api.post("/master/hsn", { hsn: hsn.trim(), description: description.trim() || null, gst_rate: Number(gst) });
      await qc.invalidateQueries({ queryKey: ["master-hsn"] });
      onSaved(res.data.data.id as string);
    } catch (err) {
      setError(parseApiError(err, "Could not add this HSN code"));
      setSaving(false);
    }
  }

  return (
    <ModalShell onClose={onCancel} maxWidth="max-w-md">
      <form onSubmit={save}>
        <div className="flex items-center justify-between px-5 py-4 border-b">
          <h2 className="text-base font-semibold">Add HSN Code</h2>
          <button type="button" onClick={onCancel} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-5 space-y-4">
          <div className="grid grid-cols-[1fr_8rem] gap-3">
            <label className="text-xs font-medium">HSN Code *
              <input autoFocus value={hsn} onChange={(e) => setHsn(e.target.value.replace(/\D/g, "").slice(0, 8))}
                inputMode="numeric" placeholder="e.g. 6109" className={inputCls} />
            </label>
            <div className="text-xs font-medium">GST % *
              <div className="mt-1">
                <SearchableSelect value={gst} onChange={setGst} accent="#0F78FF"
                  options={GST_RATES.map((r) => ({ value: r, label: `${r}%` }))} />
              </div>
            </div>
          </div>
          <label className="block text-xs font-medium">Description
            <input value={description} onChange={(e) => setDescription(e.target.value)}
              placeholder="e.g. T-shirts, knitted, cotton" className={inputCls} />
          </label>
          <p className="text-[11px] text-muted-foreground">HSN codes are shared by every product, so this code is ready to pick everywhere once saved.</p>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onCancel} className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted">Cancel</button>
            <button type="submit" disabled={saving}
              className="text-white rounded-xl px-4 py-2 text-sm font-semibold hover:opacity-90 disabled:opacity-60" style={{ background: "#0F78FF" }}>
              {saving ? "Saving…" : "Add HSN Code"}
            </button>
          </div>
        </div>
      </form>
    </ModalShell>
  );
}
