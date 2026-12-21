import Link from "next/link";
import { Fragment } from "react";
import { FileText, ShoppingCart, Truck, Receipt, ChevronRight, Users, FileMinus, Tag } from "lucide-react";

const INDIGO   = "#0049A7";
const LAVENDER = "#0F78FF";
const BLUE     = "#0049A7";
const TEAL     = "#8174F5";

// Every B2B page in the Sales menu. Retail has its own pages under Sales → Retail.
const CARDS = [
  {
    href: "/sales/customers",
    icon: Users,
    title: "Customers",
    description: "B2B customers with their GST details, credit terms and price list",
    accent: TEAL,
  },
  {
    href: "/sales/quotations",
    icon: FileText,
    title: "Quotations",
    description: "Create and manage price quotations for customers",
    accent: LAVENDER,
  },
  {
    href: "/sales/orders",
    icon: ShoppingCart,
    title: "Order Forms",
    description: "Buyers' orders booked by their PO number — track packing and billing",
    accent: BLUE,
  },
  {
    href: "/sales/deliveries",
    icon: Truck,
    title: "Packing Lists",
    description: "Pack what is ready from open order forms, print and send",
    accent: TEAL,
  },
  {
    href: "/sales/invoices",
    icon: Receipt,
    title: "Invoices",
    description: "Generate GST invoices and track outstanding payments",
    accent: INDIGO,
  },
  {
    href: "/sales/returns",
    icon: FileMinus,
    title: "Returns",
    description: "Goods customers send back against a challan — put back into stock or written off",
    accent: LAVENDER,
  },
  {
    href: "/sales/price-lists",
    icon: Tag,
    title: "Price Lists",
    description: "Catalogue and customer-specific prices used on quotations and orders",
    accent: BLUE,
  },
];

const WORKFLOW = [
  { label: "Quotation", color: LAVENDER },
  { label: "Sales Order", color: BLUE },
  { label: "Delivery", color: TEAL },
  { label: "Invoice", color: INDIGO },
  { label: "Return (if any)", color: LAVENDER },
];

export default function SalesPage() {
  return (
    <div className="p-8 space-y-8">
      {/* Page header */}
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
          Module
        </p>
        <h1 className="text-2xl font-bold tracking-tight">Sales</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Manage the full sales cycle from quotation through to invoicing
        </p>
      </div>

      {/* Workflow strip */}
      <div className="bg-card border border-border rounded-2xl px-6 py-4">
        <div className="flex items-center gap-2 flex-wrap text-xs font-medium text-muted-foreground">
          {WORKFLOW.map((step, i) => (
            <Fragment key={step.label}>
              <span
                className="px-2.5 py-1 rounded-full font-semibold text-[11px]"
                style={{ background: `${step.color}14`, color: step.color }}
              >
                {step.label}
              </span>
              {i < WORKFLOW.length - 1 && (
                <ChevronRight className="h-3 w-3" />
              )}
            </Fragment>
          ))}
        </div>
      </div>

      {/* Nav cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {CARDS.map(({ href, icon: Icon, title, description, accent }) => (
          <Link
            key={href}
            href={href}
            className="group flex flex-col gap-4 bg-card border border-border rounded-2xl p-6 hover:border-primary/30 hover:shadow-lg transition-all duration-200"
          >
            <div className="flex items-center justify-between">
              <div
                className="w-10 h-10 rounded-xl flex items-center justify-center"
                style={{ background: `${accent}14`, border: `1.5px solid ${accent}28` }}
              >
                <Icon className="h-5 w-5" style={{ color: accent }} />
              </div>
              <ChevronRight className="h-4 w-4 text-muted-foreground/40 group-hover:text-primary transition-colors" />
            </div>
            <div>
              <p className="font-semibold">{title}</p>
              <p className="text-sm text-muted-foreground mt-0.5">{description}</p>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
