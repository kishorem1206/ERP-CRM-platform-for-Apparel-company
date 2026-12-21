"use client";
import { ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

// Open modals, oldest first. Only the newest one answers Escape, so closing a
// dialog opened from another (e.g. "Select products" over an order form)
// doesn't close the one underneath too.
const openModals: number[] = [];
let nextModalId = 0;

export function ModalShell({
  children,
  maxWidth = "max-w-lg",
  onClose,
}: {
  children: ReactNode;
  maxWidth?: string;
  onClose?: () => void;
}) {
  const [mounted, setMounted] = useState(false);
  const id = useRef(0);

  useEffect(() => {
    setMounted(true);
    id.current = ++nextModalId;
    openModals.push(id.current);
    return () => {
      setMounted(false);
      const at = openModals.indexOf(id.current);
      if (at >= 0) openModals.splice(at, 1);
    };
  }, []);

  useEffect(() => {
    if (!onClose) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape" && openModals[openModals.length - 1] === id.current) onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose]);

  if (!mounted) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] overflow-y-auto bg-black/40 backdrop-blur-[2px] px-4 py-8 sm:px-6 sm:py-12"
      onClick={(e) => {
        if (e.target === e.currentTarget && onClose) onClose();
      }}
    >
      <div
        className={`relative mx-auto w-full ${maxWidth} bg-card border border-border rounded-2xl shadow-2xl`}
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>,
    document.body
  );
}
