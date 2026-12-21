import { useEffect, useRef, type ReactNode } from "react";

type Props = {
  kind?: "notice" | "error";
  /** How long it stays; errors outlast notices, as they are read, not just noticed. */
  ms?: number;
  onGone: () => void;
  /** "sidebar": over the foot of the sidebar instead of the foot of the window. */
  placement?: "window" | "sidebar";
  children: ReactNode;
};

/**
 * What an action came to, floating over the app: it takes no room, so nothing under
 * the reader's cursor moves when it appears or goes. It leaves by itself, or on a click.
 * A new message restarts the clock: give the element a `key`.
 *
 * The clock runs from the moment the toast is mounted, and is not started again by
 * the app rendering around it (a page turned, a letter typed): the one it ends on
 * is read through a ref, so a new `onGone` made each render does not reset it.
 */
export default function Toast({ kind = "notice", ms = 4000, onGone, placement = "window", children }: Props) {
  const gone = useRef(onGone);
  gone.current = onGone;
  useEffect(() => {
    const timer = window.setTimeout(() => gone.current(), ms);
    return () => window.clearTimeout(timer);
  }, [ms]);

  return (
    <p
      className={kind === "error" ? "toast toast-error" : "toast"}
      data-placement={placement}
      role={kind === "error" ? "alert" : "status"}
      onClick={onGone}
    >
      {children}
    </p>
  );
}
