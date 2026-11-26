/** Inventory has two groups: Raw Materials (yarn, fabric, trims, packing,
 *  anything else) and Finished Goods, which only come from production
 *  (a Style makes its product). The kind is stored as product_type. */
export type RawKind = "yarn" | "fabric" | "trim" | "packing" | "raw_material";
export type ProductKind = RawKind | "finished_good";

export const RAW_KINDS: { value: RawKind; label: string }[] = [
  { value: "yarn", label: "Yarn" },
  { value: "fabric", label: "Fabric" },
  { value: "trim", label: "Trims" },
  { value: "packing", label: "Packing" },
  { value: "raw_material", label: "Other" },
];

export const KIND_LABELS: Record<ProductKind, string> = {
  yarn: "Yarn", fabric: "Fabric", trim: "Trims", packing: "Packing", raw_material: "Other",
  finished_good: "Finished Good",
};

/** "Raw Material · Fabric" / "Finished Good" */
export const kindLabel = (t: string) =>
  t === "finished_good" ? "Finished Good" : `Raw Material · ${KIND_LABELS[t as ProductKind] ?? t}`;
