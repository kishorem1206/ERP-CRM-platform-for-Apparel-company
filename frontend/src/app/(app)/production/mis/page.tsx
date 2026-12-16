"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { formatDate } from "@/lib/format";
import { DataTable, Column } from "@/components/shared/data-table";

const STATUS_HEX: Record<string, string> = {
  draft: "#94A3B8", planned: "#0049A7", approved: "#0F78FF",
  in_production: "#8174F5", qc: "#A096F7", packing: "#A096F7",
  completed: "#0F78FF", cancelled: "#1D0DB0",
  pending: "#0049A7", received: "#0F78FF", partial: "#A096F7",
  issued: "#8174F5", open: "#0049A7", closed: "#0F78FF",
};

function StatusDot({ status }: { status: string }) {
  const color = STATUS_HEX[status] ?? "#94A3B8";
  const label = status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-bold whitespace-nowrap"
      style={{ background: `${color}18`, color }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

interface MISItem {
  used_qty: string | null;
  returned_qty: string | null;
  wastage_qty: string | null;
  issued_qty: string;
}

type MIS = Record<string, unknown> & {
  id: string;
  issue_number: string;
  lot_number: string | null;
  issue_date: string;
  status: string;
  warehouse_name: string | null;
  stage_name: string | null;
  notes: string | null;
  items: MISItem[];
};

function reconciled(items: MISItem[]): boolean {
  if (items.length === 0) return false;
  return items.every((i) => i.used_qty !== null || i.returned_qty !== null || i.wastage_qty !== null);
}

type Row = MIS & { return_state: string };

const columns: Column<Row>[] = [
  { key: "issue_number", header: "MIS No.", sortable: true },
  { key: "lot_number", header: "Lot No.", sortable: true, render: (row) => row.lot_number ?? "—" },
  { key: "stage_name", header: "Stage", sortable: true, render: (row) => row.stage_name ?? "—" },
  { key: "issue_date", header: "Issue Date", sortable: true, render: (row) => formatDate(row.issue_date) },
  { key: "warehouse_name", header: "Warehouse", sortable: true, render: (row) => row.warehouse_name ?? "—" },
  {
    key: "status",
    header: "Status",
    sortable: true,
    render: (row) => <StatusDot status={row.status} />,
  },
  {
    key: "return_state",
    header: "Material Return",
    sortable: true,
    render: (row) =>
      row.return_state === "Recorded" ? (
        <span className="text-[11px] font-semibold" style={{ color: "#0F78FF" }}>Recorded</span>
      ) : (
        <span className="text-[11px] text-muted-foreground">Pending</span>
      ),
  },
];

/** Every slip, 200 at a time (the API pages its results). */
async function fetchAllSlips(): Promise<MIS[]> {
  const rows: MIS[] = [];
  for (let page = 1; page <= 100; page++) {
    const res = await api.get("/production/mis", { params: { page, page_size: 200 } });
    const batch = (res.data.data ?? []) as MIS[];
    rows.push(...batch);
    const total = res.data.meta?.total ?? rows.length;
    if (rows.length >= total || batch.length === 0) break;
  }
  return rows;
}

export default function MISPage() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["production-mis"],
    queryFn: fetchAllSlips,
  });
  const rows = useMemo<Row[]>(() => {
    const all = (data ?? []).map((m) => ({ ...m, return_state: reconciled(m.items) ? "Recorded" : "Pending" }));
    const q = search.trim().toLowerCase();
    if (!q) return all;
    return all.filter((m) => [m.issue_number, m.lot_number, m.stage_name, m.warehouse_name, m.status]
      .some((v) => (v ?? "").toString().toLowerCase().includes(q)));
  }, [data, search]);
  const emptyMessage = search.trim() ? `No slips match "${search.trim()}".` : "No material has been issued to production yet.";

  return (
    <div className="p-8 space-y-8">
      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">PRODUCTION / MATERIALS</p>
          <h1 className="text-2xl font-bold tracking-tight">Material Issue Slips</h1>
          <p className="text-sm text-muted-foreground mt-1">Track raw material issued from warehouse to production.</p>
        </div>
      </div>

      {/* Card-wrapped table */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border flex-wrap">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">ISSUE SLIPS</p>
            <p className="text-sm font-medium mt-0.5">
              All material issue records
              {data && <span className="text-muted-foreground font-normal"> · {data.length} {data.length === 1 ? "slip" : "slips"}</span>}
            </p>
          </div>
          <input
            className="w-full max-w-xs rounded-xl border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Search MIS no., lot, stage, warehouse"
            aria-label="Search slips"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <DataTable
          columns={columns}
          data={rows}
          loading={isLoading}
          error={isError ? parseApiError(error, "Could not load material issue slips.") : null}
          onRetry={() => refetch()}
          emptyMessage={emptyMessage}
          rowKey={(row) => row.id}
          onRowClick={(row) => router.push(`/production/mis/${row.id}`)}
        />
      </div>
    </div>
  );
}
