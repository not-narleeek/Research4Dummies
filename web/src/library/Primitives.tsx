// The catalog's overlays: a menu that drops from a button, and a dialog. Quiet by
// construction: a sheet on the ground, words, the keyboard's gold ring, Escape.

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import Icon from "../Icon";

export type MenuItem =
  | {
      label: string;
      onSelect: () => void;
      checked?: boolean; // set: the item ticks, and the menu may stay open for more
      danger?: boolean;
      disabled?: boolean;
      keepOpen?: boolean;
    }
  | { heading: string }
  | { gap: true }
  | { node: ReactNode; key: string };

export const MENU_GAP: MenuItem = { gap: true };

type MenuProps = {
  label: ReactNode;
  items: MenuItem[];
  buttonClass: string;
  /** The button's name for assistive technology, when `label` is only a mark. */
  title?: string;
  /** "end": the menu's right edge sits under the button's. */
  align?: "start" | "end";
};

export function Menu({ label, items, buttonClass, title, align = "start" }: MenuProps) {
  const [open, setOpen] = useState(false);
  const [side, setSide] = useState<"down" | "up">("down");
  const wrap = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) button.current?.focus();
  };

  const show = () => {
    const rect = button.current?.getBoundingClientRect();
    // near the foot of the window, the menu climbs instead of being cut off
    setSide(rect && rect.bottom > window.innerHeight - 240 ? "up" : "down");
    setOpen(true);
  };

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    const focus = window.setTimeout(() => {
      panel.current?.querySelector<HTMLElement>("[role^='menuitem']:not(:disabled)")?.focus();
    }, 0);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.clearTimeout(focus);
    };
  }, [open]);

  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const focusable = Array.from(
      panel.current?.querySelectorAll<HTMLElement>("[role^='menuitem']:not(:disabled)") ?? [],
    );
    const at = focusable.indexOf(document.activeElement as HTMLElement);
    let next: HTMLElement | undefined;
    if (e.key === "ArrowDown") next = focusable[(at + 1) % focusable.length];
    else if (e.key === "ArrowUp") next = focusable[(at - 1 + focusable.length) % focusable.length];
    else if (e.key === "Home") next = focusable[0];
    else if (e.key === "End") next = focusable[focusable.length - 1];
    else if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      close();
      return;
    }
    if (next) {
      e.preventDefault();
      next.focus();
    }
  };

  return (
    <span className="lib-menu-wrap" ref={wrap}>
      <button
        ref={button}
        type="button"
        className={buttonClass}
        title={title}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => (open ? close() : show())}
        onKeyDown={(e) => {
          if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            show();
          }
        }}
      >
        {label}
      </button>
      {open && (
        <div className="lib-menu" role="menu" ref={panel} data-align={align} data-side={side} onKeyDown={move}>
          {items.map((item, i) => {
            if ("heading" in item) {
              return (
                <div key={`h${i}`} role="presentation" className="lib-menu-heading">
                  {item.heading}
                </div>
              );
            }
            if ("gap" in item) {
              return <div key={`g${i}`} role="presentation" className="lib-menu-gap" />;
            }
            if ("node" in item) {
              return (
                <div key={item.key} role="presentation">
                  {item.node}
                </div>
              );
            }
            return (
              <button
                key={`${i}:${item.label}`}
                type="button"
                role={item.checked === undefined ? "menuitem" : "menuitemcheckbox"}
                aria-checked={item.checked}
                disabled={item.disabled}
                className={item.danger ? "lib-menu-item lib-menu-danger" : "lib-menu-item"}
                onClick={() => {
                  item.onSelect();
                  if (!item.keepOpen) close();
                }}
              >
                {item.checked !== undefined && (
                  <span className="lib-menu-check" aria-hidden="true">
                    <Icon name="check" />
                  </span>
                )}
                {item.label}
              </button>
            );
          })}
        </div>
      )}
    </span>
  );
}

/** The catalog's dialog: the app's sheet, an Escape to leave, the first field focused. */
export function Dialog({
  title,
  onClose,
  children,
  foot,
  wide,
}: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  foot?: ReactNode;
  wide?: boolean;
}) {
  const id = useId();
  const sheet = useRef<HTMLDivElement>(null);
  const gone = useRef(onClose);
  gone.current = onClose;

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") gone.current();
    };
    window.addEventListener("keydown", onKey);
    sheet.current?.querySelector<HTMLElement>("[data-first]")?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="dialog-backdrop">
      <div
        ref={sheet}
        className={wide ? "dialog dialog-wide" : "dialog"}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
      >
        <h2 id={id} className="dialog-title">
          {title}
        </h2>
        {children}
        {foot && <div className="dialog-actions">{foot}</div>}
      </div>
    </div>
  );
}

/** The row under a dialog: the left slot holds an error, so the buttons never move. */
export function DialogFoot({
  error,
  busy,
  onCancel,
  onConfirm,
  confirm,
  confirmClass = "btn btn-primary",
  confirmDisabled,
}: {
  error?: string | null;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  confirm: string;
  confirmClass?: string;
  confirmDisabled?: boolean;
}) {
  return (
    <>
      <span className={error ? "picker-hint picker-dialog-error" : "picker-hint"} role={error ? "alert" : undefined}>
        {error}
      </span>
      <button type="button" className="btn" data-first onClick={onCancel} disabled={busy}>
        Cancel
      </button>
      <button type="button" className={confirmClass} onClick={onConfirm} disabled={busy || confirmDisabled}>
        {busy ? "Working…" : confirm}
      </button>
    </>
  );
}
