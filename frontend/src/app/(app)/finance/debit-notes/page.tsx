import { redirect } from "next/navigation";

/** Moved to the Money page. */
export default function Page() {
  redirect("/finance?tab=notes&notes=debit");
}
