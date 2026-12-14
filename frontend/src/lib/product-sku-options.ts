import type { SelectOption } from "@/components/shared/searchable-select";

/** A product as /products returns it, with the SKUs (variants) under it. */
export interface ProductWithSkus {
  id: string;
  code: string;
  name: string;
  variants?: {
    id: string; sku: string; is_active?: boolean;
    colour_name?: string | null; size_name?: string | null; dia?: string | number | null;
  }[];
}

export type PickBy = "name" | "sku";

/** One option per orderable SKU: each active variant (colour / size / dia)
 *  of a product that has them, or the product itself (its code is its SKU).
 *  The option value is "productId" or "productId:variantId" — see splitSkuValue. */
export function productSkuOptions(products: ProductWithSkus[], pickBy: PickBy): SelectOption[] {
  const out: SelectOption[] = [];
  for (const p of products) {
    const variants = (p.variants ?? []).filter((v) => v.is_active !== false);
    if (variants.length === 0) {
      out.push(pickBy === "sku"
        ? { value: p.id, label: p.code, meta: p.name }
        : { value: p.id, label: p.name, meta: `SKU ${p.code}` });
      continue;
    }
    for (const v of variants) {
      const detail = [v.dia != null && v.dia !== "" ? `${Number(v.dia)}dia` : null, v.size_name, v.colour_name ?? (v.dia != null ? "Grey" : null)]
        .filter(Boolean).join(" · ");
      out.push(pickBy === "sku"
        ? { value: `${p.id}:${v.id}`, label: v.sku, meta: detail ? `${p.name} · ${detail}` : p.name }
        : { value: `${p.id}:${v.id}`, label: detail ? `${p.name} — ${detail}` : p.name, meta: `SKU ${v.sku}` });
    }
  }
  return out;
}

export function splitSkuValue(value: string): { product_id: string; variant_id: string | null } {
  const [product_id, variant_id] = value.split(":");
  return { product_id: product_id ?? "", variant_id: variant_id || null };
}

export const skuValue = (productId: string, variantId?: string | null) =>
  productId ? (variantId ? `${productId}:${variantId}` : productId) : "";
