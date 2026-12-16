"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ShieldCheck } from "lucide-react";
import platformApi, { PLATFORM_TOKEN_KEY, platformError } from "@/lib/platform-api";

const schema = z.object({
  email: z.string().email("Enter a valid email"),
  password: z.string().min(1, "Password is required"),
});
type FormData = z.infer<typeof schema>;

const input =
  "w-full border rounded-md px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";

export default function PlatformLoginPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [verifying, setVerifying] = useState(false);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<FormData>({
    resolver: zodResolver(schema),
  });

  // Already signed in (and the session still works): straight to Companies.
  useEffect(() => {
    if (!localStorage.getItem(PLATFORM_TOKEN_KEY)) return;
    platformApi.get("/auth/me").then(() => router.replace("/platform/companies")).catch(() => {});
  }, [router]);

  function signedIn(token: string) {
    localStorage.setItem(PLATFORM_TOKEN_KEY, token);
    router.replace("/platform/companies");
  }

  async function onSubmit(data: FormData) {
    setError(null);
    try {
      const res = await platformApi.post("/auth/login", data);
      const d = res.data?.data;
      if (d?.requires_2fa) setSessionId(d.session_id);
      else if (d?.access_token) signedIn(d.access_token);
    } catch (err) {
      setError(platformError(err, "Sign-in failed."));
    }
  }

  async function onVerify(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setVerifying(true);
    try {
      const res = await platformApi.post("/auth/login/verify-2fa", { session_id: sessionId, code });
      signedIn(res.data.data.access_token);
    } catch (err) {
      const msg = platformError(err, "Invalid code.");
      setError(msg);
      if (/session|too many/i.test(msg)) setSessionId(null);
    } finally {
      setVerifying(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center">
          <div className="mx-auto mb-3 w-10 h-10 rounded-xl flex items-center justify-center bg-primary/10 text-primary">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <h1 className="text-2xl font-semibold">Platform Admin</h1>
          <p className="text-sm text-muted-foreground mt-1">For the platform owner only</p>
        </div>

        {sessionId ? (
          <form onSubmit={onVerify} className="space-y-4 bg-card border rounded-xl p-6">
            <div className="space-y-1">
              <label htmlFor="pl-code" className="text-sm font-medium">Authentication code</label>
              <input
                id="pl-code"
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                inputMode="numeric"
                placeholder="000000"
                className={`${input} tracking-widest text-center text-lg`}
              />
            </div>
            {error && <p className="text-xs text-violet-500">{error}</p>}
            <button
              type="submit"
              disabled={verifying || code.length !== 6}
              className="w-full bg-primary text-primary-foreground rounded-md py-2 text-sm font-medium hover:bg-primary/90 disabled:opacity-60"
            >
              {verifying ? "Verifying…" : "Verify"}
            </button>
            <button
              type="button"
              onClick={() => { setSessionId(null); setCode(""); setError(null); }}
              className="w-full text-xs text-muted-foreground hover:underline"
            >
              Back to sign in
            </button>
          </form>
        ) : (
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4 bg-card border rounded-xl p-6">
            <div className="space-y-1">
              <label htmlFor="pl-email" className="text-sm font-medium">Email</label>
              <input id="pl-email" {...register("email")} type="email" autoComplete="username" className={input} />
              {errors.email && <p className="text-xs text-violet-500">{errors.email.message}</p>}
            </div>
            <div className="space-y-1">
              <label htmlFor="pl-password" className="text-sm font-medium">Password</label>
              <input id="pl-password" {...register("password")} type="password" autoComplete="current-password" maxLength={256} className={input} />
              {errors.password && <p className="text-xs text-violet-500">{errors.password.message}</p>}
            </div>
            {error && (
              <p className="text-xs text-violet-500 bg-violet-50 dark:bg-violet-950/30 border border-violet-200 dark:border-violet-800 rounded-md px-3 py-2">
                {error}
              </p>
            )}
            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full bg-primary text-primary-foreground rounded-md py-2 text-sm font-medium hover:bg-primary/90 disabled:opacity-60"
            >
              {isSubmitting ? "Signing in…" : "Sign in"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
