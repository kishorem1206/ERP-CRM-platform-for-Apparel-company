"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { AUTH_ME_QUERY_KEY } from "@/lib/permissions";

const schema = z
  .object({
    current_password: z.string().min(1, "Enter the temporary password"),
    new_password: z.string().min(8, "At least 8 characters").max(256, "At most 256 characters"),
    confirm: z.string(),
  })
  .refine((d) => d.new_password === d.confirm, { message: "Passwords do not match", path: ["confirm"] });
type FormData = z.infer<typeof schema>;

const input =
  "w-full border rounded-md px-3 py-2 text-sm bg-background outline-none focus:ring-2 focus:ring-primary/30";

// Shown after the first sign-in with a temporary password: the user must
// choose their own before any other page opens.
export default function ChangePasswordPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<FormData>({
    resolver: zodResolver(schema),
  });

  useEffect(() => {
    if (!localStorage.getItem("access_token")) {
      router.replace("/login");
      return;
    }
    // Only a temporary password belongs here; everyone else changes theirs in Settings → Security.
    api.get("/auth/me")
      .then((res) => { if (!res.data?.data?.must_change_password) router.replace("/settings/security"); })
      .catch(() => {});
  }, [router]);

  async function signOut() {
    try { await api.post("/auth/logout"); } catch { /* the session is dropped below either way */ }
    localStorage.removeItem("access_token");
    queryClient.clear();
    router.replace("/login");
  }

  async function onSubmit(data: FormData) {
    setError(null);
    try {
      await api.post("/auth/change-password", {
        current_password: data.current_password,
        new_password: data.new_password,
      });
      queryClient.removeQueries({ queryKey: AUTH_ME_QUERY_KEY });
      router.replace("/dashboard");
    } catch (err: unknown) {
      setError(parseApiError(err, "Could not change the password."));
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center">
          <h1 className="text-2xl font-semibold">Set your password</h1>
          <p className="text-sm text-muted-foreground mt-1">
            You signed in with a temporary password. Choose your own to continue.
          </p>
        </div>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4 bg-card border rounded-xl p-6">
          <div className="space-y-1">
            <label htmlFor="cp-current" className="text-sm font-medium">Temporary password</label>
            <input id="cp-current" {...register("current_password")} type="password" autoComplete="current-password" maxLength={256} className={input} />
            {errors.current_password && <p className="text-xs text-violet-500">{errors.current_password.message}</p>}
          </div>
          <div className="space-y-1">
            <label htmlFor="cp-new" className="text-sm font-medium">New password</label>
            <input id="cp-new" {...register("new_password")} type="password" autoComplete="new-password" maxLength={256} className={input} />
            {errors.new_password && <p className="text-xs text-violet-500">{errors.new_password.message}</p>}
          </div>
          <div className="space-y-1">
            <label htmlFor="cp-confirm" className="text-sm font-medium">Confirm new password</label>
            <input id="cp-confirm" {...register("confirm")} type="password" autoComplete="new-password" maxLength={256} className={input} />
            {errors.confirm && <p className="text-xs text-violet-500">{errors.confirm.message}</p>}
          </div>
          {error && (
            <p className="text-xs text-violet-500 bg-violet-50 dark:bg-violet-950/30 border border-violet-200 dark:border-violet-800 rounded-md px-3 py-2">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full bg-primary text-primary-foreground rounded-md py-2 text-sm font-medium hover:bg-primary/90 transition-colors disabled:opacity-60"
          >
            {isSubmitting ? "Saving…" : "Save and continue"}
          </button>
        </form>
        <p className="text-center">
          <button type="button" onClick={signOut} className="text-xs text-muted-foreground hover:underline">
            Sign out
          </button>
        </p>
      </div>
    </div>
  );
}
