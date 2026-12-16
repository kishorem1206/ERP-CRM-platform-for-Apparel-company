"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import {
  AreaChart, Area, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from "recharts";
import {
  Wind, Scissors, Package2, Factory, ShieldCheck, Truck,
  TrendingUp, Wallet, ChevronRight,
  Phone, Users, StickyNote, CheckSquare, Mail, X, CalendarClock,
  Receipt, CreditCard,
} from "lucide-react";
import api from "@/lib/api";
import { parseApiError, retryUnlessClientError } from "@/lib/api-error";
import { usePermissions } from "@/lib/permissions";
import { ModalPortal } from "@/components/shared/modal-portal";
import { todayString } from "@/components/shared/date-picker";

/* ── Brand palette ──────────────────────────────────────── */
const INDIGO   = "#0049A7";
const LAVENDER = "#0F78FF";
const BLUE     = "#0049A7";
const TEAL     = "#8174F5";

/* ── Helpers ─────────────────────────────────────────────── */
const INR = (v: number) =>
  `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

/** "2026-12" → "Dec". */
const monthShort = (m: string) => {
  const [y, mo] = m.split("-").map(Number);
  return new Date(y, mo - 1, 1).toLocaleDateString("en-IN", { month: "short" });
};

type DashboardData = {
  money: {
    revenue_mtd: string; receivable: string; payable: string;
    monthly: { month: string; revenue: string; purchase: string }[];
  } | null;
  production: {
    open_lots: number; cutting: number; in_qc_or_packing: number; open_fabric_runs: number;
    recent_lots: { id: string; lot_number: string; status: string; planned_qty: number; style_name: string | null }[];
  } | null;
  materials: { yarn_lots: number; fabric_lots: number } | null;
  orders_to_ship: number | null;
};

/* ── Status meta ─────────────────────────────────────────── */
const STATUS_COLOR: Record<string, string> = {
  cutting:           TEAL,
  checking:          "#A096F7",
  packing:           "#0F78FF",
  completed:         "#0F78FF",
  cancelled:         "#1D0DB0",
};
const STATUS_LABEL: Record<string, string> = {
  cutting:           "Cutting",
  checking:          "Checking",
  packing:           "Packing",
  completed:         "Done",
  cancelled:         "Cancelled",
};

/* ── Skeleton pulse ──────────────────────────────────────── */
function Skeleton({ className = "" }: { className?: string }) {
  return <span className={`block rounded-md bg-muted animate-pulse ${className}`} aria-hidden />;
}

/* ── Custom chart tooltip ────────────────────────────────── */
function ChartTooltip({
  active, payload, label,
}: {
  active?: boolean;
  payload?: { name: string; value: number; color: string }[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border border-border rounded-lg shadow-lg px-3 py-2 text-xs">
      <p className="font-semibold mb-1 text-foreground">{label}</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.color }}>
          {p.name}:{" "}
          ₹{Number(p.value).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
        </p>
      ))}
    </div>
  );
}

/* ── Production lot status badge ─────────────────────────── */
function StatusBadge({ status }: { status: string }) {
  const color = STATUS_COLOR[status] ?? "#94A3B8";
  const label = STATUS_LABEL[status] ?? status.replace(/_/g, " ");
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded whitespace-nowrap"
      style={{ background: `${color}1A`, color, fontSize: 11, fontWeight: 700 }}
    >
      <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
      {label}
    </span>
  );
}

/* ── KPI metric card ──────────────────────────────────────── */
function KpiCard({
  label, value, sublabel, icon: Icon, accent, loading, href,
}: {
  label: string; value: string; sublabel?: string;
  icon: React.ComponentType<{ className?: string; style?: React.CSSProperties }>;
  accent: string; loading: boolean; href?: string;
}) {
  const body = (
    <div className="bg-card border border-border rounded-2xl p-5 flex-1 min-w-[200px] h-full hover:border-primary/40 transition-colors">
      <div className="flex items-start justify-between gap-3">
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{label}</p>
        <div
          className="w-8 h-8 rounded-lg flex items-center justify-center flex-shrink-0"
          style={{ background: `${accent}14`, border: `1px solid ${accent}28` }}
        >
          <Icon className="h-4 w-4" style={{ color: accent }} />
        </div>
      </div>
      {loading ? (
        <Skeleton className="h-7 w-24 mt-2" />
      ) : (
        <p className="text-2xl font-bold tracking-tight tabular-nums mt-2">{value}</p>
      )}
      {sublabel && <p className="text-xs text-muted-foreground mt-1">{sublabel}</p>}
    </div>
  );
  return href ? <Link href={href} className="flex-1 min-w-[200px]">{body}</Link> : body;
}

/* ── Manufacturing pipeline node ─────────────────────────── */
interface PipelineStage {
  key: string;
  label: string;
  icon: React.ComponentType<{ className?: string; style?: React.CSSProperties }>;
  href: string;
  accent: string;
  metric: string | null;
  metricLabel: string;
  loading: boolean;
  active: boolean;
}

function PipelineNode({ stage, isLast }: { stage: PipelineStage; isLast: boolean }) {
  const Icon = stage.icon;
  return (
    <div className="flex items-center flex-shrink-0">
      <Link
        href={stage.href}
        className="group flex flex-col items-center gap-2 px-5 py-3 rounded-xl hover:bg-muted/60 transition-all duration-200 min-w-[110px] text-center"
      >
        {/* Icon */}
        <div
          className="w-10 h-10 rounded-xl flex items-center justify-center transition-transform duration-200 group-hover:scale-105"
          style={{
            background: `${stage.accent}14`,
            border: `1.5px solid ${stage.accent}28`,
          }}
        >
          <Icon className="h-4 w-4" style={{ color: stage.accent }} />
        </div>

        {/* Metric */}
        <div className="space-y-0.5">
          {stage.loading ? (
            <Skeleton className="h-5 w-8 mx-auto" />
          ) : (
            <p
              className="text-lg font-bold leading-none tabular-nums"
              style={{ color: stage.active ? stage.accent : undefined }}
            >
              {stage.metric ?? "—"}
            </p>
          )}
          <p className="text-[10px] text-muted-foreground leading-none">{stage.metricLabel}</p>
        </div>

        {/* Label */}
        <p className="text-[10px] font-semibold uppercase tracking-widest text-muted-foreground group-hover:text-foreground transition-colors leading-none">
          {stage.label}
        </p>

        {/* Activity dot */}
        {stage.active && (
          <span
            className="w-1.5 h-1.5 rounded-full -mt-1"
            style={{ background: stage.accent }}
          />
        )}
      </Link>

      {/* Connector */}
      {!isLast && (
        <div className="flex items-center flex-shrink-0 mx-0.5">
          <div className="w-6 h-px bg-border" />
          <ChevronRight className="h-3 w-3 text-muted-foreground/40 -ml-1" />
        </div>
      )}
    </div>
  );
}

/* ── Today's Activities popup ─────────────────────────────── */
interface TodayActivity {
  id: string;
  type: string;
  title: string;
  schedule_from: string | null;
  is_done: boolean;
  lead_title: string | null;
  person_name: string | null;
}

const TODAY_ACTIVITY_ICONS: Record<string, React.ReactNode> = {
  call: <Phone className="h-3.5 w-3.5" />,
  meeting: <Users className="h-3.5 w-3.5" />,
  note: <StickyNote className="h-3.5 w-3.5" />,
  task: <CheckSquare className="h-3.5 w-3.5" />,
  email: <Mail className="h-3.5 w-3.5" />,
};

const TODAY_ACTIVITY_COLORS: Record<string, string> = {
  call: BLUE,
  meeting: LAVENDER,
  note: "#A096F7",
  task: "#0F78FF",
  email: INDIGO,
};

function dismissedKey() {
  return `today-activities-dismissed-${todayString()}`;
}

function TodayActivitiesPopup() {
  const [dismissed, setDismissed] = useState(true); // start hidden until we check sessionStorage

  useEffect(() => {
    try {
      setDismissed(sessionStorage.getItem(dismissedKey()) === "1");
    } catch {
      setDismissed(false);
    }
  }, []);

  const { data } = useQuery({
    queryKey: ["dash-today-activities"],
    queryFn: async () => {
      const now = new Date();
      const dayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
      const dayEnd = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59);
      const res = await api.get("/crm/activities", {
        params: { date_from: dayStart.toISOString(), date_to: dayEnd.toISOString(), page_size: 50 },
      });
      return (res.data.data ?? []) as TodayActivity[];
    },
    staleTime: 60_000,
  });

  const activities = (data ?? []).sort((a, b) => (a.schedule_from ?? "").localeCompare(b.schedule_from ?? ""));

  function dismiss() {
    setDismissed(true);
    try {
      sessionStorage.setItem(dismissedKey(), "1");
    } catch {
      /* private-mode storage may throw — dismissal just won't persist */
    }
  }

  if (dismissed || activities.length === 0) return null;

  const pendingCount = activities.filter((a) => !a.is_done).length;

  return (
    <ModalPortal>
    <div className="fixed bottom-6 right-6 z-50 w-[360px] bg-card border border-border rounded-2xl shadow-2xl overflow-hidden">
      <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-border">
        <div className="flex items-center gap-2.5">
          <div
            className="w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0"
            style={{ background: `${INDIGO}18`, color: INDIGO }}
          >
            <CalendarClock className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold leading-tight">Today's Activities</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              {pendingCount > 0 ? `${pendingCount} pending · ${activities.length} total` : `${activities.length} scheduled`}
            </p>
          </div>
        </div>
        <button onClick={dismiss} className="p-1 rounded-md hover:bg-muted text-muted-foreground transition-colors flex-shrink-0">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="max-h-72 overflow-y-auto divide-y divide-border">
        {activities.map((a) => {
          const color = TODAY_ACTIVITY_COLORS[a.type] ?? INDIGO;
          return (
            <div key={a.id} className="flex items-start gap-2.5 px-4 py-2.5">
              <div
                className="w-6 h-6 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5"
                style={{ background: `${color}18`, color }}
              >
                {TODAY_ACTIVITY_ICONS[a.type] ?? <CheckSquare className="h-3.5 w-3.5" />}
              </div>
              <div className="flex-1 min-w-0">
                <p className={`text-xs font-medium leading-snug truncate ${a.is_done ? "line-through text-muted-foreground" : ""}`}>
                  {a.title}
                </p>
                <p className="text-[11px] text-muted-foreground mt-0.5">
                  {a.schedule_from
                    ? new Date(a.schedule_from).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })
                    : "No time set"}
                  {(a.lead_title || a.person_name) && ` · ${a.lead_title ?? a.person_name}`}
                </p>
              </div>
            </div>
          );
        })}
      </div>
      <Link
        href="/crm/activities"
        className="block text-center text-xs font-semibold px-4 py-2.5 border-t border-border hover:bg-muted/50 transition-colors"
        style={{ color: INDIGO }}
      >
        View all activities
      </Link>
    </div>
    </ModalPortal>
  );
}

/* ══════════════════════════════════════════════════════════ */
export default function DashboardPage() {

  /* ── Data ──────────────────────────────────────────────── */
  const { ready, can } = usePermissions();
  const dashQ = useQuery({
    queryKey: ["dash-summary"],
    queryFn: async () => (await api.get("/reports/dashboard")).data.data as DashboardData,
    retry: retryUnlessClientError,
  });

  const canReports = can("reports.view");
  const salesQ = useQuery({
    queryKey: ["dash-sales-ytd"],
    enabled: canReports,
    queryFn: async () => {
      const res = await api.get("/reports/sales-summary", {
        params: { from_date: `${todayString().slice(0, 4)}-01-01`, to_date: todayString() },
      });
      return (res.data.data ?? []) as {
        customer_name: string; customer_type: string | null;
        total_amount: string; outstanding: string;
      }[];
    },
    retry: retryUnlessClientError,
  });

  /* ── Derived ───────────────────────────────────────────── */
  const money = dashQ.data?.money ?? null;
  const prod = dashQ.data?.production ?? null;
  const mats = dashQ.data?.materials ?? null;
  const toShip = dashQ.data?.orders_to_ship ?? null;

  // One point per month this year, from the server (business calendar, zero-filled).
  const trendData = (money?.monthly ?? []).map((r) => ({
    month: monthShort(r.month),
    revenue: Number(r.revenue),
    purchase: Number(r.purchase),
  }));

  const recentLots = prod?.recent_lots ?? [];

  const topCustomers = [...(salesQ.data ?? [])]
    .sort((a, b) => Number(b.total_amount) - Number(a.total_amount))
    .slice(0, 6)
    .map((r) => ({
      name: r.customer_name.length > 14 ? r.customer_name.slice(0, 13) + "…" : r.customer_name,
      revenue: Number(r.total_amount),
      outstanding: Number(r.outstanding),
    }));

  const custTypeMap: Record<string, number> = {};
  (salesQ.data ?? []).forEach((r) => {
    const t = r.customer_type || "other";
    custTypeMap[t] = (custTypeMap[t] ?? 0) + Number(r.total_amount);
  });
  const custDistData = Object.entries(custTypeMap).map(([type, amount], i) => ({
    name: type.charAt(0).toUpperCase() + type.slice(1).replace(/_/g, " "),
    value: amount,
    color: [INDIGO, TEAL, BLUE, LAVENDER][i % 4],
  }));
  const totalRevenue = (salesQ.data ?? []).reduce((s, r) => s + Number(r.total_amount), 0);

  const loading = dashQ.isLoading;
  const count = (v: number | null | undefined) => (v === null || v === undefined ? null : String(v));
  // Pipeline stages (a stage the user can't see reads "—").
  const pipeline: PipelineStage[] = [
    {
      key: "yarn", label: "Yarn", icon: Wind, href: "/inventory/lots", accent: "#A096F7",
      metric: count(mats?.yarn_lots), metricLabel: "lots in stock", loading,
      active: (mats?.yarn_lots ?? 0) > 0,
    },
    {
      key: "runs", label: "Knitting", icon: Scissors, href: "/production/fabric-production", accent: TEAL,
      metric: count(prod?.open_fabric_runs), metricLabel: "yarn to fabric", loading,
      active: (prod?.open_fabric_runs ?? 0) > 0,
    },
    {
      key: "fabric", label: "Fabric", icon: Package2, href: "/inventory/lots", accent: BLUE,
      metric: count(mats?.fabric_lots), metricLabel: "lots in stock", loading,
      active: (mats?.fabric_lots ?? 0) > 0,
    },
    {
      key: "production", label: "Production", icon: Factory, href: "/production/lots", accent: INDIGO,
      metric: count(prod?.cutting), metricLabel: "lots in cutting", loading,
      active: (prod?.cutting ?? 0) > 0,
    },
    {
      key: "qc", label: "QC & Pack", icon: ShieldCheck, href: "/production/lots", accent: "#A096F7",
      metric: count(prod?.in_qc_or_packing), metricLabel: "checking / packing", loading,
      active: (prod?.in_qc_or_packing ?? 0) > 0,
    },
    {
      key: "dispatch", label: "Dispatch", icon: Truck, href: "/sales/orders", accent: "#0F78FF",
      metric: count(toShip), metricLabel: "orders to ship", loading,
      active: (toShip ?? 0) > 0,
    },
  ];


  // This page is statically prerendered at build time, so `new Date()` must
  // not be evaluated during the initial render (server and client would
  // disagree on "now" and produce a hydration mismatch). Render a neutral
  // placeholder until mounted, then swap in the real client-side date.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const now = mounted ? new Date() : null;
  const hour = now?.getHours() ?? null;
  const greeting = hour === null ? "Welcome back" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const dateLabel = now
    ? now.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })
    : "";

  /* ── Render ─────────────────────────────────────────────── */
  return (
    <div className="p-8 space-y-8">
      <TodayActivitiesPopup />

      {/* ── Header ──────────────────────────────────────────── */}
      <div>
        <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground mb-1">
          {dateLabel}
        </p>
        <h1 className="text-2xl font-bold tracking-tight">{greeting}</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Here's where your manufacturing stands today.
        </p>
      </div>

      {dashQ.isError && (
        <div className="flex items-center gap-3 text-sm text-red-600" role="alert">
          {parseApiError(dashQ.error, "The dashboard figures could not be loaded.")}
          <button onClick={() => dashQ.refetch()} className="px-3 py-1 rounded-lg border border-red-300 text-xs font-semibold hover:bg-red-50">
            Try again
          </button>
        </div>
      )}

      {/* ── KPI Cards (each only for those who may see it) ───── */}
      {(loading || money || prod) && (
        <div className="flex flex-wrap gap-4" data-testid="dash-kpis">
          {(loading || money) && (
            <>
              <KpiCard
                label="Revenue this month"
                value={money ? INR(Number(money.revenue_mtd)) : "…"}
                sublabel="Invoiced before GST, less credit notes"
                icon={TrendingUp} accent={INDIGO} loading={loading} href="/reports/sales"
              />
              <KpiCard
                label="Receivable"
                value={money ? INR(Number(money.receivable)) : "…"}
                sublabel="Owed by customers, all open invoices"
                icon={Receipt} accent={TEAL} loading={loading} href="/reports/sales/invoice-register"
              />
              <KpiCard
                label="Payable"
                value={money ? INR(Number(money.payable)) : "…"}
                sublabel="Owed to vendors, all open GRNs"
                icon={CreditCard} accent="#A096F7" loading={loading} href="/reports/purchasing/vendor-payable-ageing"
              />
            </>
          )}
          {(loading || prod) && (
            <KpiCard
              label="Open lots"
              value={prod ? String(prod.open_lots) : "…"}
              sublabel="In cutting, checking or packing"
              icon={Factory} accent="#0F78FF" loading={loading} href="/production/lots"
            />
          )}
        </div>
      )}

      {/* ── Manufacturing Pipeline ───────────────────────────── */}
      <div className="bg-card border border-border rounded-2xl overflow-hidden">
        <div className="flex items-center justify-between px-6 pt-5 pb-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">
              Manufacturing Pipeline
            </p>
            <p className="text-sm font-medium mt-0.5">Live production journey</p>
          </div>
          <Link
            href="/production/lots"
            className="flex items-center gap-1 text-xs text-primary hover:underline font-medium"
          >
            All lots <ChevronRight className="h-3 w-3" />
          </Link>
        </div>
        <div className="flex items-center px-4 pb-5 overflow-x-auto">
          {pipeline.map((stage, i) => (
            <PipelineNode key={stage.key} stage={stage} isLast={i === pipeline.length - 1} />
          ))}
        </div>
      </div>

      {/* ── Row 2: Revenue chart + Production lots list ──────── */}
      <div className="grid grid-cols-1 xl:grid-cols-5 gap-6">

        {/* Revenue vs Purchase — area chart */}
        <div className="xl:col-span-3 bg-card border border-border rounded-2xl p-6">
          <div className="flex items-start justify-between mb-5">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Revenue vs Purchase</p>
              <p className="text-sm font-medium mt-0.5">This year by month, before GST (revenue less credit notes)</p>
            </div>
            <div className="flex items-center gap-5 text-[11px] text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full" style={{ background: INDIGO }} />
                Revenue
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full" style={{ background: TEAL }} />
                Purchase
              </span>
            </div>
          </div>
          {!money ? (
            <div className="flex flex-col items-center justify-center h-52 gap-3">
              <TrendingUp className="h-9 w-9 text-muted-foreground/20" />
              <p className="text-sm text-muted-foreground">
                {loading ? "Loading…" : dashQ.isError ? "Couldn't load revenue and purchases." : "You don't have access to reports."}
              </p>
            </div>
          ) : trendData.every((r) => r.revenue === 0 && r.purchase === 0) ? (
            <div className="flex flex-col items-center justify-center h-52 gap-3">
              <TrendingUp className="h-9 w-9 text-muted-foreground/20" />
              <div className="text-center">
                <p className="text-sm text-muted-foreground">No transactions yet</p>
                <p className="text-xs text-muted-foreground/60 mt-0.5">
                  Revenue and purchase history will appear here
                </p>
              </div>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={trendData} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gradRev" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%"  stopColor={INDIGO} stopOpacity={0.14} />
                    <stop offset="95%" stopColor={INDIGO} stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gradPur" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%"  stopColor={TEAL} stopOpacity={0.14} />
                    <stop offset="95%" stopColor={TEAL} stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.5)" vertical={false} />
                <XAxis dataKey="month" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                <YAxis
                  tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false}
                  tickFormatter={(v) =>
                    v >= 100000 ? `₹${(v / 100000).toFixed(0)}L`
                    : v >= 1000  ? `₹${(v / 1000).toFixed(0)}k`
                    : `₹${v}`
                  }
                />
                <Tooltip content={<ChartTooltip />} />
                <Area type="monotone" dataKey="revenue" name="Revenue" stroke={INDIGO} strokeWidth={2}
                  fill="url(#gradRev)" dot={false} activeDot={{ r: 4, strokeWidth: 0, fill: INDIGO }} />
                <Area type="monotone" dataKey="purchase" name="Purchase" stroke={TEAL} strokeWidth={2}
                  fill="url(#gradPur)" dot={false} activeDot={{ r: 4, strokeWidth: 0, fill: TEAL }} />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </div>

        {/* Live production lots */}
        <div className="xl:col-span-2 bg-card border border-border rounded-2xl p-6">
          <div className="flex items-center justify-between mb-5">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Production</p>
              <p className="text-sm font-medium mt-0.5">Recent lots</p>
            </div>
            <Link href="/production/lots" className="text-xs text-primary hover:underline font-medium">
              View all
            </Link>
          </div>

          {loading ? (
            <div className="space-y-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="flex items-center gap-3">
                  <Skeleton className="w-8 h-8 rounded-xl flex-shrink-0" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-3 w-28" />
                    <Skeleton className="h-2.5 w-16" />
                  </div>
                  <Skeleton className="h-5 w-20 rounded-full" />
                </div>
              ))}
            </div>
          ) : !prod ? (
            <p className="text-sm text-muted-foreground py-10 text-center">
              {dashQ.isError ? "Couldn't load the lots." : "You don't have access to production."}
            </p>
          ) : recentLots.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-52 gap-3 text-center">
              <Factory className="h-10 w-10 text-muted-foreground/20" />
              <div>
                <p className="text-sm font-medium">No lots yet</p>
                <p className="text-xs text-muted-foreground mt-1">
                  Create a lot to start your first manufacturing run
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-0.5">
              {recentLots.map((lot) => (
                <Link
                  key={lot.id}
                  href={`/production/lots/${lot.id}`}
                  className="flex items-center gap-3 p-2.5 rounded-xl hover:bg-muted/50 transition-colors group"
                >
                  <div
                    className="w-8 h-8 rounded-xl flex items-center justify-center flex-shrink-0"
                    style={{ background: `${STATUS_COLOR[lot.status] ?? INDIGO}14` }}
                  >
                    <Factory
                      className="h-3.5 w-3.5"
                      style={{ color: STATUS_COLOR[lot.status] ?? INDIGO }}
                    />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-semibold truncate">{lot.lot_number}</p>
                    <p className="text-[11px] text-muted-foreground tabular-nums truncate">
                      {Number(lot.planned_qty ?? 0).toLocaleString("en-IN")} pcs
                      {lot.style_name ? ` · ${lot.style_name}` : ""}
                    </p>
                  </div>
                  <StatusBadge status={lot.status} />
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ── Row 3: Top Customers + Sales mix ────────────────── */}
      <div className="grid grid-cols-1 xl:grid-cols-5 gap-6">

        {/* Top Customers bar */}
        <div className="xl:col-span-3 bg-card border border-border rounded-2xl p-6">
          <div className="flex items-start justify-between mb-5">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Top Customers</p>
              <p className="text-sm font-medium mt-0.5">Revenue & outstanding — year to date</p>
            </div>
            <div className="flex items-center gap-5 text-[11px] text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full" style={{ background: INDIGO }} />
                Revenue
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full" style={{ background: LAVENDER }} />
                Outstanding
              </span>
            </div>
          </div>
          {(ready && !canReports) || salesQ.isError ? (
            <p className="text-sm text-muted-foreground h-52 flex items-center justify-center gap-2">
              {salesQ.isError ? <>Couldn&apos;t load sales. <button className="underline" onClick={() => salesQ.refetch()}>Try again</button></> : "You don't have access to reports."}
            </p>
          ) : topCustomers.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-52 gap-3">
              <Wallet className="h-9 w-9 text-muted-foreground/20" />
              <div className="text-center">
                <p className="text-sm text-muted-foreground">No sales data yet</p>
                <p className="text-xs text-muted-foreground/60 mt-0.5">
                  Customer revenue will appear here once orders are invoiced
                </p>
              </div>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={topCustomers} margin={{ top: 4, right: 4, left: 0, bottom: 0 }} barGap={4}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(228 18% 88% / 0.5)" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false} />
                <YAxis
                  tick={{ fontSize: 11, fill: "#94A3B8" }} axisLine={false} tickLine={false}
                  tickFormatter={(v) =>
                    v >= 100000 ? `₹${(v / 100000).toFixed(0)}L`
                    : v >= 1000  ? `₹${(v / 1000).toFixed(0)}k`
                    : `₹${v}`
                  }
                />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="revenue" name="Revenue" fill={INDIGO} radius={[4, 4, 0, 0]} maxBarSize={28} />
                <Bar dataKey="outstanding" name="Outstanding" fill={LAVENDER} radius={[4, 4, 0, 0]} maxBarSize={28} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>

        {/* Sales mix donut */}
        <div className="xl:col-span-2 bg-card border border-border rounded-2xl p-6">
          <div className="mb-5">
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">Sales Mix</p>
            <p className="text-sm font-medium mt-0.5">By customer type — year to date</p>
          </div>
          {(ready && !canReports) || salesQ.isError ? (
            <p className="text-sm text-muted-foreground h-52 flex items-center justify-center">
              {salesQ.isError ? "Couldn't load sales." : "You don't have access to reports."}
            </p>
          ) : custDistData.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-52 gap-3">
              <TrendingUp className="h-9 w-9 text-muted-foreground/20" />
              <p className="text-sm text-muted-foreground">No data yet</p>
            </div>
          ) : (
            <>
              <ResponsiveContainer width="100%" height={160}>
                <PieChart>
                  <Pie
                    data={custDistData} cx="50%" cy="50%"
                    innerRadius={46} outerRadius={68}
                    paddingAngle={2} dataKey="value" strokeWidth={0}
                  >
                    {custDistData.map((entry) => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v) => [`₹${Number(v).toLocaleString("en-IN")}`, ""]} />
                </PieChart>
              </ResponsiveContainer>
              <div className="mt-3 space-y-2.5">
                {custDistData.map((s) => (
                  <div key={s.name} className="flex items-center gap-2.5 text-xs">
                    <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: s.color }} />
                    <span className="text-muted-foreground flex-1 capitalize">{s.name}</span>
                    <div className="text-right">
                      <p className="font-semibold tabular-nums">
                        {totalRevenue > 0 ? Math.round((s.value / totalRevenue) * 100) : 0}%
                      </p>
                      <p className="text-muted-foreground text-[10px] tabular-nums">{INR(s.value)}</p>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
