// What both renderers of the frame build their picture with.

export const SVG_NS = "http://www.w3.org/2000/svg";

export function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

export function svg<K extends keyof SVGElementTagNameMap>(tag: K, className?: string, text?: string) {
  const el = document.createElementNS(SVG_NS, tag);
  if (className) el.setAttribute("class", className);
  if (text !== undefined) el.textContent = text;
  return el;
}

export function fmt(n: number): string {
  if (!Number.isFinite(n)) return "–";
  const abs = Math.abs(n);
  return abs !== 0 && (abs < 0.01 || abs >= 10000)
    ? n.toExponential(1)
    : String(Number(n.toPrecision(3)));
}
