"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { DatePicker } from "@/components/shared/date-picker";
import { useWarehouseOptions, useUnitOptions } from "@/components/reports/filter-sources";
import { usePermissions } from "@/lib/permissions";
import { parseApiError } from "@/lib/api-error";

const TEAL = "#8174F5";
const ORANGE = "#A096F7";
const BLUE = "#0049A7";
const LAVENDER = "#0F78FF";

type MovementType = "in" | "out" | "transfer" | "adjust";

const MOVEMENT_TYPES: { value: MovementType; label: string }[] = [
  { value: "in", label: "Stock In" },
  { value: "out", label: "Stock Out" },
  { value: "transfer", label: "Transfer" },
  { value: "adjust", label: "Adjustment" },
];

const MOVEMENT_META: Record<MovementType, { description: string; endpoint: string; cta: string; savingCta: string; accent: string; successMessage: string }> = {
  in: {
    description: "Record incoming goods into a warehouse.",
    endpoint: "/inventory/stock-in",
    cta: "Receive Stock",
    savingCta: "Saving…",
    accent: TEAL,
    successMessage: "Stock received successfully.",
  },
  out: {
    description: "Record outgoing goods from a warehouse.",
    endpoint: "/inventory/stock-out",
    cta: "Issue Stock",
    savingCta: "Issuing…",
    accent: ORANGE,
    successMessage: "Stock issued successfully.",
  },
  transfer: {
    description: "Move stock between warehouse locations.",
    endpoint: "/inventory/transfer",
    cta: "Transfer Stock",
    savingCta: "Transferring…",
    accent: BLUE,
    successMessage: "Transfer completed successfully.",
  },
  adjust: {
    description: "Add, reduce, or replace stock in one unified workflow.",
    endpoint: "/inventory/adjust",
    cta: "Post Adjustment",
    savingCta: "Saving…",
    accent: LAVENDER,
    successMessage: "Adjustment recorded successfully.",
  },
};

// Each movement type is allowed by its own permission.
const MOVEMENT_PERMISSION: Record<MovementType, string> = {
  in: "inventory.receive",
  out: "inventory.issue",
  transfer: "inventory.transfer",
  adjust: "inventory.adjust",
};

// The stock's kind comes from the product; shown, not chosen.
const KIND_LABEL: Record<string, string> = {
  yarn: "Yarn", fabric: "Fabric", trim: "Trim", packing: "Packing", finished_good: "Finished Good", raw_material: "Raw Material",
};

const ADJUSTMENT_TYPES = [
  { label: "Add", value: "add" },
  { label: "Reduce", value: "reduce" },
  { label: "Replace", value: "replace" },
] as const;
type AdjustmentType = (typeof ADJUSTMENT_TYPES)[number]["value"];

const QUANTITY_LABELS: Record<AdjustmentType, string> = {
  add: "Quantity to Add",
  reduce: "Quantity to Reduce",
  replace: "New Quantity (physical count)",
};

function isMovementType(v: string | null): v is MovementType {
  return v === "in" || v === "out" || v === "transfer" || v === "adjust";
}

/** Today on this computer's calendar (not UTC), as YYYY-MM-DD. */
function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

interface MovementProduct {
  id: string; name: string; code: string | null; product_type: string; unit_id: string | null;
  variants?: { id: string; sku: string; size_name: string | null; colour_name: string | null; dia?: string | number | null; is_active?: boolean }[];
}

function StockMovementForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const qc = useQueryClient();
  const { ready, can } = usePermissions();
  const initialType = searchParams.get("type");
  const allowedTypes = MOVEMENT_TYPES.filter((t) => can(MOVEMENT_PERMISSION[t.value]));

  const [chosenType, setMovementType] = useState<MovementType>(isMovementType(initialType) ? initialType : "in");
  // Fall back to the first type this user may use.
  const movementType: MovementType = !ready || can(MOVEMENT_PERMISSION[chosenType]) ? chosenType : (allowedTypes[0]?.value ?? chosenType);
  const [adjustmentType, setAdjustmentType] = useState<AdjustmentType>("replace");
  const today = localToday();
  const [form, setForm] = useState({
    product_id: "",
    variant_id: "",
    warehouse_id: "",
    from_warehouse_id: "",
    to_warehouse_id: "",
    quantity: "",
    unit_id: "",
    unit_cost: "0",
    transaction_date: today,
    notes: "",
  });
  const [status, setStatus] = useState<"idle" | "loading" | "success" | "error">("idle");
  const [message, setMessage] = useState("");

  // Switched-on products only: switched-off ones can't take stock.
  const { data: products } = useQuery({
    queryKey: ["stock-movement-products"],
    queryFn: async () => ((await api.get("/products", { params: { page_size: 1000 } })).data.data ?? []) as MovementProduct[],
    staleTime: 60_000,
  });
  const productOptions = (products ?? []).map((p) => ({ value: p.id, label: p.name, meta: p.code ?? undefined }));
  const product = (products ?? []).find((p) => p.id === form.product_id);
  const variants = (product?.variants ?? []).filter((v) => v.is_active !== false);
  const variantOptions = variants.map((v) => ({
    value: v.id, label: v.sku,
    meta: [v.size_name, v.colour_name, v.dia ? `${Number(v.dia)}" dia` : null].filter(Boolean).join(" · ") || undefined,
  }));
  const warehouseOptions = useWarehouseOptions();
  const unitOptions = useUnitOptions();
  const productUnit = unitOptions.find((u) => u.value === product?.unit_id);

  const selectType = (type: MovementType) => {
    setMovementType(type);
    setStatus("idle");
    router.replace(`/inventory/stock-movement?type=${type}`, { scroll: false });
  };

  // Current balance for the selected product (and SKU, if one is picked) in
  // the warehouse stock comes out of: knowing what's on hand before you issue
  // or move it prevents a failed submit from being the first warning.
  const balanceWarehouseId = movementType === "transfer" ? form.from_warehouse_id : form.warehouse_id;
  const { data: balanceRows } = useQuery({
    queryKey: ["current-balance-for-movement", form.product_id, balanceWarehouseId],
    queryFn: async () => {
      const res = await api.get("/inventory/balance", {
        params: { product_id: form.product_id, warehouse_id: balanceWarehouseId, status: "all" },
      });
      return (res.data.data ?? []) as { balance: string; variant_id: string | null }[];
    },
    enabled: Boolean(form.product_id && balanceWarehouseId),
  });
  const currentBalance = (balanceRows ?? [])
    .filter((r) => !form.variant_id || r.variant_id === form.variant_id)
    .reduce((sum, r) => sum + Number(r.balance), 0);
  const hasCurrentBalance = Boolean(form.product_id && balanceWarehouseId);
  const unitLabel = productUnit ? productUnit.label.replace(/^.*\((.*)\)$/, "$1") : "";

  const previewBalance = (() => {
    const qty = Number(form.quantity) || 0;
    if (movementType === "out" || movementType === "transfer") return currentBalance - qty;
    if (movementType === "adjust") {
      if (adjustmentType === "add") return currentBalance + qty;
      if (adjustmentType === "reduce") return currentBalance - qty;
      return qty;
    }
    return currentBalance + qty; // in
  })();

  const set = (field: string, value: string) => setForm((f) => ({ ...f, [field]: value }));

  const minQty = movementType === "adjust" && adjustmentType === "replace" ? 0 : 0.0001;
  const qtyNumber = Number(form.quantity);
  const qtyError = form.quantity === "" ? null
    : !Number.isFinite(qtyNumber) || qtyNumber < 0 ? "Enter a quantity of 0 or more."
    : qtyNumber < minQty ? "Quantity must be more than 0." : null;
  const dateError = form.transaction_date > today ? "The date can't be in the future." : null;
  const sameWarehouse = movementType === "transfer" && !!form.from_warehouse_id && form.from_warehouse_id === form.to_warehouse_id;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (qtyError || dateError || sameWarehouse) {
      setStatus("error");
      setMessage(qtyError ?? dateError ?? "From and To warehouse must be different.");
      return;
    }
    setStatus("loading");
    try {
      const base = {
        product_id: form.product_id,
        variant_id: form.variant_id || null,
        quantity: qtyNumber,
        unit_id: form.unit_id,
        transaction_date: form.transaction_date,
      };
      let payload: Record<string, unknown>;
      if (movementType === "transfer") {
        payload = {
          ...base,
          from_warehouse_id: form.from_warehouse_id,
          to_warehouse_id: form.to_warehouse_id,
          notes: form.notes,
        };
      } else if (movementType === "adjust") {
        payload = {
          ...base,
          warehouse_id: form.warehouse_id,
          adjustment_type: adjustmentType,
          reason: form.notes,
        };
      } else if (movementType === "in") {
        payload = {
          ...base,
          warehouse_id: form.warehouse_id,
          unit_cost: Number(form.unit_cost) || 0,
          notes: form.notes,
        };
      } else {
        payload = {
          ...base,
          warehouse_id: form.warehouse_id,
          notes: form.notes,
        };
      }

      const res = await api.post(MOVEMENT_META[movementType].endpoint, payload);
      setStatus("success");
      setMessage((res.data?.message as string | undefined) ?? MOVEMENT_META[movementType].successMessage);
      setForm((f) => ({ ...f, quantity: "", notes: "" }));
      // The balance shown above must be the new one, not the one before saving.
      qc.invalidateQueries({ queryKey: ["current-balance-for-movement"] });
      qc.invalidateQueries({ queryKey: ["inventory-balance"] });
      qc.invalidateQueries({ queryKey: ["inventory-transactions"] });
    } catch (err: unknown) {
      setStatus("error");
      setMessage(parseApiError(err, "The movement could not be saved."));
    }
  };

  const labelClass = "block text-xs font-semibold mb-1.5 text-muted-foreground";
  const inputClass = "w-full rounded-xl border border-border bg-background px-3 py-2.5 text-sm focus:outline-none focus:ring-2 transition-all";
  const accent = MOVEMENT_META[movementType].accent;
  const quantityLabel = movementType === "adjust" ? QUANTITY_LABELS[adjustmentType] : "Quantity";

  if (ready && allowedTypes.length === 0) {
    return (
      <div className="p-8">
        <h1 className="text-2xl font-bold tracking-tight">Stock Movement</h1>
        <p className="text-sm text-muted-foreground mt-2">You don&apos;t have permission to record stock movements.</p>
      </div>
    );
  }

  return (
    <div className="p-8 space-y-8">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
          INVENTORY / OPERATIONS
        </p>
        <h1 className="text-2xl font-bold tracking-tight">Stock Movement</h1>
        <p className="text-sm text-muted-foreground mt-1">{MOVEMENT_META[movementType].description}</p>
      </div>

      <div className="bg-card border border-border rounded-2xl p-6 max-w-xl space-y-5">
        <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl w-fit flex-wrap">
          {allowedTypes.map((t) => (
            <button
              key={t.value}
              type="button"
              onClick={() => selectType(t.value)}
              className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150 ${
                movementType === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {movementType === "adjust" && (
          <div className="flex items-center gap-1 p-1 bg-muted/30 rounded-xl w-fit">
            {ADJUSTMENT_TYPES.map((t) => (
              <button
                key={t.value}
                type="button"
                onClick={() => setAdjustmentType(t.value)}
                className={`px-3 py-1 rounded-lg text-[11px] font-semibold transition-all duration-150 ${
                  adjustmentType === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}

        {status === "success" && (
          <div className="rounded-xl border px-4 py-3 text-sm" style={{ background: "#0F78FF0D", borderColor: "#0F78FF4D", color: "#0049A7" }}>
            {message}
          </div>
        )}
        {status === "error" && (
          <div role="alert" className="rounded-xl border px-4 py-3 text-sm" style={{ background: "#1D0DB00D", borderColor: "#1D0DB04D", color: "#1D0DB0" }}>
            {message}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-5">
          <div>
            <label className={labelClass}>Product</label>
            <SearchableSelect
              value={form.product_id}
              onChange={(v) => {
                const p = (products ?? []).find((x) => x.id === v);
                setForm((f) => ({ ...f, product_id: v, variant_id: "", unit_id: p?.unit_id ?? f.unit_id }));
              }}
              placeholder="— select product —"
              accent={accent}
              options={productOptions}
            />
            {product && (
              <p className="text-[11px] text-muted-foreground mt-1">
                Kind: <span className="font-medium text-foreground">{KIND_LABEL[product.product_type] ?? product.product_type}</span>
              </p>
            )}
          </div>

          {variants.length > 0 && (
            <div>
              <label className={labelClass}>SKU</label>
              <SearchableSelect
                clearable
                value={form.variant_id}
                onChange={(v) => set("variant_id", v)}
                placeholder="No SKU (general stock)"
                accent={accent}
                options={variantOptions}
              />
            </div>
          )}

          {movementType === "transfer" ? (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className={labelClass}>From Warehouse</label>
                <SearchableSelect
                  value={form.from_warehouse_id}
                  onChange={(v) => setForm((f) => ({ ...f, from_warehouse_id: v, to_warehouse_id: f.to_warehouse_id === v ? "" : f.to_warehouse_id }))}
                  placeholder="— from —"
                  accent={accent}
                  options={warehouseOptions}
                />
              </div>
              <div>
                <label className={labelClass}>To Warehouse</label>
                <SearchableSelect
                  value={form.to_warehouse_id}
                  onChange={(v) => set("to_warehouse_id", v)}
                  placeholder="— to —"
                  accent={accent}
                  options={warehouseOptions.filter((w) => w.value !== form.from_warehouse_id)}
                />
              </div>
            </div>
          ) : (
            <div>
              <label className={labelClass}>Warehouse</label>
              <SearchableSelect
                value={form.warehouse_id}
                onChange={(v) => set("warehouse_id", v)}
                placeholder="— select warehouse —"
                accent={accent}
                options={warehouseOptions}
              />
            </div>
          )}

          {hasCurrentBalance && (
            <div className="rounded-xl bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
              Current balance{form.variant_id ? " of this SKU" : ""}: <span className="font-semibold text-foreground">{currentBalance.toFixed(4)}{unitLabel ? ` ${unitLabel}` : ""}</span>
              {form.quantity && !qtyError && (
                <> &rarr; resulting balance: <span className="font-semibold text-foreground">{previewBalance.toFixed(4)}</span></>
              )}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className={labelClass}>{quantityLabel}</label>
              <input
                type="number" min={minQty} step="0.0001"
                className={inputClass}
                value={form.quantity}
                onChange={(e) => set("quantity", e.target.value)}
                aria-invalid={!!qtyError}
                required
              />
              {qtyError && <p className="text-[11px] mt-1" style={{ color: "#1D0DB0" }}>{qtyError}</p>}
            </div>
            <div>
              <label className={labelClass}>Unit</label>
              {product?.unit_id ? (
                <div className={`${inputClass} bg-muted/40 text-muted-foreground`} title="Stock is kept in the product's own unit">
                  {productUnit?.label ?? "—"}
                </div>
              ) : (
                <SearchableSelect
                  value={form.unit_id}
                  onChange={(v) => set("unit_id", v)}
                  placeholder="— unit —"
                  accent={accent}
                  options={unitOptions}
                />
              )}
            </div>
          </div>

          {movementType === "in" && (
            <div>
              <label className={labelClass}>Unit Cost (₹)</label>
              <input
                type="number" min="0" step="0.01"
                className={inputClass}
                value={form.unit_cost}
                onChange={(e) => set("unit_cost", e.target.value)}
              />
            </div>
          )}

          <div>
            <label className={labelClass}>Date</label>
            <DatePicker value={form.transaction_date} onChange={(v) => set("transaction_date", v)} max={today} required />
            {dateError && <p className="text-[11px] mt-1" style={{ color: "#1D0DB0" }}>{dateError}</p>}
          </div>

          <div>
            <label className={labelClass}>{movementType === "adjust" ? "Reason / Remarks" : "Notes"}</label>
            <textarea
              className={inputClass + " resize-none"}
              rows={2}
              value={form.notes}
              onChange={(e) => set("notes", e.target.value)}
              required={movementType === "adjust"}
              placeholder={movementType === "adjust" ? "e.g. Physical stock count, write-off, damage" : undefined}
            />
          </div>

          <button
            type="submit"
            disabled={status === "loading" || !form.product_id || !form.unit_id || !!qtyError || !!dateError || sameWarehouse}
            className="w-full rounded-xl px-4 py-2.5 text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-50"
            style={{ background: accent }}
          >
            {status === "loading" ? MOVEMENT_META[movementType].savingCta : MOVEMENT_META[movementType].cta}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function StockMovementPage() {
  return (
    <Suspense fallback={null}>
      <StockMovementForm />
    </Suspense>
  );
}
