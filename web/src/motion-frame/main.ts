// The equation-in-movement plot, drawn in a sandboxed frame. The app sends the spec
// once this page says it listens; the page answers with its height so the frame can
// be as tall as what it shows. The expression is read by a math parser (expr-eval):
// nothing the agent wrote is run.

import { Parser } from "expr-eval";
import { element, fmt, svg } from "./dom";
import katex from "katex";
import "katex/dist/katex.min.css";
import "@fontsource-variable/source-sans-3/wght.css";
import "@fontsource/source-code-pro/latin-400.css";
import "./motion.css";
import type { FromFrame, MotionSpec, MotionSymbol, ToFrame } from "../lib/motion";
import { showPhase } from "./phase";

const SAMPLES = 120;
const SWEEP_SECONDS = 4; // one run of the moving variable from end to end
/* the plot's box, in CSS pixels: it takes the width of its frame and the height its
   card gives it (read at each draw); these are what it is until it is laid out */
let W = 320;
let H = 200;
const PAD = { left: 44, right: 10, top: 10, bottom: 24 };

const root = document.getElementById("root")!;

// the smallest an expression is set at; longer than that, it scrolls
const MIN_EXPRESSION_PX = 9;

// a long expression is shown whole, smaller, rather than cut at the frame's edge
function fitExpression(expression: HTMLElement) {
  expression.style.fontSize = "";
  // the display is the one that scrolls when the math is wider than the frame
  const display = expression.querySelector<HTMLElement>(".katex-display");
  const over = display ? display.scrollWidth / display.clientWidth : 1;
  if (over > 1) expression.style.fontSize = `${Math.max(MIN_EXPRESSION_PX, 13 / over)}px`;
}

function mount(figure: HTMLElement, expression: HTMLElement | null) {
  root.append(figure);
  if (expression) {
    fitExpression(expression);
    document.fonts.ready.then(() => fitExpression(expression));
  }
}


const tell = (message: FromFrame) => window.parent.postMessage(message, "*");

// the frame is as tall as what it shows
const reportHeight = () =>
  tell({ source: "r4d-motion", type: "height", px: Math.ceil(root.getBoundingClientRect().height) });
new ResizeObserver(reportHeight).observe(root);

