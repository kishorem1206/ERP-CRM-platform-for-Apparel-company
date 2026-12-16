"use client";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ModalShell, Field, Input, Textarea, ModalActions, SearchableSelect } from "./ModalShell";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { useCreateMaster } from "@/lib/use-create-master";
import { DatePicker } from "@/components/shared/date-picker";
import { LotSizePlan, PastMistakesNotice, sizeRowsPayload, sizeRowsTotal, type LotSizeRow } from "@/components/production/lot-plan-fields";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function NewLotModal({ open, onClose }: Props) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    lot_number: "",
    style_id: "",
    planned_qty: "",
    colour_id: "",
    delivery_date: "",
    season: "",
    notes: "",
  });
  const [sizeRows, setSizeRows] = useState<LotSizeRow[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const styles = useQuery({
    queryKey: ["styles-list"],
    queryFn: async () => {
      const r = await api.get("/production/styles");
      return (r.data.data ?? []) as { id: string; name: string; code: string | null; is_active?: boolean }[];
    },
    enabled: open,
  });
  const createColour = useCreateMaster("colour");
  const colours = useQuery({
    queryKey: ["master-colours"],
    queryFn: async () => (await api.get("/master/colours")).data.data as { id: string; name: string }[],
    enabled: open,
  });

  const mut = useMutation({
    mutationFn: async () => {
      const payload: Record<string, unknown> = {
        planned_qty: sizeRowsTotal(sizeRows) || Number(form.planned_qty) || 1,
        sizes: sizeRowsPayload(sizeRows),
        colour_id: form.colour_id || null,
        notes: form.notes || undefined,
      };
      if (form.lot_number.trim()) payload.lot_number = form.lot_number.trim();
      if (form.style_id) payload.style_id = form.style_id;
      if (form.delivery_date) payload.delivery_date = form.delivery_date;
      if (form.season) payload.season = form.season;
      return api.post("/production/lots", payload);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["production-lots"] });
      onClose();
      setForm({ lot_number: "", style_id: "", planned_qty: "", colour_id: "", delivery_date: "", season: "", notes: "" });
      setSizeRows([]);
    },
    onError: (e: unknown) => setErr(parseApiError(e, "Couldn't create the lot")),
  });

  function set(k: string, v: string) { setForm((f) => ({ ...f, [k]: v })); setErr(null); }

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="New Production Lot"
      subtitle="Start a new lot linked to a style."
      footer={
        <form onSubmit={(e) => { e.preventDefault(); mut.mutate(); }}>
          <ModalActions onClose={onClose} loading={mut.isPending} label="Create Lot" />
        </form>
      }
    >
      <form
        id="new-lot-form"
        onSubmit={(e) => { e.preventDefault(); mut.mutate(); }}
        className="space-y-4"
      >
        <Field label="Lot Number" hint="Leave blank to auto-generate (e.g. LOT/0001)">
          <Input
            placeholder="e.g. LOT-2024-001 (optional)"
            maxLength={50}
            value={form.lot_number}
            onChange={(e) => set("lot_number", e.target.value)}
          />
        </Field>

        <Field label="Style">
          <SearchableSelect
            value={form.style_id}
            onChange={(v) => set("style_id", v)}
            placeholder="— No style —"
            accent="#0049A7"
            options={[
              { value: "", label: "— No style —" },
              // Inactive styles aren't offered for new lots.
              ...(styles.data ?? []).filter((s) => s.is_active !== false || s.id === form.style_id).map((s) => ({
                value: s.id,
                label: s.name,
                meta: s.code ?? undefined,
              })),
            ]}
          />
        </Field>

        <PastMistakesNotice styleId={form.style_id} />

        <LotSizePlan
          styleId={form.style_id}
          rows={sizeRows}
          onRowsChange={setSizeRows}
          plannedQty={form.planned_qty}
          onPlannedQtyChange={(v) => set("planned_qty", v)}
        />

        <Field label="Colour (optional)">
          <SearchableSelect
            value={form.colour_id}
            onChange={(v) => set("colour_id", v)}
            placeholder="— No colour —"
            accent="#0049A7"
            onCreate={createColour}
            createNoun="colour"
            options={[
              { value: "", label: "— No colour —" },
              ...(colours.data ?? []).map((c) => ({ value: c.id, label: c.name })),
            ]}
          />
        </Field>

        <div className="grid grid-cols-2 gap-3">
          <Field label="Delivery Date">
            <DatePicker value={form.delivery_date} onChange={(v) => set("delivery_date", v)} />
          </Field>
          <Field label="Season">
            <Input
              placeholder="e.g. SS25"
              maxLength={50}
              value={form.season}
              onChange={(e) => set("season", e.target.value)}
            />
          </Field>
        </div>

        <Field label="Notes">
          <Textarea
            placeholder="Internal notes…"
            value={form.notes}
            onChange={(e) => set("notes", e.target.value)}
          />
        </Field>

        {err && <p className="text-xs text-violet-500">{err}</p>}
      </form>
    </ModalShell>
  );
}
