// This app's real error envelope is {"error": "..."} or {"error": {"message": "..."}}
// (see backend/app/main.py's exception handlers), not FastAPI's default
// {"detail": ...} — reading only `.detail` silently swallows every
// business-rule error.
export function parseApiError(e: unknown, fallback: string): string {
  const data = (e as { response?: { data?: Record<string, unknown> } })?.response?.data;
  if (!data) return fallback;
  const err = data.error;
  if (typeof err === "string") return err;
  if (err && typeof (err as { message?: string }).message === "string")
    return (err as { message: string }).message;
  const detail = data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string; loc?: (string | number)[] };
    return first?.msg ? withField(first.msg, first.loc) : fallback;
  }
  return fallback;
}

/** A request-validation message with the field it is about:
 *  ["body","fabrics",0,"consumption"] + "Input should be greater than or equal to 0"
 *  → "Fabrics row 1, consumption: should be 0 or more". */
function withField(msg: string, loc?: (string | number)[]): string {
  let text = msg.replace(/^Value error, /, "")
    .replace(/^Input should be greater than or equal to (\S+)$/, "should be $1 or more")
    .replace(/^Input should be greater than (\S+)$/, "should be more than $1")
    .replace(/^Input should be less than or equal to (\S+)$/, "should be $1 or less")
    .replace(/^String should have at most (\d+) characters?$/, "is too long (at most $1 characters)")
    .replace(/^String should have at least 1 character$/, "can't be blank");
  const path = (loc ?? []).filter((p) => p !== "body");
  if (!path.length) return text;
  const words = (k: string) => k.replace(/_id$/, "").replace(/_/g, " ");
  const parts: string[] = [];
  path.forEach((p, i) => {
    if (typeof p === "number") parts[parts.length - 1] += ` row ${p + 1}`;
    else parts.push(i === 0 ? words(p).replace(/^./, (c) => c.toUpperCase()) : words(p));
  });
  return `${parts.join(", ")}: ${text.replace(/^Input /, "")}`;
}

/** The HTTP status of a failed request, if there was a response. */
export function errorStatus(e: unknown): number | undefined {
  return (e as { response?: { status?: number } } | null)?.response?.status;
}

/** React Query `retry`: a missing record, another company's record or no
 *  access won't fix itself, so only retry other failures (twice). */
export function retryUnlessClientError(count: number, e: unknown): boolean {
  const st = errorStatus(e);
  return !(st === 403 || st === 404 || st === 422) && count < 2;
}
