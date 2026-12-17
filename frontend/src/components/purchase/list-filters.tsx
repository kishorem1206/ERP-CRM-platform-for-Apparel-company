"use client";

// Search and Vendor filter for the purchase lists (POs, GRNs). The search waits for typing to
// pause before asking the server; the vendor list is every vendor, active or not.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import api from "@/lib/api";
import { SearchableSelect } from "@/components/shared/searchable-select";

export function PurchaseListFilters({ label, placeholder, onSearch, vendorId, onVendor }: {
  label: string; placeholder: string;
  onSearch: (term: string) => void;
  vendorId: string; onVendor: (id: string) => void;
}) {
  const [text, setText] = useState("");
  useEffect(() => {
    const t = setTimeout(() => onSearch(text.trim()), 300);
    return () => clearTimeout(t);
  }, [text, onSearch]);
  const vendors = useQuery({
    queryKey: ["vendors-filter"],
    queryFn: async () => ((await api.get("/purchase/vendors", { params: { active_only: false, page_size: 200 } })).data.data ?? []) as { id: string; name: string; code: string }[],
    staleTime: 60_000,
  });
  return (
    <div className="flex items-center gap-2 flex-wrap">
      <div className="relative w-72">
        <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
        <input
          type="search" value={text} onChange={(e) => setText(e.target.value)} maxLength={100}
          placeholder={placeholder} aria-label={label}
          className="w-full rounded-xl border border-input bg-background pl-8 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
        />
      </div>
      <div className="w-60">
        <SearchableSelect
          value={vendorId}
          onChange={onVendor}
          placeholder="All vendors"
          options={(vendors.data ?? []).map((v) => ({ value: v.id, label: `${v.name} (${v.code})` }))}
        />
      </div>
    </div>
  );
}
