import { X } from "lucide-react";
import {
  useEffect,
  useRef,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";

import { cn } from "../../lib/cn";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  describedBy?: string;
  children: ReactNode;
  className?: string;
  initialFocusRef?: RefObject<HTMLElement | null>;
  hideClose?: boolean;
  closeLabel?: string;
  placement?: "center" | "top";
}

/**
 * Modal dialog with focus trap, Escape handling and focus restore on close.
 * Rendered in a portal so it sits above the app shell (DESIGN §10.5).
 */
export function Dialog({
  open,
  onClose,
  labelledBy,
  describedBy,
  children,
  className,
  initialFocusRef,
  hideClose = false,
  closeLabel = "Close dialog",
  placement = "center",
}: DialogProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const restoreRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const active = document.activeElement;
    restoreRef.current = active instanceof HTMLElement ? active : null;
    const panel = panelRef.current;
    const preferred = initialFocusRef?.current ?? null;
    const firstFocusable =
      panel?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR) ?? null;
    const target = preferred ?? firstFocusable ?? panel;
    target?.focus();
    return () => {
      const restore = restoreRef.current;
      if (restore !== null && restore.isConnected) {
        restore.focus();
      }
    };
  }, [open, initialFocusRef]);

  useEffect(() => {
    if (!open) {
      return;
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onClose();
        return;
      }
      if (event.key !== "Tab") {
        return;
      }
      const panel = panelRef.current;
      if (panel === null) {
        return;
      }
      const focusable = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (element) => element.tabIndex !== -1 && !element.hasAttribute("disabled"),
      );
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (first === undefined || last === undefined) {
        event.preventDefault();
        panel.focus();
        return;
      }
      const current = document.activeElement;
      const inside = current instanceof Node && panel.contains(current);
      if (event.shiftKey) {
        if (!inside || current === first) {
          event.preventDefault();
          last.focus();
        }
      } else if (!inside || current === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown, true);
    return () => document.removeEventListener("keydown", onKeyDown, true);
  }, [open, onClose]);

  if (!open || typeof document === "undefined") {
    return null;
  }

  return createPortal(
    <div
      className={cn(
        "vl-scrollbar fixed inset-0 z-50 flex justify-center overflow-y-auto bg-overlay p-4 sm:p-6",
        placement === "top" ? "items-start" : "items-center",
      )}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        tabIndex={-1}
        className={cn(
          "relative w-full rounded-lg border border-hairline bg-surface shadow-elev-2 outline-none",
          placement === "top" ? "mt-[8vh] mb-auto sm:mt-[12vh]" : "my-auto",
          className,
        )}
      >
        {hideClose ? null : (
          <button
            type="button"
            onClick={onClose}
            aria-label={closeLabel}
            className="vl-transition absolute top-2.5 right-2.5 inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-raised hover:text-ink"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        )}
        {children}
      </div>
    </div>,
    document.body,
  );
}
