import {
  LayoutDashboard, Users, ShoppingCart, Package, Factory,
  BarChart3, Settings, Bot, Wallet, ShoppingBag, Scissors, Shield,
  FileText, Truck, Receipt, Building2, ClipboardList, PackageCheck,
  Layers, BarChart2, ArrowLeftRight,
  Warehouse, CreditCard, Calculator, FileMinus, FilePlus,
  TrendingUp, Ruler, PackageOpen, CheckSquare, Database, User,
  Target, ListChecks, MessageCircle, Mail, Star, ListTodo, Tag, Zap, Flame, Droplets, Factory as FactoryIcon, FileBarChart, Boxes,
} from "lucide-react";
import type { ComponentType } from "react";

export interface ModuleNavItem {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  group?: string;
  /** Permission(s) needed to see this item; omitted = anyone who sees the module. */
  permission?: string | string[];
}

export interface ModuleNavEntry {
  key: string;
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  items: ModuleNavItem[];
  /** Permission(s) needed to see this module. Omitted = visible to every signed-in user. */
  permission?: string | string[];
  /** Needed for this module's "/new" pages. */
  createPermission?: string;
  /** Needed for this module's "/edit" pages. */
  editPermission?: string;
}

export const MODULE_NAV: ModuleNavEntry[] = [
  {
    key: "dashboard", label: "Dashboard", href: "/dashboard", icon: LayoutDashboard,
    items: [{ label: "Overview", href: "/dashboard", icon: LayoutDashboard }],
  },
  {
    key: "crm", label: "CRM", href: "/crm", icon: Users,
    permission: "crm.view",
    createPermission: "crm.create",
    editPermission: "crm.edit",
    items: [
      { label: "My Work", href: "/crm/my-work", icon: Flame, group: "Overview" },
      { label: "Dashboard", href: "/crm/dashboard", icon: LayoutDashboard, group: "Overview" },
      { label: "Tasks", href: "/crm/tasks", icon: ListTodo, group: "Overview" },
      { label: "Reports", href: "/crm/reports", icon: BarChart3, group: "Overview" },
      { label: "Leads", href: "/crm/leads", icon: Target, group: "Pipeline" },
      { label: "Customers", href: "/crm/customers", icon: Users, group: "Contacts" },
      { label: "Persons", href: "/crm/persons", icon: User, group: "Contacts" },
      { label: "Organizations", href: "/crm/organizations", icon: Building2, group: "Contacts" },
      { label: "Activities", href: "/crm/activities", icon: ListChecks, group: "Activity" },
      { label: "WhatsApp", href: "/crm/whatsapp", icon: MessageCircle, group: "Activity" },
      { label: "Automation", href: "/crm/whatsapp-automation", icon: Zap, group: "Activity" },
      { label: "Emails", href: "/crm/email", icon: Mail, group: "Activity" },
      { label: "Ad Spend", href: "/crm/ad-spend", icon: Wallet, group: "Marketing" },
      { label: "Settings", href: "/crm/settings", icon: Settings, group: "Settings" },
    ],
  },
  {
    key: "sales", label: "Sales", href: "/sales", icon: ShoppingCart,
    permission: ["sales.view", "retail.view"],
    createPermission: "sales.create",
    editPermission: "sales.edit",
    items: [
      { label: "Customers", href: "/sales/customers", icon: Users, group: "B2B", permission: "sales.view" },
      { label: "Quotations", href: "/sales/quotations", icon: FileText, group: "B2B", permission: "sales.view" },
      { label: "Order Forms", href: "/sales/orders", icon: ShoppingCart, group: "B2B", permission: "sales.view" },
      { label: "Proformas", href: "/sales/proformas", icon: FilePlus, group: "B2B", permission: "sales.view" },
      { label: "Packing Lists", href: "/sales/deliveries", icon: Truck, group: "B2B", permission: "sales.view" },
      { label: "Returns", href: "/sales/returns", icon: FileMinus, group: "B2B", permission: "sales.view" },
      { label: "Invoices", href: "/sales/invoices", icon: Receipt, group: "B2B", permission: "sales.view" },
      { label: "Price Lists", href: "/sales/price-lists", icon: Tag, group: "B2B", permission: "sales.view" },
      { label: "Retail Dashboard", href: "/sales/retail/dashboard", icon: LayoutDashboard, group: "Retail", permission: "retail.view" },
      { label: "Retail Billing", href: "/sales/retail/bill", icon: Calculator, group: "Retail", permission: "retail.create" },
      { label: "Retail Bills", href: "/sales/retail/invoices", icon: Receipt, group: "Retail", permission: "retail.view" },
      { label: "Retail Estimates", href: "/sales/retail/estimates", icon: FileText, group: "Retail", permission: "retail.view" },
      { label: "Retail Orders", href: "/sales/retail/orders", icon: ClipboardList, group: "Retail", permission: "retail.view" },
      { label: "Retail Packing Lists", href: "/sales/retail/packing-lists", icon: PackageCheck, group: "Retail", permission: "retail.view" },
      { label: "Retail Customers", href: "/sales/retail/customers", icon: User, group: "Retail", permission: "retail.view" },
      { label: "Credit Register", href: "/sales/retail/credit", icon: CreditCard, group: "Retail", permission: "retail.view" },
      { label: "Retail Returns", href: "/sales/retail/returns", icon: FileMinus, group: "Retail", permission: "retail.view" },
      { label: "Coupons", href: "/sales/retail/coupons", icon: Tag, group: "Retail", permission: "retail.view" },
      { label: "Loyalty", href: "/sales/retail/loyalty", icon: Star, group: "Retail", permission: "retail.view" },
      { label: "Birthdays", href: "/sales/retail/birthdays", icon: Zap, group: "Retail", permission: "retail.view" },
      { label: "Retail Reports", href: "/sales/retail/reports", icon: BarChart3, group: "Retail", permission: "retail.view" },
      { label: "Retail Settings", href: "/sales/retail/settings", icon: Settings, group: "Retail", permission: "retail.manage" },
    ],
  },
  {
    key: "purchase", label: "Purchasing", href: "/purchase", icon: ShoppingBag,
    permission: "purchase.view",
    createPermission: "purchase.create",
    editPermission: "purchase.edit",
    items: [
      { label: "Vendors", href: "/purchase/vendors", icon: Building2 },
      { label: "Purchase Orders", href: "/purchase/orders", icon: ClipboardList },
      { label: "Goods Receipt", href: "/purchase/grn", icon: PackageCheck },
    ],
  },
  {
    key: "inventory", label: "Inventory", href: "/inventory", icon: Package,
    permission: "inventory.view",
    createPermission: "inventory.create",
    items: [
      { label: "Material Lots", href: "/inventory/lots", icon: Layers },
      { label: "Stock Balance", href: "/inventory/balance", icon: BarChart2 },
      { label: "Fabric Stock", href: "/inventory/fabric-stock", icon: Boxes },
      { label: "Stock Movement", href: "/inventory/stock-movement", icon: ArrowLeftRight },
      { label: "Fabric Dyeing", href: "/inventory/dyeing", icon: Droplets },
      { label: "Products", href: "/inventory/products", icon: Package },
      { label: "Transaction Log", href: "/inventory/transactions", icon: Warehouse },
      { label: "Fabric Reports", href: "/inventory/fabric-reports", icon: FileBarChart },
    ],
  },
  {
    key: "production", label: "Production", href: "/production", icon: Scissors,
    permission: "production.view",
    createPermission: "production.create",
    editPermission: "production.edit",
    items: [
      { label: "Dashboard", href: "/production/dashboard", icon: BarChart3 },
      { label: "Styles", href: "/production/styles", icon: Ruler },
      { label: "Size Charts", href: "/production/size-charts", icon: Layers },
      { label: "Yarn to Fabric", href: "/production/fabric-production", icon: FactoryIcon },
      { label: "Production Lots", href: "/production/lots", icon: Scissors },
      { label: "Material Issue Slips", href: "/production/mis", icon: PackageOpen },
      { label: "Production Output", href: "/production/outputs", icon: CheckSquare },
    ],
  },
  {
    key: "finance", label: "Money", href: "/finance", icon: Wallet,
    permission: "finance.view",
    items: [
      { label: "Money", href: "/finance", icon: Wallet },
      { label: "GST Register", href: "/finance/gst", icon: Calculator },
    ],
  },
  {
    key: "reports", label: "Reports", href: "/reports", icon: BarChart3,
    permission: "reports.view",
    items: [
      { label: "Sales Summary", href: "/reports/sales", icon: TrendingUp },
      { label: "Purchase Summary", href: "/reports/purchases", icon: ShoppingBag },
      { label: "Production Efficiency", href: "/reports/production", icon: Factory },
      { label: "GST Summary", href: "/reports/gst", icon: Calculator },
      { label: "Stock Ageing", href: "/reports/stock-ageing", icon: BarChart3 },
    ],
  },
  {
    key: "ai-assistant", label: "AI Assistant", href: "/ai-assistant", icon: Bot,
    items: [{ label: "Assistant", href: "/ai-assistant", icon: Bot }],
  },
  {
    key: "security", label: "Security", href: "/settings/security", icon: Shield,
    items: [{ label: "Security Settings", href: "/settings/security", icon: Shield }],
  },
  {
    key: "admin", label: "Admin", href: "/admin", icon: Settings,
    // Each item only for users who can open it; the menu shows for any of them.
    permission: ["admin.users", "admin.roles", "admin.settings", "master_data.view"],
    items: [
      { label: "Company Settings", href: "/admin/company", icon: Building2, permission: "admin.settings" },
      { label: "Master Data", href: "/admin/master-data", icon: Database, permission: "master_data.view" },
      { label: "User Management", href: "/admin/users", icon: Users, permission: "admin.users" },
      { label: "Roles & Permissions", href: "/admin/roles", icon: Shield, permission: "admin.roles" },
    ],
  },
];

export function findActiveModule(pathname: string): ModuleNavEntry {
  const sorted = [...MODULE_NAV].sort((a, b) => b.href.length - a.href.length);
  return sorted.find((m) => pathname === m.href || pathname.startsWith(m.href + "/")) ?? MODULE_NAV[0];
}

export { Star as SavedFilterIcon };

/**
 * Permission needed to open this exact path, for create and edit pages, which
 * have no module-level entry of their own. Undefined = no extra check.
 */
export function requiredPathPermission(pathname: string): string | string[] | undefined {
  // Any one of the movement permissions opens the page; it shows only the types allowed.
  if (/^\/inventory\/stock-movement$/.test(pathname)) return ["inventory.receive", "inventory.issue", "inventory.transfer", "inventory.adjust"];
  if (/^\/(crm|sales)\/customers\/new$/.test(pathname)) return "sales.create";
  const mod = findActiveModule(pathname);
  if (/\/new(\/|$)/.test(pathname)) return mod.createPermission;
  if (/\/edit(\/|$)/.test(pathname)) return mod.editPermission;
  return undefined;
}
