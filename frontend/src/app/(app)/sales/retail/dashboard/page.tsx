"use client";
import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import api from "@/lib/api";
import { DateRangeBar, defaultRange } from "@/components/retail/date-range";
import { rupees } from "@/lib/retail";

type Num = string | number;
interface Dash {
  from_date: string; to_date: string;
  kpis: Record<string, Num>;
  hourly: { hour: number; bills: number; sales: Num }[];
  daily: { day: string; bills: number; sales: Num; net_sales: Num; returns: Num; cash_collected: Num; credit_collected: Num }[];
  best_products: { product_id: string; product: string; net_qty: Num; net_sales: Num }[];
  categories: { category: string; qty: Num; sales: Num }[];
  top_customers: { customer_id: string; customer_name: string; customer_mobile: string; bills: number; spent: Num }[];
  salespeople: { salesperson: string; bills: number; sales: Num; average_bill: Num; discounts: Num }[];
  coupons: { code: string; uses: number; discount_given: Num }[];
}

const n = (v: Num | undefined) => Number(v ?? 0);
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;
const short = (v: number) => v >= 1e5 ? `₹${(v / 1e5).toFixed(1)}L` : v >= 1e3 ? `₹${(v / 1e3).toFixed(1)}k` : `₹${Math.round(v)}`;
const dayLabel = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-2xl border border-border bg-card p-4">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums">{value}</p>
      {sub && <p className="mt-0.5 text-[11px] text-muted-foreground">{sub}</p>}
    </div>
  );
}

function Panel({ title, children, action }: { title: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-border bg-card p-5 min-w-0">
      <div className="flex items-center justify-between mb-3"><p className="text-sm font-semibold">{title}</p>{action}</div>
      {children}
    </div>
  );
}

function ChartTip({ active, payload, label, kind }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string | number; kind: "day" | "hour" }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-background px-3 py-2 text-xs shadow-lg">
      <p className="font-semibold mb-1">{kind === "day" ? dayLabel(String(label)) : `${String(label).padStart(2, "0")}:00 – ${String(Number(label) + 1).padStart(2, "0")}:00`}</p>
      {payload.map((p) => (
        <p key={p.name} className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color }} />
          <span className="text-muted-foreground">{p.name}</span>
          <span className="ml-auto font-semibold tabular-nums">{p.name === "Bills" ? p.value : rupees(p.value, 0)}</span>
        </p>
      ))}
    </div>
  );
}

