"use client";
// Files attached to a record (POST /attachments/upload): list, open, attach,
// remove. Files kept in the database are fetched with the signed-in session.
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Paperclip, Plus } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";

export async function uploadAttachment(entityType: string, entityId: string, file: File) {
  const fd = new FormData();
  fd.append("file", file); fd.append("entity_type", entityType); fd.append("entity_id", entityId);
  return api.post("/attachments/upload", fd, { headers: { "Content-Type": "multipart/form-data" } });
}

export function AttachmentList({
  entityType, entityId, editable, accent, emptyText = "Nothing attached.", accept,
}: {
  entityType: string; entityId: string; editable: boolean; accent: string; emptyText?: string; accept?: string;
}) {
  const qc = useQueryClient();
  const key = ["attachments", entityType, entityId];
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState("");
  const list = useQuery({
    queryKey: key,
    queryFn: async () => (await api.get("/attachments", { params: { entity_type: entityType, entity_id: entityId } })).data.data as
      { id: string; file_name: string; file_size: number | null }[],
  });
  const upload = useMutation({
    mutationFn: (file: File) => uploadAttachment(entityType, entityId, file),
    onSuccess: () => { setError(""); qc.invalidateQueries({ queryKey: key }); },
    onError: (e) => setError(parseApiError(e, "Could not attach the file")),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/attachments/${id}`),
    onSuccess: () => { setError(""); setConfirming(""); qc.invalidateQueries({ queryKey: key }); },
    onError: (e) => setError(parseApiError(e, "Could not remove the file")),
  });
  async function openFile(id: string) {
    // Open the tab now (a later window.open after awaiting is blocked as a pop-up).
    const tab = window.open("", "_blank");
    try {
      const url = (await api.get(`/attachments/${id}/url`)).data.data.url as string;
      if (url.startsWith("/api/v1/")) {
        const blob = (await api.get(url.slice("/api/v1".length), { responseType: "blob" })).data as Blob;
        const objectUrl = URL.createObjectURL(blob);
        if (tab) tab.location.href = objectUrl; else window.open(objectUrl, "_blank");
        setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
      } else if (tab) tab.location.href = url;
      else window.open(url, "_blank");
    } catch (e) {
      tab?.close();
      setError(parseApiError(e, "Could not open the file"));
    }
  }
  return (
    <div className="space-y-2">
      {(list.data ?? []).map((a) => (
        <div key={a.id} className="flex items-center gap-3 text-sm">
          <button type="button" onClick={() => openFile(a.id)} className="flex items-center gap-2 underline">
            <Paperclip className="h-3.5 w-3.5" />{a.file_name}
          </button>
          {a.file_size != null && <span className="text-xs text-muted-foreground">{a.file_size < 1024 ? "<1" : (a.file_size / 1024).toFixed(0)} KB</span>}
          {editable && (confirming === a.id ? (
            <span className="flex items-center gap-2 text-xs">
              Remove {a.file_name}?
              <button type="button" onClick={() => remove.mutate(a.id)} disabled={remove.isPending} className="font-semibold text-destructive">Yes, remove</button>
              <button type="button" onClick={() => setConfirming("")} className="text-muted-foreground">Keep</button>
            </span>
          ) : (
            <button type="button" aria-label={`Remove ${a.file_name}`} onClick={() => setConfirming(a.id)}
              className="text-xs text-muted-foreground hover:text-destructive">Remove</button>
          ))}
        </div>
      ))}
      {list.isSuccess && (list.data ?? []).length === 0 && <p className="text-sm text-muted-foreground">{emptyText}</p>}
      {editable && (
        <label className="inline-flex items-center gap-2 text-sm font-semibold cursor-pointer" style={{ color: accent }}>
          <Plus className="h-4 w-4" /> {upload.isPending ? "Uploading…" : "Attach a file"}
          <input type="file" className="hidden" accept={accept}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
        </label>
      )}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
