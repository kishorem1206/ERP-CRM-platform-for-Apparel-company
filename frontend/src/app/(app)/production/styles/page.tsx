"use client";
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Plus, Pencil, Search } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { Can, usePermissions } from "@/lib/permissions";
import { DataTable, Column } from "@/components/shared/data-table";

const INDIGO = "#0049A7";

type Style = Record<string, unknown> & {
  id: string;
  name: string;
  code: string | null;
  garment_type: string | null;
  gender: string | null;
  season: string | null;
  final_output_unit: string | null;
  version: number;
  is_active: boolean;
  product_id: string | null;
  product_name: string | null;
  product_code: string | null;
};

const STATUS = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "", label: "All" },
];

export default function StylesPage() {
  const router = useRouter();
  const { can } = usePermissions();
  const canEdit = can("production.edit");

  const { data: all, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["styles-list"],
    queryFn: async () => (await api.get("/production/styles")).data.data as Style[],
  });
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("active");
  const data = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (all ?? []).filter((s) =>
      (status === "" || s.is_active === (status === "active")) &&
      (!q || [s.name, s.code, s.garment_type, s.gender, s.season, s.product_name, s.product_code]
        .some((v) => typeof v === "string" && v.toLowerCase().includes(q))));
  }, [all, search, status]);
  const unlinked = (all ?? []).filter((s) => s.is_active && !s.product_id).length;

  const columns: Column<Style>[] = [
    {
      key: "name",
      header: "Style",
      render: (row) => (
        <div>
          <p className="font-medium">{row.name}</p>
          {row.code && row.code !== row.name && (
            <p className="text-xs text-muted-foreground font-mono">{row.code}</p>
          )}
        </div>
      ),
    },
    {
      key: "product_name",
      header: "Finished item",
      render: (row) => row.product_id ? (
        <div>
          <p className="text-sm">{row.product_name ?? "—"}</p>
          {row.product_code && <p className="text-xs text-muted-foreground font-mono">{row.product_code}</p>}
        </div>
      ) : (
        <span className="text-xs font-semibold text-amber-700" title="Save the style to create its finished item; lots can't add stock without one">Not linked</span>
      ),
    },
    { key: "garment_type", header: "Garment Type", render: (row) => row.garment_type || "—" },
    { key: "gender", header: "Product Category", render: (row) => row.gender || "—" },
    { key: "season", header: "Season", render: (row) => row.season || "—" },
    { key: "final_output_unit", header: "Final Output", render: (row) => row.final_output_unit || "—" },
    {
      key: "version",
      header: "Version",
      render: (row) => <span className="font-mono text-xs">v{row.version}</span>,
    },
    {
      key: "is_active",
      header: "Status",
      render: (row) => (
        <span
          className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
          style={{
            background: row.is_active ? "#0F78FF18" : "#94A3B818",
            color: row.is_active ? "#0F78FF" : "#94A3B8",
          }}
        >
          <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: row.is_active ? "#0F78FF" : "#94A3B8" }} />
          {row.is_active ? "Active" : "Inactive"}
        </span>
      ),
    },
    ...(!canEdit ? [] : [{
      key: "edit",
      header: "",
      render: (row: Style) => (
        <button
          onClick={(e) => {
            e.stopPropagation();
            router.push(`/production/styles/${row.id}/edit`);
          }}
          className="p-1 rounded transition-colors hover:bg-muted text-muted-foreground"
          title="Edit style"
        >
          <Pencil className="h-3.5 w-3.5" />
        </button>
      ),
    }]),
  ];

  return (
    <div className="p-8 space-y-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / STYLES</p>
          <h1 className="text-2xl font-bold tracking-tight">Style Master</h1>
          <p className="text-sm text-muted-foreground mt-1">
            The production blueprint for every garment — variants, materials, workflow, and rates.
          </p>
        </div>
        <Can perm="production.create"><button
          onClick={() => router.push("/production/styles/new")}
          className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white transition-all duration-200 hover:opacity-90 active:scale-95"
          style={{ background: INDIGO }}
        >
          <Plus className="h-4 w-4" /> New Style
        </button></Can>
      </div>

      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ALL STYLES</p>
            <p className="text-sm font-medium mt-0.5">
              {isError ? "—" : <>{data.length} record{data.length !== 1 ? "s" : ""}{data.length !== (all ?? []).length && ` of ${(all ?? []).length}`} · newest first</>}
            </p>
            {unlinked > 0 && (
              <p className="text-xs text-amber-700 mt-0.5">{unlinked} active style{unlinked === 1 ? " has" : "s have"} no finished item linked</p>
            )}
          </div>
          <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1 p-1 bg-muted/50 rounded-xl">
            {STATUS.map((o) => (
              <button key={o.value} onClick={() => setStatus(o.value)}
                className={`px-3 py-1 rounded-lg text-xs font-semibold ${status === o.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
                {o.label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2 border rounded-xl px-3 py-1.5 bg-background w-72">
            <Search className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, code, type, season…"
              className="text-sm bg-transparent outline-none w-full" />
          </div>
          </div>
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={data}
            loading={isLoading}
            error={isError ? parseApiError(error, "Couldn't load the styles.") : null}
            onRetry={() => refetch()}
            emptyMessage={search ? `No style matches "${search}".`
              : (all ?? []).length ? `No ${status || ""} styles.`.replace("  ", " ")
              : can("production.create") ? "No styles yet. Create your first Style Master to begin." : "No styles yet."}
            onRowClick={(row) => router.push(`/production/styles/${row.id}`)}
          />
        </div>
      </div>
    </div>
  );
}
