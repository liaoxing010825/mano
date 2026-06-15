import { useCallback, useEffect, useRef, useState } from "react";
import { IconTrash, IconClose } from "../icons";

export interface ConfirmOptions {
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean; // red confirm button (destructive actions)
}

/**
 * A custom confirmation card that replaces the browser's native confirm()/alert()
 * (which clash with the terminal dark theme). Render it conditionally and drive it
 * with the useConfirm hook below, or directly with open/onConfirm/onCancel props.
 */
export default function ConfirmDialog({
  open,
  options,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  options: ConfirmOptions | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  // Esc cancels, Enter confirms — keyboard parity with the native dialog.
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
      else if (e.key === "Enter") onConfirm();
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onConfirm, onCancel]);

  if (!open || !options) return null;
  const danger = options.danger ?? true;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
      onClick={onCancel}
    >
      <div
        className="boot-line w-full max-w-sm rounded-2xl border border-term-border bg-term-panel shadow-2xl shadow-black/50 font-mono overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-3 px-5 pt-5 pb-4">
          <span
            className={`shrink-0 mt-0.5 w-9 h-9 rounded-full flex items-center justify-center ${
              danger ? "bg-term-down/15 text-term-down" : "bg-term-accent/15 text-term-accent"
            }`}
          >
            {danger ? <IconTrash className="w-[18px] h-[18px]" /> : <IconClose className="w-[18px] h-[18px]" />}
          </span>
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold text-term-text leading-snug">
              {options.title}
            </div>
            {options.message && (
              <div className="text-xs text-term-muted mt-1.5 leading-relaxed">
                {options.message}
              </div>
            )}
          </div>
        </div>
        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-term-border bg-term-panel2/40">
          <button
            onClick={onCancel}
            className="h-9 px-4 rounded-lg text-[13px] text-term-muted border border-term-border hover:text-term-text hover:border-term-faint transition"
          >
            {options.cancelLabel || "取消"}
          </button>
          <button
            onClick={onConfirm}
            className={`h-9 px-4 rounded-lg text-[13px] font-medium text-white transition ${
              danger ? "bg-term-down hover:brightness-110" : "bg-term-accent hover:brightness-110"
            }`}
          >
            {options.confirmLabel || "确认"}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Promise-based replacement for window.confirm: `const ok = await confirm({...})`.
 * Returns { confirm, dialog } — spread `dialog` into a single <ConfirmDialog/> at
 * the bottom of the component so one instance serves every call.
 */
export function useConfirm() {
  const [state, setState] = useState<{ open: boolean; options: ConfirmOptions | null }>({
    open: false,
    options: null,
  });
  const resolver = useRef<((ok: boolean) => void) | null>(null);

  const confirm = useCallback((options: ConfirmOptions) => {
    setState({ open: true, options });
    return new Promise<boolean>((resolve) => {
      resolver.current = resolve;
    });
  }, []);

  const settle = useCallback((ok: boolean) => {
    resolver.current?.(ok);
    resolver.current = null;
    setState((s) => ({ ...s, open: false }));
  }, []);

  const dialog = {
    open: state.open,
    options: state.options,
    onConfirm: () => settle(true),
    onCancel: () => settle(false),
  };
  return { confirm, dialog };
}
