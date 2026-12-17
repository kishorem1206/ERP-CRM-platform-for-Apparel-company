"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle, AlertCircle, KeyRound, ShieldCheck } from "lucide-react";
import platformApi, { platformError } from "@/lib/platform-api";
import { inputClass } from "../companies/shared";

type Msg = { ok: boolean; text: string } | null;

function Message({ msg }: { msg: Msg }) {
  if (!msg) return null;
  return (
    <p role={msg.ok ? "status" : "alert"}
      className={`flex items-start gap-2 text-sm rounded-md px-3 py-2 ${msg.ok ? "bg-blue-50 text-blue-700" : "bg-violet-50 text-violet-700"}`}>
      {msg.ok ? <CheckCircle className="w-4 h-4 mt-0.5 shrink-0" /> : <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />}
      {msg.text}
    </p>
  );
}

// The Platform Owner's own password.
function PasswordSection() {
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    if (f.next.length < 12) return setMsg({ ok: false, text: "The new password must be at least 12 characters." });
    if (f.next !== f.confirm) return setMsg({ ok: false, text: "The new passwords don't match." });
    setBusy(true);
    try {
      const res = await platformApi.post("/auth/change-password", { current_password: f.current, new_password: f.next });
      setMsg({ ok: true, text: res.data?.message ?? "Password changed." });
      setF({ current: "", next: "", confirm: "" });
    } catch (err) {
      setMsg({ ok: false, text: platformError(err, "Could not change the password.") });
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof typeof f, label: string, auto: string) => (
    <div className="space-y-1">
      <label htmlFor={`pa-${key}`} className="text-sm font-medium">{label}</label>
      <input id={`pa-${key}`} type="password" autoComplete={auto} maxLength={256} required value={f[key]}
        onChange={(e) => setF((p) => ({ ...p, [key]: e.target.value }))} className={inputClass} />
    </div>
  );

  return (
    <section className="bg-card border rounded-xl p-6 space-y-4">
      <div className="flex items-center gap-2">
        <KeyRound className="w-5 h-5 text-primary" />
        <h2 className="font-medium">Password</h2>
      </div>
      <form onSubmit={submit} className="space-y-3">
        {field("current", "Current password", "current-password")}
        {field("next", "New password (at least 12 characters)", "new-password")}
        {field("confirm", "Confirm new password", "new-password")}
        <Message msg={msg} />
        <button type="submit" disabled={busy}
          className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60">
          {busy ? "Saving…" : "Change password"}
        </button>
      </form>
    </section>
  );
}

// Two-factor sign-in (recommended: this account can create and suspend every company).
function TwoFactorSection() {
  const queryClient = useQueryClient();
  const { data: me } = useQuery({
    queryKey: ["platform-me"],
    queryFn: async () => (await platformApi.get("/auth/me")).data.data as { email: string; totp_enabled: boolean },
  });
  const [step, setStep] = useState<"idle" | "confirm" | "setup" | "disable">("idle");
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);
  const reset = () => { setStep("idle"); setSetup(null); setCode(""); setPassword(""); };

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      queryClient.invalidateQueries({ queryKey: ["platform-me"] });
    } catch (err) {
      setMsg({ ok: false, text: platformError(err) });
    } finally {
      setBusy(false);
    }
  }

  const passwordField = (id: string, label: string) => (
    <div className="space-y-1">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      <input id={id} type="password" autoComplete="current-password" maxLength={256} value={password}
        onChange={(e) => setPassword(e.target.value)} className={inputClass} />
    </div>
  );
  const codeField = (id: string, label: string) => (
    <div className="space-y-1">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      <input id={id} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
        inputMode="numeric" autoComplete="one-time-code" placeholder="000000" className={`${inputClass} tracking-widest text-center`} />
    </div>
  );

  return (
    <section className="bg-card border rounded-xl p-6 space-y-4">
      <div className="flex items-center gap-2">
        <ShieldCheck className="w-5 h-5 text-primary" />
        <h2 className="font-medium">Two-factor sign-in</h2>
        <span className="ml-auto text-sm text-muted-foreground">{me?.totp_enabled ? "On" : "Off"}</span>
      </div>
      <Message msg={msg} />

      {step === "idle" && (me?.totp_enabled ? (
        <button onClick={() => { setStep("disable"); setMsg(null); }} className="px-3 py-2 rounded-md border text-sm">Turn off</button>
      ) : (
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">Recommended: this account can create and suspend every company.</p>
          <button onClick={() => { setStep("confirm"); setMsg(null); }}
            className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium">Set up</button>
        </div>
      ))}

      {step === "confirm" && (
        <form className="space-y-2" onSubmit={(e) => {
          e.preventDefault();
          run(async () => { setSetup((await platformApi.post("/auth/2fa/setup", { password })).data.data); setPassword(""); setStep("setup"); });
        }}>
          {passwordField("pa-2fa-setup-password", "Your password, to set up 2FA")}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || !password} className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60">
              {busy ? "Checking…" : "Continue"}
            </button>
            <button type="button" onClick={reset} className="px-3 py-2 rounded-md border text-sm">Cancel</button>
          </div>
        </form>
      )}

      {step === "setup" && setup && (
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await platformApi.post("/auth/2fa/enable", { code });
            reset();
            setMsg({ ok: true, text: "2FA is on. Signing in will now ask for a code from your app." });
          });
        }}>
          <p className="text-sm">Scan this with your authenticator app, then enter the 6-digit code it shows.</p>
          {/* Drawn on our server: the secret never goes to an outside service. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={setup.qr} alt="QR code for your authenticator app" width={180} height={180} className="border rounded-md bg-white" />
          <p className="text-xs text-muted-foreground">Or enter this key by hand:</p>
          <code className="block px-3 py-2 rounded-md bg-muted font-mono text-sm break-all">{setup.secret}</code>
          {codeField("pa-2fa-enable-code", "6-digit code")}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || code.length !== 6} className="px-3 py-2 rounded-md bg-primary text-primary-foreground text-sm font-medium disabled:opacity-60">
              Turn on
            </button>
            <button type="button" onClick={reset} className="px-3 py-2 rounded-md border text-sm">Cancel</button>
          </div>
        </form>
      )}

      {step === "disable" && (
        <form className="space-y-2" onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await platformApi.post("/auth/2fa/disable", { password, code });
            reset();
            setMsg({ ok: true, text: "2FA is off." });
          });
        }}>
          {passwordField("pa-2fa-off-password", "Your password")}
          {codeField("pa-2fa-off-code", "Current authenticator code")}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || !password || code.length !== 6} className="px-3 py-2 rounded-md border text-sm disabled:opacity-60">
              Turn off
            </button>
            <button type="button" onClick={reset} className="px-3 py-2 rounded-md border text-sm">Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}

export default function PlatformAccountPage() {
  return (
    <div className="max-w-lg space-y-4">
      <h1 className="text-xl font-semibold">Account</h1>
      <PasswordSection />
      <TwoFactorSection />
    </div>
  );
}
