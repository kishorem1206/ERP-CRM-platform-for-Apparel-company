import Link from "next/link";
import { ComponentType, CSSProperties, Fragment } from "react";
import { BarChart3, CheckSquare, ChevronRight, Factory, Layers, PackageOpen, Ruler, Scissors } from "lucide-react";

const INDIGO = "#0049A7";
const TEAL   = "#8174F5";
const VIOLET = "#0F78FF";

type Card = { href: string; icon: ComponentType<{ className?: string; style?: CSSProperties }>; title: string; description: string; accent: string };

// Every page in the Production menu, grouped as the work flows.
const SETUP: Card[] = [
  { href: "/production/styles", icon: Ruler, title: "Styles", description: "Garment styles with their BOM and process route: the template a lot is made from", accent: VIOLET },
  { href: "/production/size-charts", icon: Layers, title: "Size Charts", description: "Size sets and measurements that styles and lots use", accent: TEAL },
];
const MAKE: Card[] = [
  { href: "/production/fabric-production", icon: Factory, title: "Yarn to Fabric", description: "Knit yarn into fabric through its processes, costed per kg", accent: INDIGO },
  { href: "/production/lots", icon: Scissors, title: "Production Lots", description: "Create a lot from a style, issue its materials, run its stages and record its output", accent: VIOLET },
];
const RECORDS: Card[] = [
  { href: "/production/mis", icon: PackageOpen, title: "Material Issue Slips", description: "Every slip of material issued to a lot (issued from the lot page)", accent: TEAL },
  { href: "/production/outputs", icon: CheckSquare, title: "Production Output", description: "Finished goods each lot produced, by SKU (recorded from the lot page)", accent: INDIGO },
  { href: "/production/dashboard", icon: BarChart3, title: "Dashboard", description: "Pending quantities by size and colour, material shortages, rejections and cost variance across lots", accent: VIOLET },
];

// The order the work actually happens in, each step opening its page.
const WORKFLOW = [
  { label: "Style", href: "/production/styles" },
  { label: "Yarn to fabric", href: "/production/fabric-production" },
  { label: "Production lot", href: "/production/lots" },
  { label: "Material issue", href: "/production/mis" },
  { label: "Output", href: "/production/outputs" },
];

function NavCard({ href, icon: Icon, title, description, accent }: Card) {
  return (
    <Link href={href} className="group flex flex-col gap-4 bg-card border border-border rounded-2xl p-6 hover:border-primary/30 hover:shadow-lg transition-all duration-200">
      <div className="flex items-center justify-between">
        <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: `${accent}14`, border: `1.5px solid ${accent}28` }}>
          <Icon className="h-5 w-5" style={{ color: accent }} />
        </div>
        <ChevronRight className="h-4 w-4 text-muted-foreground/40 group-hover:text-primary transition-colors" />
      </div>
      <div>
        <p className="font-semibold">{title}</p>
        <p className="text-sm text-muted-foreground mt-0.5">{description}</p>
      </div>
    </Link>
  );
}

function Section({ eyebrow, title, cards }: { eyebrow: string; title: string; cards: Card[] }) {
  return (
    <div className="space-y-4">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">{eyebrow}</p>
        <p className="text-sm font-medium mt-0.5">{title}</p>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {cards.map((c) => <NavCard key={c.href} {...c} />)}
      </div>
    </div>
  );
}

export default function ProductionPage() {
  return (
    <div className="p-8 space-y-8">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">Module</p>
        <h1 className="text-2xl font-bold tracking-tight">Production</h1>
        <p className="text-sm text-muted-foreground mt-1">From style to finished goods: fabric, lots, material issues and output</p>
      </div>

      <div className="bg-card border border-border rounded-2xl px-6 py-4">
        <div className="flex items-center gap-2 flex-wrap text-xs font-medium text-muted-foreground">
          {WORKFLOW.map((step, i) => (
            <Fragment key={step.href}>
              <Link href={step.href} className="px-2.5 py-1 rounded-full font-semibold text-[11px] hover:underline" style={{ background: `${INDIGO}14`, color: INDIGO }}>
                {step.label}
              </Link>
              {i < WORKFLOW.length - 1 && <ChevronRight className="h-3 w-3" />}
            </Fragment>
          ))}
        </div>
      </div>

      <Section eyebrow="Set up" title="What to make" cards={SETUP} />
      <Section eyebrow="Make" title="Fabric and garment production" cards={MAKE} />
      <Section eyebrow="Records" title="What was issued and produced" cards={RECORDS} />
    </div>
  );
}
