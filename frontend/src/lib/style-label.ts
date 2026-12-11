/** "IC-298 · Kids Tee": the style's code ahead of its name, or just the name
 *  when there's no separate code (many styles use the name as the code). */
export function styleLabel(name: string | null | undefined, code?: string | null): string {
  if (!name) return code || "—";
  return code && code !== name ? `${code} · ${name}` : name;
}
