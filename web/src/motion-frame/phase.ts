// A phase portrait, drawn in the sandboxed frame: a system dx/dt = f(x, y), dy/dt = g(x, y)
// with x and y in a box. The direction field, the streamlines, and the trajectory of
// the start point the reader moves. The expressions are read by a math parser
// (expr-eval): nothing the agent wrote is run.

import katex from "katex";
import { Parser } from "expr-eval";
import { element, fmt, svg } from "./dom";
import type { MotionSymbol, PhaseSpec } from "../lib/motion";

const W = 320;
const H = 240;
const PAD = { left: 44, right: 10, top: 10, bottom: 24 };
const ARROWS = { x: 9, y: 7 };
const SEEDS = { x: 4, y: 3 }; // where the streamlines start
const STEPS = 1400;
const RUN_SECONDS = 4; // the start point's trajectory, drawn over this time when played

export function showPhase(spec: PhaseSpec, root: HTMLElement) {
  const symbols: MotionSymbol[] = [spec.x, spec.y, ...(spec.parameters ?? [])];
  const values: Record<string, number> = Object.fromEntries(symbols.map((s) => [s.name, s.value]));
  const constants = spec.constants ?? {};
  const box = { x0: spec.x.min, x1: spec.x.max, y0: spec.y.min, y1: spec.y.max };

  const figure = element("figure", "motion");
  figure.append(element("figcaption", "motion-title", spec.title || "Phase portrait"));
  try {
    const expression = element("div", "motion-expression");
    expression.innerHTML = katex.renderToString(spec.latex?.trim() || `\\dot x = ${spec.dx}, \\quad \\dot y = ${spec.dy}`, {
      throwOnError: false,
      displayMode: true,
    });
    figure.append(expression);
  } catch {
    // shown without it: the portrait below is the point
  }
  let f;
  let g;
  try {
    f = Parser.parse(spec.dx);
    g = Parser.parse(spec.dy);
  } catch {
    figure.append(element("p", "motion-problem", "These expressions could not be plotted."));
    root.append(figure);
    return;
  }

  // (dx/dt, dy/dt) at a point, or null outside the expressions' domain
  const rate = (x: number, y: number): [number, number] | null => {
    try {
      const scope = { ...constants, ...values, [spec.x.name]: x, [spec.y.name]: y };
      const a = Number(f.evaluate(scope));
      const b = Number(g.evaluate(scope));
      return Number.isFinite(a) && Number.isFinite(b) ? [a, b] : null;
    } catch {
      return null;
    }
  };

  const sx = (x: number) => PAD.left + ((x - box.x0) / (box.x1 - box.x0 || 1)) * (W - PAD.left - PAD.right);
  const sy = (y: number) => PAD.top + (1 - (y - box.y0) / (box.y1 - box.y0 || 1)) * (H - PAD.top - PAD.bottom);
  const px = (p: number) => PAD.left + p * (W - PAD.left - PAD.right);
  const py = (p: number) => PAD.top + p * (H - PAD.top - PAD.bottom);

  // one time step, in units of the box: the fastest motion in the box crosses it in 100 steps
  const timeScale = () => {
    let fastest = 0;
    for (let i = 0; i <= 10; i++)
      for (let j = 0; j <= 10; j++) {
        const r = rate(box.x0 + ((box.x1 - box.x0) * i) / 10, box.y0 + ((box.y1 - box.y0) * j) / 10);
        if (r) fastest = Math.max(fastest, Math.abs(r[0]) / (box.x1 - box.x0), Math.abs(r[1]) / (box.y1 - box.y0));
      }
    return fastest > 0 ? 0.01 / fastest : 0.01;
  };

  // the direction field and the streamlines depend on the system and its parameters
  // alone, not on where the start point is: they are drawn when a parameter changes,
  // and not for every frame of the trajectory or every drag of the start point
  let drawnFor: string | null = null;
  const drawField = () => {
    const key = JSON.stringify((spec.parameters ?? []).map((p) => values[p.name]));
    if (key === drawnFor) return;
    drawnFor = key;
    const scale = timeScale();
    field.replaceChildren();
    for (let i = 0; i < ARROWS.x; i++) {
      for (let j = 0; j < ARROWS.y; j++) {
        const gx = box.x0 + ((box.x1 - box.x0) * (i + 0.5)) / ARROWS.x;
        const gy = box.y0 + ((box.y1 - box.y0) * (j + 0.5)) / ARROWS.y;
        const r = rate(gx, gy);
        if (r === null || (r[0] === 0 && r[1] === 0)) continue;
        const u = (r[0] * scale) / (box.x1 - box.x0);
        const v = (r[1] * scale) / (box.y1 - box.y0);
        const length = Math.hypot(u, v) || 1;
        const dx = ((u / length) * 7 * (W - PAD.left)) / W;
        const dy = ((v / length) * 7 * (H - PAD.bottom)) / H;
        const cx = px((i + 0.5) / ARROWS.x);
        const cy = py(1 - (j + 0.5) / ARROWS.y);
        const line = svg("line", "phase-arrow");
        line.setAttribute("x1", String(cx - dx));
        line.setAttribute("y1", String(cy + dy));
        line.setAttribute("x2", String(cx + dx));
        line.setAttribute("y2", String(cy - dy));
        const head = svg("path", "phase-arrow");
        head.setAttribute(
          "d",
          `M${cx + dx},${cy - dy} l${-dx * 0.5 - dy * 0.3},${dy * 0.5 - dx * 0.3} l${-dx * 0.5 + dy * 0.3},${dy * 0.5 + dx * 0.3} z`,
        );
        field.append(line, head);
      }
    }
    // the streamlines: the trajectories from points spread over the box
    streams.replaceChildren();
    for (let i = 0; i < SEEDS.x; i++) {
      for (let j = 0; j < SEEDS.y; j++) {
        const seedX = box.x0 + ((box.x1 - box.x0) * (i + 0.5)) / SEEDS.x;
        const seedY = box.y0 + ((box.y1 - box.y0) * (j + 0.5)) / SEEDS.y;
        const line = svg("path", "phase-stream");
        line.setAttribute(
          "d",
          trajectory(seedX, seedY)
            .map(([px_, py_], k) => `${k ? "L" : "M"}${sx(px_).toFixed(1)},${sy(py_).toFixed(1)}`)
            .join(""),
        );
        streams.append(line);
      }
    }
  };

  // the trajectory from a point: the points it passes through, until it leaves the box
  const trajectory = (x: number, y: number): [number, number][] => {
    const h = timeScale();
    const spanX = box.x1 - box.x0;
    const spanY = box.y1 - box.y0;
    const out: [number, number][] = [[x, y]];
    for (let step = 0; step < STEPS; step++) {
      // Runge-Kutta: two trial steps and a weighted step
      const k1 = rate(x, y);
      if (k1 === null) break;
      const k2 = rate(x + (h * k1[0]) / 2, y + (h * k1[1]) / 2);
      if (k2 === null) break;
      const k3 = rate(x + (h * k2[0]) / 2, y + (h * k2[1]) / 2);
      if (k3 === null) break;
      const k4 = rate(x + h * k3[0], y + h * k3[1]);
      if (k4 === null) break;
      x += (h * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])) / 6;
      y += (h * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])) / 6;
      if (!Number.isFinite(x) || !Number.isFinite(y)) break;
      if (x < box.x0 - spanX || x > box.x1 + spanX || y < box.y0 - spanY || y > box.y1 + spanY) break;
      out.push([x, y]);
    }
    return out;
  };

  // the plot
  const plot = svg("svg", "motion-plot");
  plot.setAttribute("viewBox", `0 0 ${W} ${H}`);
  plot.setAttribute("role", "img");
  const field = svg("g", "phase-field");
  const streams = svg("g", "phase-streams");
  const labels = svg("g");
  const path = svg("path", "motion-curve");
  const startMark = svg("circle", "phase-start");
  startMark.setAttribute("r", "3.5");
  const dot = svg("circle", "motion-dot");
  dot.setAttribute("r", "4.5");
  plot.append(field, streams, labels, path, startMark, dot);

  for (let i = 0; i < 5; i++) {
    for (const [p, text] of [
      [px(i / 4), fmt(box.x0 + ((box.x1 - box.x0) * i) / 4)],
      [py(i / 4), fmt(box.y0 + ((box.y1 - box.y0) * i) / 4)],
    ] as [number, string][]) {
      const tick = svg("text", "motion-tick", text);
      if (text === fmt(box.x0 + ((box.x1 - box.x0) * i) / 4) && i >= 0 && p === px(i / 4)) {
        tick.setAttribute("text-anchor", "middle");
        tick.setAttribute("x", String(p));
        tick.setAttribute("y", String(H - 8));
      } else {
        tick.setAttribute("text-anchor", "end");
        tick.setAttribute("x", String(PAD.left - 6));
        tick.setAttribute("y", String(p + 3));
      }
      labels.append(tick);
    }
  }
  const axisNameX = svg("text", "motion-tick", spec.x.label);
  axisNameX.setAttribute("x", String(W - PAD.right));
  axisNameX.setAttribute("y", String(PAD.top + 8));
  axisNameX.setAttribute("text-anchor", "end");
  const axisNameY = svg("text", "motion-tick", spec.y.label);
  axisNameY.setAttribute("x", String(PAD.left + 4));
  axisNameY.setAttribute("y", String(PAD.top + 8));
  labels.append(axisNameX, axisNameY);

  const readout = element("div", "motion-readout");
  figure.append(readout, plot);

  // the sliders: the start point (its x with the play button), then the parameters
  const list = element("ol", "motion-sliders");
  const xRow = element("li", "motion-slider");
  const play = element("button", "motion-play", "▶");
  play.type = "button";
  play.title = `Follow the trajectory from this ${spec.x.label}`;
  xRow.append(play);
  list.append(xRow);
  let played = 0; // 0..1 of the trajectory drawn while playing
  let raf: number | null = null;
  let last: number | null = null;
  let points: [number, number][] = [];

  const draw = () => {
    const x = values[spec.x.name];
    const y = values[spec.y.name];

    drawField();

    // the start point's trajectory, as far as it has been played
    points = trajectory(x, y);
    const shown = points.slice(0, Math.max(1, Math.ceil(points.length * played)));
    path.setAttribute("d", shown.map(([px_, py_], k) => `${k ? "L" : "M"}${sx(px_).toFixed(1)},${sy(py_).toFixed(1)}`).join(""));
    const clip = (p: number, low: number, high: number) => Math.max(low, Math.min(high, p));
    startMark.setAttribute("cx", String(sx(x)));
    startMark.setAttribute("cy", String(sy(y)));
    const [ex, ey] = shown[shown.length - 1];
    dot.style.display = played === 0 ? "none" : "";
    dot.setAttribute("cx", String(clip(sx(ex), PAD.left, W - PAD.right)));
    dot.setAttribute("cy", String(clip(sy(ey), PAD.top, H - PAD.bottom)));
    const rests = points.length < STEPS ? "comes to rest" : "leaves the picture";
    readout.textContent = `from (${fmt(x)}, ${fmt(y)}): ${played < 1 ? "…" : `${points.length} steps, then ${rests}`} at (${fmt(ex)}, ${fmt(ey)})`;
    for (const item of list.children) {
      const row = item as HTMLElement;
      const symbol = symbols[Number(row.dataset.index)];
      if (!symbol) continue;
      row.querySelector("output")!.textContent = fmt(values[symbol.name]);
      (row.querySelector("input") as HTMLInputElement).value = String(values[symbol.name]);
    }
  };

  symbols.forEach((symbol, index) => {
    const row = index === 0 ? xRow : element("li", "motion-slider");
    row.dataset.index = String(index);
    if (index !== 0) row.append(element("span", "motion-play"));
    const label = element("label", "motion-label");
    label.htmlFor = `phase-${symbol.name}`;
    const name = element("span", "motion-name", symbol.label);
    const output = element("output");
    const input = element("input");
    input.type = "range";
    input.id = `phase-${symbol.name}`;
    input.min = String(symbol.min);
    input.max = String(symbol.max);
    input.step = String((symbol.max - symbol.min) / 200);
    input.setAttribute("aria-label", symbol.label);
    input.addEventListener("input", () => {
      stop();
      values[symbol.name] = Number(input.value);
      draw();
    });
    label.append(name, output);
    row.append(label, input);
    if (index !== 0) list.append(row);
  });
  figure.append(list);
  root.append(figure);

  const setButton = (running: boolean) => {
    play.textContent = running ? "❚❚" : "▶";
    play.setAttribute("aria-pressed", String(running));
  };
  const stop = () => {
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
    last = null;
    setButton(false);
  };
  const step = (now: number) => {
    if (last !== null) played = (played + (now - last) / (RUN_SECONDS * 1000)) % 1;
    last = now;
    draw();
    raf = requestAnimationFrame(step);
  };
  play.addEventListener("click", () => {
    if (raf !== null) stop();
    else {
      played = 0.001;
      setButton(true);
      raf = requestAnimationFrame(step);
    }
  });

  draw();
  stop();
}
