"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Building2, LogOut, ShieldCheck, UserCog } from "lucide-react";
import platformApi, { PLATFORM_TOKEN_KEY } from "@/lib/platform-api";

// The Platform Owner's area: its own top bar, no company sidebar, and its own
// session (separate from any company login in the same browser).
export default function PlatformLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() ?? "";
  const [hasToken, setHasToken] = useState(false);

  useEffect(() => {
    if (!localStorage.getItem(PLATFORM_TOKEN_KEY)) router.replace("/platform/login");
    else setHasToken(true);
  }, [router]);

  const { data: me } = useQuery({
    queryKey: ["platform-me"],
    queryFn: async () => (await platformApi.get("/auth/me")).data.data as { email: string; full_name: string | null },
    enabled: hasToken,
  });

  async function logout() {
    try {
      await platformApi.post("/auth/logout");
    } catch {
      /* already signed out */
    }
    localStorage.removeItem(PLATFORM_TOKEN_KEY);
    router.replace("/platform/login");
  }

  const nav = [
    { href: "/platform/companies", label: "Companies", icon: Building2 },
    { href: "/platform/account", label: "Account", icon: UserCog },
  ];

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b bg-card">
        <div className="max-w-6xl mx-auto px-6 h-14 flex items-center gap-6">
          <div className="flex items-center gap-2 font-semibold">
            <ShieldCheck className="w-5 h-5 text-primary" />
            Platform Admin
          </div>
          <nav className="flex items-center gap-1">
            {nav.map(({ href, label, icon: Icon }) => (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm ${
                  pathname.startsWith(href) ? "bg-primary/10 text-primary font-medium" : "text-muted-foreground hover:bg-muted"
                }`}
              >
                <Icon className="w-4 h-4" />
                {label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="text-muted-foreground">{me?.email}</span>
            <button onClick={logout} className="flex items-center gap-1.5 px-3 py-1.5 rounded-md border hover:bg-muted">
              <LogOut className="w-4 h-4" />
              Log out
            </button>
          </div>
        </div>
      </header>
      <main className="max-w-6xl mx-auto px-6 py-6">{me ? children : null}</main>
    </div>
  );
}
