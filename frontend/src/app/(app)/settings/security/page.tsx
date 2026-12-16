"use client";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Key, Smartphone, CheckCircle, AlertCircle } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";

const INDIGO   = "#0049A7";

// ── Types ─────────────────────────────────────────────────────────────────────

type MeData = { totp_enabled: boolean; email: string };

// ── Change Password Section ───────────────────────────────────────────────────

function ChangePasswordSection() {
  const [form, setForm] = useState({ current: "", next: "", confirm: "" });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  function set(k: keyof typeof form, v: string) { setForm((f) => ({ ...f, [k]: v })); }

  const mutation = useMutation({
    mutationFn: () => api.post("/auth/change-password", {
      current_password: form.current,
      new_password: form.next,
    }),
    onSuccess: () => {
      setMsg({ ok: true, text: "Password changed. Other devices have been signed out." });
      setForm({ current: "", next: "", confirm: "" });
    },
    onError: (err: unknown) => {
      setMsg({ ok: false, text: parseApiError(err, "Failed to change password.") });
    },
  });

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    if (form.next !== form.confirm) { setMsg({ ok: false, text: "Passwords do not match." }); return; }
    if (form.next.length < 8) { setMsg({ ok: false, text: "Password must be at least 8 characters." }); return; }
    mutation.mutate();
  }

  return (
    <div className="bg-card border border-border rounded-2xl p-6 space-y-4">
      <div className="flex items-center gap-2">
        <Key className="w-4 h-4 text-muted-foreground" />
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">CHANGE PASSWORD</p>
          <p className="text-sm font-medium mt-0.5">Update your login credentials</p>
        </div>
      </div>
      <form onSubmit={onSubmit} className="space-y-3 max-w-sm">
        {(["current", "next", "confirm"] as const).map((k) => (
          <div key={k} className="space-y-1">
            <label htmlFor={`sec-${k}`} className="text-xs font-medium text-muted-foreground">
              {k === "current" ? "Current password" : k === "next" ? "New password" : "Confirm new password"}
            </label>
            <input
              id={`sec-${k}`}
              type="password"
              maxLength={256}
              autoComplete={k === "current" ? "current-password" : "new-password"}
              value={form[k]}
              onChange={(e) => set(k, e.target.value)}
              required
              className="w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30"
            />
          </div>
        ))}
        {msg && (
          <div className={`flex items-start gap-2 text-xs rounded-xl px-3 py-2 ${msg.ok ? "bg-blue-50 dark:bg-blue-900/20 text-blue-700 dark:text-blue-400" : "bg-violet-50 dark:bg-violet-950/30 text-violet-600"}`}>
            {msg.ok ? <CheckCircle className="w-3 h-3 mt-0.5 shrink-0" /> : <AlertCircle className="w-3 h-3 mt-0.5 shrink-0" />}
            {msg.text}
          </div>
        )}
        <button
          type="submit"
          disabled={mutation.isPending}
          className="rounded-xl px-4 py-2 text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-60"
          style={{ background: INDIGO }}
        >
          {mutation.isPending ? "Saving…" : "Update Password"}
        </button>
      </form>
    </div>
  );
}

// ── 2FA Section ────────────────────────────────────────────────────────────────

