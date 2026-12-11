"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Ban, CheckCircle2, Pencil, RefreshCw } from "lucide-react";
import platformApi, { platformError } from "@/lib/platform-api";
import { DataTable, Column } from "@/components/shared/data-table";
import { ModalShell } from "@/components/shared/modal-shell";
import { StatusBadge } from "@/components/shared/status-badge";
import { COMPANY_FIELDS, CompanyStatus, formatDateTime, inputClass } from "../shared";

type UserRow = Record<string, unknown> & {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_owner: boolean;
  must_change_password: boolean;
  last_login_at: string | null;
  roles: string[];
};

type Company = Record<string, string | null> & {
  id: string;
  name: string;
  status: "active" | "suspended";
  created_at: string | null;
  suspended_at: string | null;
} & { users: UserRow[] };

export default function CompanyDetailPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState<"suspend" | "activate" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [setupResult, setSetupResult] = useState<string | null>(null);

  const { data: company, isLoading } = useQuery({
    queryKey: ["platform-company", id],
    queryFn: async () => (await platformApi.get(`/companies/${id}`)).data.data as Company,
  });

  useEffect(() => {
    if (company && !editing) {
      setForm(Object.fromEntries(COMPANY_FIELDS.map((f) => [f.key, (company[f.key] as string | null) ?? ""])));
    }
  }, [company, editing]);

  const refresh = (data: Company) => {
    queryClient.setQueryData(["platform-company", id], data);
    queryClient.invalidateQueries({ queryKey: ["platform-companies"] });
  };

  const save = useMutation({
    mutationFn: async () => (await platformApi.patch(`/companies/${id}`, form)).data.data as Company,
    onSuccess: (data) => { refresh(data); setEditing(false); setError(null); },
    onError: (err) => setError(platformError(err, "Could not save.")),
  });

  const changeStatus = useMutation({
    mutationFn: async (action: "suspend" | "activate") =>
      (await platformApi.post(`/companies/${id}/${action}`)).data.data as Company,
    onSuccess: (data) => { refresh(data); setConfirm(null); },
    onError: (err) => { setError(platformError(err, "Could not change the status.")); setConfirm(null); },
  });

  const starterSetup = useMutation({
    mutationFn: async () =>
      (await platformApi.post(`/companies/${id}/initialize`)).data as {
        data: { added: Record<string, number>; total_added: number };
        message: string;
      },
    onSuccess: (res) => {
      const added = Object.entries(res.data.added).filter(([, n]) => n > 0);
      setSetupResult(
        added.length
          ? `Added ${added.map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`).join(", ")}.`
          : "Starter setup was already complete. Nothing added."
      );
      setSetupOpen(false);
    },
    onError: (err) => { setError(platformError(err, "Could not apply the starter setup.")); setSetupOpen(false); },
  });

  if (isLoading || !company) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const suspended = company.status === "suspended";
  const userColumns: Column<UserRow>[] = [
    {
      key: "email",
      header: "User",
      render: (u) => (
        <div>
          <div className="font-medium">{u.full_name || u.email}</div>
          {u.full_name && <div className="text-xs text-muted-foreground">{u.email}</div>}
        </div>
      ),
    },
    { key: "roles", header: "Roles", render: (u) => u.roles.join(", ") || "—" },
    {
      key: "is_active",
      header: "Status",
      render: (u) => (
        <div className="flex gap-1 flex-wrap">
          <StatusBadge status={u.is_active ? "active" : "inactive"} />
          {u.is_owner && <StatusBadge status="approved" label="Company Admin" />}
          {u.must_change_password && <StatusBadge status="pending" label="Temporary password" />}
        </div>
      ),
    },
    { key: "last_login_at", header: "Last sign-in", render: (u) => formatDateTime(u.last_login_at) },
  ];

  return (
    <div className="space-y-4">
      <Link href="/platform/companies" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:underline">
        <ArrowLeft className="w-4 h-4" /> Companies
      </Link>

      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold">{company.name}</h1>
            <CompanyStatus status={company.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            Created {formatDateTime(company.created_at)}
            {suspended && ` · Suspended ${formatDateTime(company.suspended_at)}`}
          </p>
        </div>
        {suspended ? (
          <button
            onClick={() => setConfirm("activate")}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium hover:bg-primary/90"
          >
            <CheckCircle2 className="w-4 h-4" /> Activate
          </button>
        ) : (
          <button
            onClick={() => setConfirm("suspend")}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md border border-violet-300 text-violet-700 text-sm font-medium hover:bg-violet-50 dark:hover:bg-violet-950/30"
          >
            <Ban className="w-4 h-4" /> Suspend
          </button>
        )}
      </div>

      {error && (
        <p className="text-sm text-violet-600 bg-violet-50 dark:bg-violet-950/30 border border-violet-200 dark:border-violet-800 rounded-md px-3 py-2">
          {error}
        </p>
      )}

      <section className="bg-card border rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-medium">Company details</h2>
          {!editing ? (
            <button onClick={() => setEditing(true)} className="flex items-center gap-1 text-sm text-primary hover:underline">
              <Pencil className="w-4 h-4" /> Edit
            </button>
          ) : (
            <div className="flex gap-2">
              <button onClick={() => { setEditing(false); setError(null); }} className="px-3 py-1.5 rounded-md border text-sm">Cancel</button>
              <button
                onClick={() => save.mutate()}
                disabled={save.isPending || !form.name?.trim()}
                className="px-3 py-1.5 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60"
              >
                {save.isPending ? "Saving…" : "Save"}
              </button>
            </div>
          )}
        </div>
        <div className="grid grid-cols-2 gap-4">
          {COMPANY_FIELDS.map((f) => (
            <div key={f.key} className={`space-y-1 ${f.multiline ? "col-span-2" : ""}`}>
              <div className="text-xs text-muted-foreground">{f.label}</div>
              {editing ? (
                f.multiline ? (
                  <textarea rows={2} value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className={inputClass} />
                ) : (
                  <input value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className={inputClass} />
                )
              ) : (
                <div className="text-sm whitespace-pre-line">{(company[f.key] as string | null) || "—"}</div>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="bg-card border rounded-xl p-6 flex items-start justify-between gap-4">
        <div>
          <h2 className="font-medium">Starter setup</h2>
          <p className="text-xs text-muted-foreground">
            Units, stores, processes, document numbering, categories, trim types, colours, sizes, CRM pipeline and retail
            settings. Re-applying only adds what is missing; it never changes or removes anything.
          </p>
          {setupResult && <p className="text-sm mt-2">{setupResult}</p>}
        </div>
        <button
          onClick={() => { setSetupResult(null); setSetupOpen(true); }}
          className="flex-shrink-0 flex items-center gap-1.5 px-3 py-2 rounded-md border text-sm hover:bg-muted"
        >
          <RefreshCw className="w-4 h-4" /> Re-apply starter setup
        </button>
      </section>

      <section className="bg-card border rounded-xl">
        <div className="px-6 pt-5 pb-2">
          <h2 className="font-medium">Users</h2>
          <p className="text-xs text-muted-foreground">The Company Admin adds and manages the rest from inside the company.</p>
        </div>
        <DataTable columns={userColumns} data={company.users} rowKey={(u) => u.id} emptyMessage="No users yet." />
      </section>

      {setupOpen && (
        <ModalShell maxWidth="max-w-md" onClose={() => setSetupOpen(false)}>
          <div className="p-6 space-y-4">
            <h3 className="text-lg font-semibold">Re-apply starter setup?</h3>
            <p className="text-sm text-muted-foreground">
              Adds any default units, stores, processes, numbering, categories, colours, sizes, CRM or retail settings
              this company is missing. Existing entries, including ones they renamed, are left as they are.
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setSetupOpen(false)} className="px-3 py-2 rounded-md border text-sm">Cancel</button>
              <button
                onClick={() => starterSetup.mutate()}
                disabled={starterSetup.isPending}
                className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60"
              >
                {starterSetup.isPending ? "Working…" : "Re-apply"}
              </button>
            </div>
          </div>
        </ModalShell>
      )}

      {confirm && (
        <ModalShell maxWidth="max-w-md" onClose={() => setConfirm(null)}>
          <div className="p-6 space-y-4">
            <h3 className="text-lg font-semibold">
              {confirm === "suspend" ? `Suspend ${company.name}?` : `Activate ${company.name}?`}
            </h3>
            <p className="text-sm text-muted-foreground">
              {confirm === "suspend"
                ? "All its users are signed out at once and cannot sign in until you activate it again. Its data is kept unchanged."
                : "Its users can sign in again with their existing passwords."}
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setConfirm(null)} className="px-3 py-2 rounded-md border text-sm">Cancel</button>
              <button
                onClick={() => changeStatus.mutate(confirm)}
                disabled={changeStatus.isPending}
                className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60"
              >
                {changeStatus.isPending ? "Working…" : confirm === "suspend" ? "Suspend" : "Activate"}
              </button>
            </div>
          </div>
        </ModalShell>
      )}
    </div>
  );
}
