import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Companion } from "../lib/api";
import Icon from "../Icon";

/** How long the insight stays before it goes by itself. */
export const INSIGHT_MS = 12000;
const TICK_MS = 100; // how often the bar is redrawn

type Props = {
  insight: Companion;
  /** The text of its offer: the page's hard passage, or the question left open. */
  children: ReactNode;
  onExplain: () => void;
  onDismiss: () => void;
};

/** The companion's offer, floating over the foot of the page: what it has to say
 * of the page, a button that takes it up, and a bar along its foot that runs out
 * in `INSIGHT_MS` and dismisses it. The bar waits while the pointer or the focus
 * is on the card, and goes on from where it was. */
export default function PageInsight({ insight, children, onExplain, onDismiss }: Props) {
  const [left, setLeft] = useState(INSIGHT_MS); // ms before it goes by itself
  const card = useRef<HTMLElement>(null);
  const held = useRef(false); // the pointer or the focus is on the card: the bar waits
  const dismiss = useRef(onDismiss);
  dismiss.current = onDismiss;

  // a new offer starts the bar anew
  useEffect(() => {
    setLeft(INSIGHT_MS);
  }, [insight]);

  useEffect(() => {
    let last = performance.now();
    const clock = setInterval(() => {
      const now = performance.now();
      const step = now - last;
      last = now;
      if (held.current) return;
      setLeft((ms) => {
        const rest = ms - step;
        if (rest <= 0) {
          clearInterval(clock);
          queueMicrotask(() => dismiss.current());
        }
        return Math.max(0, rest);
      });
    }, TICK_MS);
    return () => clearInterval(clock);
  }, []);

  return (
    <section
      className="page-insight"
      ref={card}
      role="status"
      aria-label={`Page insight, page ${insight.page}`}
      onPointerEnter={() => (held.current = true)}
      onPointerLeave={() => (held.current = false)}
      onFocusCapture={() => (held.current = true)}
      onBlurCapture={() => (held.current = card.current?.contains(document.activeElement) ?? false)}
    >
      <div className="page-insight-label">PAGE INSIGHT · p. {insight.page}</div>
      <p className="page-insight-text">{children}</p>
      <div className="page-insight-actions">
        <button className="btn" onClick={onExplain}>
          {insight.kind === "thread" ? "Take it up again" : "Explain"}
        </button>
        <button className="companion-close" aria-label="Dismiss" onClick={onDismiss}>
          <Icon name="close" />
        </button>
      </div>
      <div className="page-insight-timer" aria-hidden="true">
        <div style={{ transform: `scaleX(${left / INSIGHT_MS})` }} />
      </div>
    </section>
  );
}