function show(spec: MotionSpec) {
  root.replaceChildren();
  const figure = element("figure", "motion");
  figure.append(element("figcaption", "motion-title", spec.title || "The equation in movement"));

  // the expression as display math: the agent's LaTeX, else the expression as written
  let expression: HTMLDivElement | null = null;
  try {
    const source = spec.latex?.trim() || spec.expression.replace(/\*/g, " \\cdot ");
    expression = element("div", "motion-expression");
    expression.innerHTML = katex.renderToString(source, { throwOnError: false, displayMode: true });
    figure.append(expression);
  } catch {
    // shown without it: the plot below is the point
  }

  let parsed
  try {
    parsed = Parser.parse(spec.expression);
  } catch {
    figure.append(element("p", "motion-problem", "This expression could not be plotted."));
  }
  if (parsed === null) {
    mount(figure, expression);
    return;
  }

  const symbols: MotionSymbol[] = [...spec.variables, ...(spec.parameters ?? [])];
  const moving = spec.variables.find((v) => v.animate) ?? spec.variables[0];
  const values: Record<string, number> = Object.fromEntries(symbols.map((s) => [s.name, s.value]));
  const x0 = moving.min;
  const x1 = moving.max;
  const at = (x: number): number => {
    try {
      return Number(parsed!.evaluate({ ...(spec.constants ?? {}), ...values, [moving.name]: x }));
    } catch {
      return NaN;
    }
  };

  // the plot
  const plot = svg("svg", "motion-plot");
  plot.setAttribute("role", "img");
  const ticksY = Array.from({ length: 5 }, () => {
    const g = svg("g");
    g.append(svg("line", "motion-grid"));
    const text = svg("text", "motion-tick");
    text.setAttribute("text-anchor", "end");
    g.append(text);
    return g;
  });
  const ticksX = Array.from({ length: 5 }, () => {
    const text = svg("text", "motion-tick");
    text.setAttribute("text-anchor", "middle");
    text.setAttribute("y", String(H - 8));
    return text;
  });
  const axis = svg("line", "motion-axis");
  // the curve is the pen's blue, one flat stroke (motion.css): a gradient along it
  // would say the colour means something, and it does not
  const curve = svg("path", "motion-curve");
  const guideX = svg("line", "motion-guide");
  const guideY = svg("line", "motion-guide");
  const dot = svg("circle", "motion-dot");
  dot.setAttribute("r", "4.5");
  plot.append(...ticksY, ...ticksX, axis, curve, guideX, guideY, dot);
  // what the expression gives now: a badge on a line of its own over the plot's top
  // the value never gives way in a narrow frame: the name is what shortens
  const readout = element("span", "motion-readout");
  const readoutName = element("span", "motion-readout-name");
  const readoutValue = element("span", "motion-readout-value");
  readout.append(readoutName, readoutValue);
  const stage = element("div", "motion-stage");
  stage.append(readout, plot);
  figure.append(stage);

  // the sliders, the moving one first with its run button
  const list = element("ol", "motion-sliders");
  const ordered = [moving, ...symbols.filter((s) => s !== moving)];
  let sweep = 0; // 0..1 of the run; halfway the moving variable is at its max
  const render = () => {
    // the plot is drawn in the pixels it occupies, so it fills its card's width
    const w = plot.clientWidth;
    const h = plot.clientHeight;
    if (w > 0 && h > 0 && (w !== W || h !== H)) {
      W = w;
      H = h;
      plot.setAttribute("viewBox", `0 0 ${W} ${H}`);
    }
    const ys: number[] = [];
    for (let i = 0; i <= SAMPLES; i++) ys.push(at(x0 + ((x1 - x0) * i) / SAMPLES));
    const finite = ys.filter((y) => Number.isFinite(y));
    let low = Math.min(...finite);
    let high = Math.max(...finite);
    if (low === high) {
      low -= 1;
      high += 1;
    }
    const pad = (high - low) * 0.08;
    low -= pad;
    high += pad;
    const sx = (x: number) => PAD.left + ((x - x0) / (x1 - x0 || 1)) * (W - PAD.left - PAD.right);
    const sy = (y: number) => PAD.top + (1 - (y - low) / (high - low || 1)) * (H - PAD.top - PAD.bottom);

    let d = "";
    ys.forEach((y, i) => {
      if (!Number.isFinite(y)) return;
      const px = sx(x0 + ((x1 - x0) * i) / SAMPLES);
      const py = Math.max(PAD.top - 20, Math.min(H - PAD.bottom + 20, sy(y)));
      d += `${d ? "L" : "M"}${px.toFixed(1)},${py.toFixed(1)}`;
    });
    curve.setAttribute("d", d);
    const setLine = (line: SVGLineElement, a: number, b: number, c: number, d: number) => {
      line.setAttribute("x1", String(a));
      line.setAttribute("y1", String(b));
      line.setAttribute("x2", String(c));
      line.setAttribute("y2", String(d));
    };
    for (let i = 0; i < 5; i++) {
      setLine(ticksY[i].firstElementChild as SVGLineElement, PAD.left, sy(low + ((high - low) * i) / 4), W - PAD.right, sy(low + ((high - low) * i) / 4));
      const text = ticksY[i].lastElementChild!;
      text.setAttribute("x", String(PAD.left - 6));
      text.setAttribute("y", String(sy(low + ((high - low) * i) / 4) + 3));
      text.textContent = fmt(low + ((high - low) * i) / 4);
      // the x labels follow the box too: they sit in its bottom padding, whatever its height
      ticksX[i].setAttribute("y", String(H - 8));
      ticksX[i].setAttribute("x", String(sx(x0 + ((x1 - x0) * i) / 4)));
      ticksX[i].textContent = fmt(x0 + ((x1 - x0) * i) / 4);
    }
    const zero = sy(0);
    const hasZero = zero >= PAD.top && zero <= H - PAD.bottom;
    axis.toggleAttribute("hidden", !hasZero);
    if (hasZero) setLine(axis, PAD.left, zero, W - PAD.right, zero);

    const here = values[moving.name] ?? moving.value;
    const now = at(here);
    setLine(guideX, sx(here), sy(now), sx(here), H - PAD.bottom);
    setLine(guideY, PAD.left, sy(now), sx(here), sy(now));
    dot.setAttribute("cx", String(sx(here)));
    dot.setAttribute("cy", String(sy(now)));
    readout.title = `${spec.readout || "value"} = ${fmt(now)}`;
    readoutName.textContent = `${spec.readout || "value"} =`;
    readoutValue.textContent = fmt(now);
    for (const item of list.children) {
      const row = item as HTMLElement;
      const symbol = ordered[Number(row.dataset.index)];
      row.querySelector("output")!.textContent = fmt(values[symbol.name] ?? symbol.value);
      (row.querySelector("input") as HTMLInputElement).value = String(values[symbol.name] ?? symbol.value);
    }
  };

  ordered.forEach((symbol, index) => {
    // the moving variable is the deck's hero row; the parameters are chips beneath it
    const row = element("li", `motion-slider ${symbol === moving ? "motion-hero" : "motion-chip"}`);
    row.dataset.index = String(index);
    let button: HTMLButtonElement | null = null;
    if (symbol === moving) {
      button = element("button", "motion-play", "▶");
      button.type = "button";
      button.title = `Set ${symbol.label} in movement`;
      button.setAttribute("aria-label", `Set ${symbol.label} in movement`);
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => {
        if (raf !== null) stop(); else start();
      });
    }
    const label = element("label", "motion-label");
    label.htmlFor = `motion-${symbol.name}`;
    const badge = element("span", "motion-symbol", symbol.name);
    const name = element("span", "motion-name", symbol.label);
    const output = element("output");
    output.htmlFor = `motion-${symbol.name}`;
    const input = element("input");
    input.type = "range";
    input.id = `motion-${symbol.name}`;
    input.min = String(symbol.min);
    input.max = String(symbol.max);
    input.step = String((symbol.max - symbol.min) / 200);
    input.setAttribute("aria-label", `${symbol.name}: ${symbol.label}`);
    input.addEventListener("input", () => {
      if (symbol === moving) stop();
      values[symbol.name] = Number(input.value);
      render();
    });
    // one line: the symbol in a badge, its name in full, its value at the right
    const head = element("span", "motion-chip-head");
    head.append(badge, name, output);
    label.append(head);
    if (button) row.append(button);
    row.append(label, input);
    list.append(row);
  });
  figure.append(list);
  mount(figure, expression);

  // the run: the moving variable goes from its min to its max and back, and over again
  let raf: number | null = null;
  let last: number | null = null;
  const step = (now: number) => {
    if (last !== null) {
      sweep = (sweep + (now - last) / (2 * SWEEP_SECONDS * 1000)) % 1;
      const there = sweep < 0.5 ? sweep * 2 : 2 - sweep * 2;
      values[moving.name] = moving.min + there * (moving.max - moving.min);
      render();
    }
    last = now;
    raf = requestAnimationFrame(step);
  };
  const stop = () => {
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
    last = null;
    const button = list.querySelector<HTMLButtonElement>(".motion-play");
    if (button) {
      button.textContent = "▶";
      button.setAttribute("aria-pressed", "false");
    }
  };
  const start = () => {
    sweep = ((values[moving.name] ?? moving.value) - moving.min) / (moving.max - moving.min || 1) / 2;
    const button = list.querySelector<HTMLButtonElement>(".motion-play");
    if (button) {
      button.textContent = "❚❚";
      button.setAttribute("aria-pressed", "true");
    }
    raf = requestAnimationFrame(step);
  };

  render();
  stop();
  reportHeight();
  // the card's width is the plot's: a draw again once it changes
  new ResizeObserver(() => render()).observe(plot);
}

window.addEventListener("message", (event: MessageEvent<ToFrame>) => {
  if (event.data?.source !== "r4d-motion" || !event.data.spec) return;
  const spec = event.data.spec;
  if ("kind" in spec) showPhase(spec, root);
  else show(spec);
});
tell({ source: "r4d-motion", type: "ready" });
