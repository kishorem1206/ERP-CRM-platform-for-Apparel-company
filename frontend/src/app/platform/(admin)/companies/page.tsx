"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import platformApi, { platformError } from "@/lib/platform-api";
import { DataTable, Column } from "@/components/shared/data-table";
import { SearchableSelect } from "@/components/shared/searchable-select";
import { CompanyStatus, formatDateTime } from "./shared";

type CompanyRow = Record<string, unknown> & {
  id: string;
  name: string;
  status: "active" | "suspended";
  city: string | null;
  gstin: string | null;
  users_total: number;
  users_active: number;
  admin_email: string | null;
  last_login_at: string | null;
  created_at: string | null;
};

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "active", label: "Active" },
  { value: "suspended", label: "Suspended" },
];

export default function CompaniesPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  // Search once typing pauses, not on every key.
  const [term, setTerm] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setTerm(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data = [], isLoading, isError, error, refetch } = useQuery({
    queryKey: ["platform-companies", term, status],
    queryFn: async () =>
      (await platformApi.get("/companies", { params: { search: term || undefined, status: status || undefined } }))
        .data.data as CompanyRow[],
  });

  const columns: Column<CompanyRow>[] = [
    {
      key: "name",
      header: "Company",
      sortable: true,
      render: (r) => (
        <div>
          <div className="font-medium">{r.name}</div>
          <div className="text-xs text-muted-foreground">{[r.city, r.gstin].filter(Boolean).join(" · ")}</div>
        </div>
      ),
    },
    { key: "status", header: "Status", sortable: true, render: (r) => <CompanyStatus status={r.status} /> },
    { key: "admin_email", header: "Company Admin", render: (r) => r.admin_email ?? <span className="text-muted-foreground">—</span> },
    { key: "users_total", header: "Users", sortable: true, render: (r) => `${r.users_active} / ${r.users_total}` },
    { key: "last_login_at", header: "Last sign-in", sortable: true, render: (r) => formatDateTime(r.last_login_at) },
    { key: "created_at", header: "Created", sortable: true, render: (r) => formatDateTime(r.created_at) },
  ];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">Companies</h1>
          <p className="text-sm text-muted-foreground">Every company on the platform. Each one sees only its own data.</p>
        </div>
        <Link
          href="/platform/companies/new"
          className="flex items-center gap-1.5 px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium hover:bg-primary/90"
        >
          <Plus className="w-4 h-4" />
          New company
        </Link>
      </div>

      <div className="flex items-center gap-3">
        <div className="relative flex-1 max-w-sm">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, city, GSTIN or admin email"
            aria-label="Search companies"
            className="w-full border rounded-md pl-9 pr-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30"
          />
        </div>
        <div className="w-48">
          <SearchableSelect options={STATUS_OPTIONS} value={status} onChange={setStatus} placeholder="All statuses" />
        </div>
      </div>

      <div className="bg-card border rounded-xl">
        <DataTable
          columns={columns}
          data={data}
          loading={isLoading}
          rowKey={(r) => r.id}
          onRowClick={(r) => router.push(`/platform/companies/${r.id}`)}
          emptyMessage="No companies match."
          error={isError ? platformError(error, "The companies could not be loaded.") : null}
          onRetry={() => refetch()}
        />
      </div>
    </div>
  );
}
