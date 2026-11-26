"use client";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Loader2, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { parseApiError } from "@/lib/api-error";
import { ModalShell } from "@/components/shared/modal-shell";

export type ImageKind = "product" | "size_chart";
export interface StyleImage { id: string; kind: ImageKind; file_name: string; mime_type: string; width: number | null; height: number | null }
export interface PendingImage { key: string; kind: ImageKind; file: File }

/** Every picture type a phone or computer makes, including iPhone HEIC. */
export const IMAGE_ACCEPT = "image/*,.heic,.heif,.avif,.jfif,.tif,.tiff,.bmp,.svg";
const KINDS: { kind: ImageKind; title: string; hint: string }[] = [
  { kind: "product", title: "Product pictures", hint: "Photos of the garment" },
  { kind: "size_chart", title: "Size chart", hint: "The size chart / measurement sheet as a picture" },
];

const MULTIPART = { headers: { "Content-Type": "multipart/form-data" } };

export const styleImagesKey = (styleId: string) => ["style-images", styleId];

/** Uploads pictures chosen before the style existed (new-style form). Returns
 *  the names that failed, if any. */
export async function uploadPendingImages(styleId: string, pending: PendingImage[]): Promise<string[]> {
  const failed: string[] = [];
  for (const p of pending) {
    const fd = new FormData();
    fd.append("kind", p.kind);
    fd.append("file", p.file);
    try { await api.post(`/production/styles/${styleId}/images`, fd, MULTIPART); } catch { failed.push(p.file.name); }
  }
  return failed;
}

/** A stored picture, fetched with the signed-in session and shown from memory. */
function useImageUrl(styleId: string, image: StyleImage) {
  const { data } = useQuery({
    queryKey: ["style-image-file", image.id],
    queryFn: async () => URL.createObjectURL((await api.get(`/production/styles/${styleId}/images/${image.id}/file`, { responseType: "blob" })).data as Blob),
    staleTime: Infinity,
    gcTime: 10 * 60_000,
  });
  return data;
}

function Thumb({ src, name, onOpen, onDelete, busy }: { src?: string; name: string; onOpen?: () => void; onDelete?: () => void; busy?: boolean }) {
  return (
    <div className="group relative w-28 h-28 rounded-xl border border-border bg-muted/40 overflow-hidden">
      <button type="button" onClick={onOpen} disabled={!onOpen || !src} className="w-full h-full flex items-center justify-center" title={name}>
        {src ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={src} alt={name} className="w-full h-full object-cover" />
        ) : (
          <span className="px-2 text-[10px] text-muted-foreground break-all text-center">{name}</span>
        )}
      </button>
      {onDelete && (
        <button type="button" onClick={onDelete} disabled={busy} title="Remove picture"
          className="absolute top-1 right-1 p-1 rounded-lg bg-black/55 text-white opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity disabled:opacity-50">
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
        </button>
      )}
    </div>
  );
}

function StoredThumb({ styleId, image, onOpen, onDelete, busy }: {
  styleId: string; image: StyleImage; onOpen: (src: string) => void; onDelete?: () => void; busy?: boolean;
}) {
  const src = useImageUrl(styleId, image);
  return <Thumb src={src} name={image.file_name} onOpen={src ? () => onOpen(src) : undefined} onDelete={onDelete} busy={busy} />;
}

function PendingThumb({ p, onRemove }: { p: PendingImage; onRemove: () => void }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    const url = URL.createObjectURL(p.file);
    // HEIC and a few others can't be previewed by most browsers before upload.
    const probe = new Image();
    probe.onload = () => setSrc(url);
    probe.src = url;
    return () => URL.revokeObjectURL(url);
  }, [p.file]);
  return <Thumb src={src} name={p.file.name} onDelete={onRemove} />;
}

/**
 * Product pictures and size-chart pictures for a style. With a styleId they
 * upload straight away; without one (a style not saved yet) they're held in
 * `pending` and uploaded after the first save.
 */