function TwoFASection({ enabled }: { enabled: boolean }) {
  const qc = useQueryClient();
  const [step, setStep] = useState<"idle" | "confirm" | "setup" | "disable">("idle");
  const [setupData, setSetupData] = useState<{ secret: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const digits = (v: string) => v.replace(/\D/g, "").slice(0, 6);
  const reset = () => { setStep("idle"); setSetupData(null); setCode(""); setPassword(""); };

  // Adding an authenticator needs the password first, so only the account holder can do it.
  async function startSetup(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null); setBusy(true);
    try {
      const res = await api.post("/auth/2fa/setup", { password });
      setSetupData(res.data.data);
      setPassword("");
      setStep("setup");
    } catch (err) {
      setMsg({ ok: false, text: parseApiError(err, "Couldn't start 2FA setup.") });
    } finally { setBusy(false); }
  }

  async function enableTOTP(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null); setBusy(true);
    try {
      await api.post("/auth/2fa/enable", { code });
      setMsg({ ok: true, text: "2FA is on. Signing in will now ask for a code from your app." });
      reset();
      qc.invalidateQueries({ queryKey: ["me"] });
    } catch (err) {
      setMsg({ ok: false, text: parseApiError(err, "That code is wrong. Try the current one.") });
    } finally { setBusy(false); }
  }

  async function disableTOTP(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null); setBusy(true);
    try {
      await api.post("/auth/2fa/disable", { password, code });
      setMsg({ ok: true, text: "2FA is off." });
      reset();
      qc.invalidateQueries({ queryKey: ["me"] });
    } catch (err) {
      setMsg({ ok: false, text: parseApiError(err, "Couldn't turn 2FA off.") });
    } finally { setBusy(false); }
  }

  const statusColor = enabled ? "#0F78FF" : "#94A3B8";
  const field = "w-full border rounded-xl px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";
  const codeField = (id: string, label: string) => (
    <div className="space-y-1">
      <label htmlFor={id} className="text-xs font-medium">{label}</label>
      <input
        id={id} type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={6}
        value={code} onChange={(e) => setCode(digits(e.target.value))} placeholder="000000" required
        className={`${field} tracking-widest text-center`}
      />
    </div>
  );
  const passwordField = (id: string, label: string) => (
    <div className="space-y-1">
      <label htmlFor={id} className="text-xs font-medium">{label}</label>
      <input
        id={id} type="password" autoComplete="current-password" maxLength={256}
        value={password} onChange={(e) => setPassword(e.target.value)} required placeholder="••••••••" className={field}
      />
    </div>
  );
  const cancel = (
    <button type="button" onClick={() => { reset(); setMsg(null); }}
      className="border rounded-xl px-4 py-2 text-sm font-medium hover:bg-muted transition-colors">
      Cancel
    </button>
  );

  return (
    <div className="bg-card border border-border rounded-2xl p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Smartphone className="w-4 h-4 text-muted-foreground" />
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground">TWO-FACTOR AUTH</p>
            <p className="text-sm font-medium mt-0.5">Authenticator app (TOTP)</p>
          </div>
        </div>
        <span
          className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold whitespace-nowrap"
          style={{ background: `${statusColor}18`, color: statusColor }}
        >
          <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: statusColor }} />
          {enabled ? "Enabled" : "Disabled"}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">
        Use an authenticator app (Google Authenticator, Microsoft Authenticator, Authy) to add a second step when you sign in.
      </p>

      {msg && (
        <div role={msg.ok ? "status" : "alert"} className={`flex items-start gap-2 text-xs rounded-xl px-3 py-2 ${msg.ok ? "bg-blue-50 dark:bg-blue-900/20 text-blue-700 dark:text-blue-400" : "bg-violet-50 dark:bg-violet-950/30 text-violet-600"}`}>
          {msg.ok ? <CheckCircle className="w-3 h-3 mt-0.5 shrink-0" /> : <AlertCircle className="w-3 h-3 mt-0.5 shrink-0" />}
          {msg.text}
        </div>
      )}

      {step === "idle" && (
        <div>
          {!enabled ? (
            <button
              onClick={() => { setStep("confirm"); setMsg(null); }}
              className="rounded-xl px-4 py-2 text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95"
              style={{ background: INDIGO }}
            >
              Set up 2FA
            </button>
          ) : (
            <button
              onClick={() => { setStep("disable"); setMsg(null); }}
              className="border border-violet-300 text-violet-600 rounded-xl px-4 py-2 text-sm font-medium hover:bg-violet-50 dark:hover:bg-violet-950/30 transition-colors"
            >
              Disable 2FA
            </button>
          )}
        </div>
      )}

      {step === "confirm" && (
        <form onSubmit={startSetup} className="space-y-3 max-w-sm">
          {passwordField("tfa-setup-password", "Your password, to set up 2FA")}
          <div className="flex gap-2">
            <button type="submit" disabled={busy}
              className="rounded-xl px-4 py-2 text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-60"
              style={{ background: INDIGO }}>
              {busy ? "Checking…" : "Continue"}
            </button>
            {cancel}
          </div>
        </form>
      )}

      {step === "setup" && setupData && (
        <div className="space-y-4 max-w-sm">
          <div className="space-y-2">
            <p className="text-xs font-medium">1. Scan this QR code with your authenticator app</p>
            {/* Drawn on our server: the secret never goes to an outside service. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={setupData.qr} alt="QR code for your authenticator app" width={180} height={180} className="border rounded-xl bg-white" />
          </div>
          <div className="space-y-1">
            <p className="text-xs font-medium">Or enter the secret manually:</p>
            <code className="block bg-muted rounded-xl px-2 py-1 text-xs font-mono break-all">{setupData.secret}</code>
          </div>
          <form onSubmit={enableTOTP} className="space-y-3">
            {codeField("tfa-enable-code", "2. Enter the 6-digit code to confirm")}
            <div className="flex gap-2">
              <button type="submit" disabled={busy || code.length !== 6}
                className="rounded-xl px-4 py-2 text-sm font-semibold text-white transition-all hover:opacity-90 active:scale-95 disabled:opacity-60"
                style={{ background: INDIGO }}>
                Enable 2FA
              </button>
              {cancel}
            </div>
          </form>
        </div>
      )}

      {step === "disable" && (
        <form onSubmit={disableTOTP} className="space-y-3 max-w-sm">
          {passwordField("tfa-disable-password", "Your password")}
          {codeField("tfa-disable-code", "Current authenticator code")}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || code.length !== 6}
              className="bg-violet-600 text-white rounded-xl px-4 py-2 text-sm font-semibold hover:bg-violet-700 transition-colors disabled:opacity-60">
              Disable 2FA
            </button>
            {cancel}
          </div>
        </form>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function SecurityPage() {
  const { data, isLoading } = useQuery<MeData>({
    queryKey: ["me"],
    queryFn: async () => {
      const res = await api.get("/auth/me");
      return res.data.data as MeData;
    },
  });

  return (
    <div className="p-8 space-y-8 max-w-2xl mx-auto">
      {/* Page header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-muted-foreground mb-1">
            SETTINGS / SECURITY
          </p>
          <h1 className="text-2xl font-bold tracking-tight">Security</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Your password and two-factor sign-in.
          </p>
        </div>
      </div>

      {isLoading ? (
        <div className="text-sm text-muted-foreground">Loading…</div>
      ) : (
        <>
          <ChangePasswordSection />
          <TwoFASection enabled={data?.totp_enabled ?? false} />
        </>
      )}
    </div>
  );
}
