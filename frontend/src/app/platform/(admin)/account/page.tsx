"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import platformApi, { platformError } from "@/lib/platform-api";
import { inputClass } from "../companies/shared";

// Two-factor sign-in for the Platform Owner (recommended: this account can
// create and suspend every company).
export default function PlatformAccountPage() {
  const queryClient = useQueryClient();
  const { data: me } = useQuery({
    queryKey: ["platform-me"],
    queryFn: async () => (await platformApi.get("/auth/me")).data.data as { email: string; totp_enabled: boolean },
  });
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setMessage(null);
    try {
      await fn();
      queryClient.invalidateQueries({ queryKey: ["platform-me"] });
    } catch (err) {
      setMessage(platformError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-lg space-y-4">
      <h1 className="text-xl font-semibold">Account</h1>
      <section className="bg-card border rounded-xl p-6 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-primary" />
          <h2 className="font-medium">Two-factor sign-in</h2>
          <span className="ml-auto text-sm text-muted-foreground">{me?.totp_enabled ? "On" : "Off"}</span>
        </div>

        {me?.totp_enabled ? (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">Enter your password to turn it off.</p>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputClass} />
            <button
              disabled={busy || !password}
              onClick={() => run(async () => { await platformApi.post("/auth/2fa/disable", { password }); setPassword(""); })}
              className="px-3 py-2 rounded-md border text-sm disabled:opacity-60"
            >
              Turn off
            </button>
          </div>
        ) : setup ? (
          <div className="space-y-2">
            <p className="text-sm">Add this key to your authenticator app, then enter the 6-digit code it shows.</p>
            <code className="block px-3 py-2 rounded-md bg-muted font-mono text-sm break-all">{setup.secret}</code>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              inputMode="numeric"
              placeholder="000000"
              className={`${inputClass} tracking-widest text-center`}
            />
            <button
              disabled={busy || code.length !== 6}
              onClick={() => run(async () => { await platformApi.post("/auth/2fa/enable", { code }); setSetup(null); setCode(""); })}
              className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60"
            >
              Turn on
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              Recommended: this account can create and suspend every company.
            </p>
            <button
              disabled={busy}
              onClick={() => run(async () => { setSetup((await platformApi.post("/auth/2fa/setup")).data.data); })}
              className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60"
            >
              Set up
            </button>
          </div>
        )}
        {message && <p className="text-sm text-violet-600">{message}</p>}
      </section>
    </div>
  );
}