function RankTable({ rows, cols, empty }: { rows: Record<string, unknown>[]; cols: { key: string; label: string; money?: boolean; right?: boolean; link?: (r: Record<string, unknown>) => string }[]; empty: string }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <table className="w-full text-sm">
      <thead><tr className="text-left text-xs text-muted-foreground border-b border-border">
        {cols.map((c) => <th key={c.key} className={`py-1.5 pr-2 font-medium ${c.right || c.money ? "text-right" : ""}`}>{c.label}</th>)}
      </tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} className="border-b border-border last:border-0">
            {cols.map((c) => {
              const v = r[c.key];
              const text = c.money ? rupees(v as Num, 0)
                : typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) ? String(Number(v)) : String(v ?? "—");
              return (
                <td key={c.key} className={`py-1.5 pr-2 ${c.right || c.money ? "text-right tabular-nums" : ""}`}>
                  {c.link ? <Link className="hover:underline" href={c.link(r)}>{text}</Link> : text}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function RetailDashboardPage() {
  const [[from, to], setRange] = useState(defaultRange);
  const [showTable, setShowTable] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["retail-dashboard", from, to],
    queryFn: async () => (await api.get("/retail/dashboard", { params: { from_date: from, to_date: to } })).data.data as Dash,
  });
  const k = data?.kpis ?? {};
  const daily = (data?.daily ?? []).map((d) => ({
    day: d.day, Sales: n(d.net_sales), "Money received": n(d.cash_collected) + n(d.credit_collected), bills: d.bills,
  }));
  const hourly = (data?.hourly ?? []).filter((h, i, all) => {
    const firstBusy = all.findIndex((x) => x.bills > 0);
    const lastBusy = all.length - 1 - [...all].reverse().findIndex((x) => x.bills > 0);
    return firstBusy >= 0 && i >= Math.max(firstBusy - 1, 0) && i <= Math.min(lastBusy + 1, 23);
  }).map((h) => ({ hour: h.hour, Sales: n(h.sales), Bills: h.bills }));

  return (
    <div className="p-8 space-y-6 retail-viz">
      <style>{`
        .retail-viz { --series-1: #2a78d6; --series-2: #eb6834; --grid: hsl(var(--border)); }
        @media (prefers-color-scheme: dark) {
          :root:not([data-theme="light"]) .retail-viz { --series-1: #3987e5; --series-2: #d95926; }
        }
        :root[data-theme="dark"] .retail-viz, .dark .retail-viz { --series-1: #3987e5; --series-2: #d95926; }
      `}</style>
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">SALES / RETAIL</p>
          <h1 className="text-2xl font-bold tracking-tight">Retail Dashboard</h1>
          <p className="text-sm text-muted-foreground mt-1">Sales are bills made in the period; money received is counted separately, so a credit collection never adds to sales.</p>
        </div>
        <Link href="/sales/retail/reports" className="text-sm font-semibold hover:underline" style={{ color: "var(--series-1)" }}>All retail reports →</Link>
      </div>
      <DateRangeBar from={from} to={to} onChange={(f, t) => setRange([f, t])} />
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <Tile label="Net sales" value={rupees(k.net_sales, 0)} sub={`${rupees(k.gross_sales, 0)} sold · ${rupees(k.returned_value, 0)} returned`} />
            <Tile label="Cash sales" value={rupees(k.cash_sales, 0)} sub={plural(Number(k.cash_bills), "bill")} />
            <Tile label="Credit sales" value={rupees(k.credit_sales, 0)} sub={plural(Number(k.credit_bills), "bill")} />
            <Tile label="Bills" value={String(k.bills)} sub={`Average ${rupees(k.average_bill, 0)}`} />
            <Tile label="Items sold" value={String(n(k.products_sold))} sub="after returns" />
            <Tile label="Outstanding credit" value={rupees(k.outstanding, 0)} sub={`${plural(Number(k.open_bills), "open bill")} · today`} />
            <Tile label="Money received" value={rupees(k.collected, 0)} sub={`${rupees(k.cash_collected, 0)} at the counter · ${rupees(k.credit_collected, 0)} credit collected`} />
            <Tile label="Discounts given" value={rupees(k.total_discount, 0)} sub={n(k.mrp_value) ? `${(n(k.total_discount) * 100 / n(k.mrp_value)).toFixed(1)}% of sub total` : undefined} />
            <Tile label="Points redeemed" value={String(n(k.points_redeemed))} sub={`${n(k.points_earned)} earned`} />
            <Tile label="Refunds" value={rupees(k.refunds, 0)} sub={plural(Number(k.returns), "return")} />
          </div>

          <Panel title="Retail orders · today">
            <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
              <div><dt className="text-xs text-muted-foreground">Open orders</dt><dd className="font-semibold"><Link className="hover:underline" href="/sales/retail/orders">{n(k.open_orders)}</Link></dd></div>
              <div><dt className="text-xs text-muted-foreground">Still to pack</dt><dd className="font-semibold tabular-nums">{rupees(k.to_pack_value, 0)}</dd></div>
              <div><dt className="text-xs text-muted-foreground">Packed, not invoiced</dt><dd className="font-semibold"><Link className="hover:underline" href="/sales/retail/packing-lists">{plural(n(k.packed_not_invoiced), "packing list")}</Link></dd></div>
              <div><dt className="text-xs text-muted-foreground">Advances held</dt><dd className="font-semibold tabular-nums">{rupees(k.advances_held, 0)}</dd></div>
            </dl>
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Cash">
              <dl className="grid grid-cols-3 gap-3 text-sm">
                <div><dt className="text-xs text-muted-foreground">Bills</dt><dd className="font-semibold">{k.cash_bills}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Sales</dt><dd className="font-semibold tabular-nums">{rupees(k.cash_sales, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Received</dt><dd className="font-semibold tabular-nums">{rupees(k.cash_collected, 0)}</dd></div>
              </dl>
            </Panel>
            <Panel title="Credit">
              <dl className="grid grid-cols-4 gap-3 text-sm">
                <div><dt className="text-xs text-muted-foreground">Bills</dt><dd className="font-semibold">{k.credit_bills}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Sales</dt><dd className="font-semibold tabular-nums">{rupees(k.credit_sales, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Collected</dt><dd className="font-semibold tabular-nums">{rupees(k.credit_collected, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Still owed</dt><dd className="font-semibold tabular-nums"><Link className="hover:underline" href="/sales/retail/credit">{rupees(k.outstanding, 0)}</Link></dd></div>
              </dl>
            </Panel>
          </div>

          <Panel title="Daily sales and money received"
            action={<button onClick={() => setShowTable((v) => !v)} className="text-xs font-semibold text-muted-foreground hover:text-foreground">{showTable ? "Show chart" : "Show table"}</button>}>
            {showTable ? (
              <div className="max-h-80 overflow-y-auto">
                <table className="w-full text-sm">
                  <thead><tr className="text-left text-xs text-muted-foreground border-b border-border"><th className="py-1.5">Date</th><th className="py-1.5 text-right">Bills</th><th className="py-1.5 text-right">Sales</th><th className="py-1.5 text-right">Money received</th></tr></thead>
                  <tbody>{daily.map((d) => (
                    <tr key={d.day} className="border-b border-border last:border-0"><td className="py-1">{dayLabel(d.day)}</td><td className="py-1 text-right">{d.bills}</td>
                      <td className="py-1 text-right tabular-nums">{rupees(d.Sales, 0)}</td><td className="py-1 text-right tabular-nums">{rupees(d["Money received"], 0)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            ) : (
              <>
                <div className="flex gap-4 text-xs mb-2">
                  <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded" style={{ background: "var(--series-1)" }} /> Sales (after returns)</span>
                  <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded" style={{ background: "var(--series-2)" }} /> Money received</span>
                </div>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={daily} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="var(--grid)" strokeDasharray="0" vertical={false} />
                      <XAxis dataKey="day" tickFormatter={dayLabel} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} axisLine={false} tickLine={false} minTickGap={24} />
                      <YAxis tickFormatter={short} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} axisLine={false} tickLine={false} width={56} />
                      <Tooltip content={<ChartTip kind="day" />} cursor={{ stroke: "hsl(var(--muted-foreground))", strokeWidth: 1 }} />
                      <Line type="linear" dataKey="Sales" stroke="var(--series-1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                      <Line type="linear" dataKey="Money received" stroke="var(--series-2)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </>
            )}
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Sales by hour">
              {hourly.length === 0 ? <p className="text-sm text-muted-foreground">No bills in this period.</p> : (
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={hourly} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="var(--grid)" vertical={false} />
                      <XAxis dataKey="hour" tickFormatter={(h) => `${h}:00`} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} axisLine={false} tickLine={false} />
                      <YAxis tickFormatter={short} tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} axisLine={false} tickLine={false} width={56} />
                      <Tooltip content={<ChartTip kind="hour" />} cursor={{ fill: "hsl(var(--muted) / 0.5)" }} />
                      <Bar dataKey="Sales" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={28} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Panel>
            <Panel title="Discounts, points and birthdays">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
                <div><dt className="text-xs text-muted-foreground">Staff discounts</dt><dd className="font-semibold tabular-nums">{rupees(k.staff_discount, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Coupons ({k.coupon_bills} bills)</dt><dd className="font-semibold tabular-nums">{rupees(k.coupon_discount, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Paid with points</dt><dd className="font-semibold tabular-nums">{rupees(k.points_discount, 0)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Points earned / redeemed</dt><dd className="font-semibold tabular-nums">{n(k.points_earned)} / {n(k.points_redeemed)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Birthday coupons made</dt><dd className="font-semibold">{k.birthday_coupons_made}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Birthday coupons used</dt><dd className="font-semibold">{k.birthday_coupons_used}</dd></div>
              </dl>
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Best-selling products">
              <RankTable rows={data.best_products as unknown as Record<string, unknown>[]} empty="No sales in this period."
                cols={[{ key: "product", label: "Product" }, { key: "net_qty", label: "Qty", right: true }, { key: "net_sales", label: "Sales", money: true }]} />
            </Panel>
            <Panel title="Best-selling categories">
              <RankTable rows={data.categories as unknown as Record<string, unknown>[]} empty="No sales in this period."
                cols={[{ key: "category", label: "Category" }, { key: "qty", label: "Qty", right: true }, { key: "sales", label: "Sales", money: true }]} />
            </Panel>
            <Panel title="Top customers">
              <RankTable rows={data.top_customers as unknown as Record<string, unknown>[]} empty="No registered customers billed in this period."
                cols={[{ key: "customer_name", label: "Customer", link: (r) => `/sales/retail/customers/${r.customer_id}` }, { key: "bills", label: "Bills", right: true }, { key: "spent", label: "Spent", money: true }]} />
            </Panel>
            <Panel title="Salesperson performance">
              <RankTable rows={data.salespeople as unknown as Record<string, unknown>[]} empty="No bills in this period."
                cols={[{ key: "salesperson", label: "Salesperson" }, { key: "bills", label: "Bills", right: true }, { key: "sales", label: "Sales", money: true }, { key: "discounts", label: "Discounts", money: true }]} />
            </Panel>
            <Panel title="Coupon use">
              <RankTable rows={(data.coupons ?? []).filter((c) => c.uses > 0) as unknown as Record<string, unknown>[]} empty="No coupons used in this period."
                cols={[{ key: "code", label: "Coupon" }, { key: "uses", label: "Uses", right: true }, { key: "discount_given", label: "Discount", money: true }]} />
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