export function StyleImages({ styleId, readOnly, pending, onPendingChange }: {
  styleId?: string; readOnly?: boolean; pending?: PendingImage[]; onPendingChange?: (p: PendingImage[]) => void;
}) {
  const qc = useQueryClient();
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<{ src: string; name: string } | null>(null);
  const [uploading, setUploading] = useState<ImageKind | null>(null);
  const inputs = useRef<Record<ImageKind, HTMLInputElement | null>>({ product: null, size_chart: null });

  const images = useQuery({
    queryKey: styleImagesKey(styleId ?? ""),
    queryFn: async () => (await api.get(`/production/styles/${styleId}/images`)).data.data as StyleImage[],
    enabled: !!styleId,
  });
  const del = useMutation({
    mutationFn: (id: string) => api.delete(`/production/styles/${styleId}/images/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: styleImagesKey(styleId!) }),
    onError: (e) => setError(parseApiError(e, "Could not remove the picture")),
  });

  async function addFiles(kind: ImageKind, files: FileList | null) {
    if (!files?.length) return;
    setError("");
    const list = Array.from(files);
    if (!styleId) {
      onPendingChange?.([...(pending ?? []), ...list.map((file) => ({ key: `${file.name}-${file.size}-${Math.random()}`, kind, file }))]);
      return;
    }
    setUploading(kind);
    const problems: string[] = [];
    for (const file of list) {
      const fd = new FormData();
      fd.append("kind", kind);
      fd.append("file", file);
      try { await api.post(`/production/styles/${styleId}/images`, fd, MULTIPART); }
      catch (e) { problems.push(parseApiError(e, `Could not add ${file.name}`)); }
    }
    setUploading(null);
    if (problems.length) setError(problems.join(" · "));
    qc.invalidateQueries({ queryKey: styleImagesKey(styleId) });
  }

  const stored = images.data ?? [];
  const sections = readOnly ? KINDS.filter((k) => stored.some((i) => i.kind === k.kind)) : KINDS;
  if (readOnly && styleId && !images.isLoading && sections.length === 0) {
    return <p className="text-sm text-muted-foreground">No pictures yet.</p>;
  }

  return (
    <div className="space-y-4">
      {sections.map(({ kind, title, hint }) => {
        const mine = stored.filter((i) => i.kind === kind);
        const waiting = (pending ?? []).filter((p) => p.kind === kind);
        return (
          <div key={kind}>
            <p className="text-xs font-semibold">{title}{!readOnly && <span className="font-normal text-muted-foreground"> — {hint}</span>}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {mine.map((img) => (
                <StoredThumb key={img.id} styleId={styleId!} image={img}
                  onOpen={(src) => setPreview({ src, name: img.file_name })}
                  onDelete={readOnly ? undefined : () => del.mutate(img.id)}
                  busy={del.isPending && del.variables === img.id} />
              ))}
              {waiting.map((p) => (
                <PendingThumb key={p.key} p={p} onRemove={() => onPendingChange?.((pending ?? []).filter((x) => x.key !== p.key))} />
              ))}
              {!readOnly && (
                <>
                  <button type="button" onClick={() => inputs.current[kind]?.click()} disabled={uploading === kind}
                    className="w-28 h-28 rounded-xl border-2 border-dashed border-border flex flex-col items-center justify-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:border-foreground/40 transition-colors disabled:opacity-60"
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => { e.preventDefault(); addFiles(kind, e.dataTransfer.files); }}>
                    {uploading === kind ? <Loader2 className="h-5 w-5 animate-spin" /> : <ImagePlus className="h-5 w-5" />}
                    {uploading === kind ? "Uploading…" : "Add pictures"}
                  </button>
                  <input ref={(el) => { inputs.current[kind] = el; }} type="file" accept={IMAGE_ACCEPT} multiple className="hidden"
                    onChange={(e) => { addFiles(kind, e.target.files); e.target.value = ""; }} />
                </>
              )}
            </div>
          </div>
        );
      })}
      {!readOnly && (
        <p className="text-[11px] text-muted-foreground">
          Any picture works (JPG, PNG, WebP, HEIC from iPhone, AVIF, GIF, TIFF, BMP, SVG), up to 25 MB each; large photos are shrunk to keep the app fast.
          {!styleId && (pending?.length ?? 0) > 0 && " These upload when you save the style."}
        </p>
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
      {preview && (
        <ModalShell onClose={() => setPreview(null)} maxWidth="max-w-5xl">
          <div className="flex items-center justify-between px-4 py-3 border-b">
            <p className="text-sm font-medium truncate">{preview.name}</p>
            <button type="button" onClick={() => setPreview(null)} className="text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button>
          </div>
          <div className="p-3 flex justify-center bg-muted/30">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={preview.src} alt={preview.name} className="max-h-[75vh] w-auto object-contain rounded-lg" />
          </div>
        </ModalShell>
      )}
    </div>
  );
}
