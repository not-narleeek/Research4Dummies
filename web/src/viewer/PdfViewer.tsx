import { useEffect, useRef, useState } from "react";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy, PageViewport } from "pdfjs-dist";
import { TextLayer } from "pdfjs-dist";
// Vite ?url import so the worker bundles and resolves at runtime.
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import {
  fetchPageBlocks,
  pushReaderState,
  setProgress,
  type Book,
  type Capture,
  type Highlight,
  type PageBlock,
  type Quad,
} from "../lib/api";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

type Mode = "single" | "double";
const ZOOM_STEP = 1.2;
const PAGE_PAD = 16; // padding around pages inside the scroll area
const PROGRESS_DELAY = 300; // ms of quiet after a page change before saving where the reader is
const FLASH_MS = 1600; // how long a jumped-to highlight stands out
const HOVER_SLOP = 2; // page points around a text block that still count as on it

const FIGURE_QUOTE = "[Figure]"; // a figure that holds no text

const clampPage = (page: number, pageCount: number) =>
  Math.max(1, Math.min(page, Math.max(pageCount, 1)));

/** Where the reader asked to be taken: a page, and the highlight to point out on it. */
// where the sidebar asks the viewer to go: a page, and the note on it to point out (an
// answer kept on no note has a page only)
export type Jump = { page: number; highlightId?: string; nonce: number };

type Props = {
  book: Book;
  highlights: Highlight[];
  /** The passage just selected, waiting to be saved or cancelled. */
  pending: { page: number; quads: Quad[] } | null;
  jump: Jump | null;
  onCapture: (capture: Capture) => void;
  onLibrary: () => void;
  onOpenFile: () => void;
  /** The page shown, whenever it changes. */
  onPage?: (page: number) => void;
};

type Mark = { quads: Quad[]; className: string; id?: string };

/** A page's blocks with their boxes moved from the unrotated page into the page as
 * it is laid out: page points from its top-left, so they hold at any zoom. */
type Hoverable = Omit<PageBlock, "bbox" | "lines"> & { bbox: Quad; lines: Quad[] };

function toLaidOut([x, y, w, h]: Quad, layout: PageViewport): Quad {
  // the unflipped viewport's matrix maps the page's top-left frame (y down, as
  // the blocks are) onto the page as laid out, the page's rotation included
  const [a, b, c, d, e, f] = layout.transform;
  const corner = (px: number, py: number): [number, number] => [
    (a * px + c * py + e) / layout.scale,
    (b * px + d * py + f) / layout.scale,
  ];
  const [x0, y0] = corner(x, y);
  const [x1, y1] = corner(x + w, y + h);
  return [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)];
}

/** The block the point rests on: a figure before the text, then the smallest one. */
function blockAt(blocks: Hoverable[], x: number, y: number): Hoverable | null {
  let found: Hoverable | null = null;
  let area = Infinity;
  let figure = false;
  for (const block of blocks) {
    const [bx, by, bw, bh] = block.bbox;
    const slop = block.kind === "text" ? HOVER_SLOP : 0;
    if (x < bx - slop || x > bx + bw + slop || y < by - slop || y > by + bh + slop) continue;
    if (figure && block.kind !== "figure") continue;
    figure ||= block.kind === "figure";
    if (bw * bh < area) {
      found = block;
      area = bw * bh;
    }
  }
  return found;
}


export default function PdfViewer({
  book,
  highlights,
  pending,
  jump,
  onCapture,
  onLibrary,
  onOpenFile,
  onPage,
}: Props) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(() => clampPage(book.last_page ?? 1, book.page_count));
  const [mode, setMode] = useState<Mode>("single");
  const [zoom, setZoom] = useState(1.0); // relative to fit-width
  const [containerWidth, setContainerWidth] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [flashId, setFlashId] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const renderTasksRef = useRef<pdfjs.RenderTask[]>([]);
  const viewports = useRef(new WeakMap<HTMLElement, PageViewport>());
  // the same viewports unflipped: their matrix takes the top-left frame the
  // server's blocks are in (the rendering viewport flips y, as PDF has it up)
  const layouts = useRef(new WeakMap<HTMLElement, PageViewport>());
  // what the pointer can rest on, per page element: the page's blocks once laid out
  const hoverable = useRef(new WeakMap<HTMLElement, Hoverable[]>());
  const hoverBoxes = useRef(new WeakMap<HTMLElement, HTMLElement>());
  const resting = useRef(new WeakMap<HTMLElement, Hoverable | undefined>());
  const blocksOfPage = useRef(new Map<number, Promise<PageBlock[]>>());
  // page | mode | zoom | width of the pages now on stage, and whether a render is under way
  const painted = useRef("");
  const rendering = useRef(false);
  const flashTimer = useRef<number>(undefined);

  const pageCount = book.page_count;
  const pageStep = mode === "double" ? 2 : 1;

  // Track container width for fit-width scaling.
  // Re-runs when loading/error resolve: the scroll container only exists in
  // the loaded tree, and this effect must not bail out permanently on mount.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setContainerWidth(el.clientWidth));
    ro.observe(el);
    setContainerWidth(el.clientWidth);
    return () => ro.disconnect();
  }, [loading, error]);

  // Load the document once. The app remounts the viewer per book (key={book.id}),
  // so a book that is opened again starts from its saved page.
  useEffect(() => {
    let cancelled = false;
    let loaded: PDFDocumentProxy | null = null;
    (async () => {
      try {
        const d = await pdfjs.getDocument(book.file_url).promise;
        if (cancelled) {
          void d.destroy();
          return;
        }
        loaded = d;
        setDoc(d);
      } catch (e) {
        if (cancelled) return;
        setError(
          book.missing
            ? "The file for this book has moved or been deleted."
            : e instanceof Error
              ? e.message
              : String(e),
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      void loaded?.destroy();
    };
  }, [book.file_url, book.missing]);

  // Save where the reader is, so the book reopens on this page.
  useEffect(() => {
    const t = setTimeout(() => {
      void setProgress(book.id, page).catch(() => undefined);
    }, PROGRESS_DELAY);
    return () => clearTimeout(t);
  }, [book.id, page]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    onPage?.(page);
  }, [page]);

  // Debounced reader-state reporting per contract.
  useEffect(() => {
    const t = setTimeout(() => {
      void pushReaderState({
        page,
        page_count: book.page_count,
        zoom,
        mode,
        title: book.title,
      }).catch(() => undefined);
    }, 150);
    return () => clearTimeout(t);
  }, [book, page, mode, zoom]);

  // A note was clicked in the sidebar: go to its page and point the passage out.
  useEffect(() => {
    if (!jump) return;
    setPage(clampPage(jump.page, pageCount));
    setFlashId(jump.highlightId ?? null);
  }, [jump, pageCount]);

  useEffect(() => () => window.clearTimeout(flashTimer.current), []);

  // Keyboard arrows; ignore while typing in inputs.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return;
      if (e.key === "ArrowLeft") setPage((p) => clampPage(p - pageStep, pageCount));
      else if (e.key === "ArrowRight") setPage((p) => clampPage(p + pageStep, pageCount));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pageStep, pageCount]);

  /** Draw this page's highlights (saved ones, the pending one) over its canvas. */
  const paintHighlights = (pageEl: HTMLElement) => {
    const viewport = viewports.current.get(pageEl);
    if (!viewport) return;
    pageEl.querySelector(".highlight-layer")?.remove();
    const layer = document.createElement("div");
    layer.className = "highlight-layer";
    const num = Number(pageEl.dataset.page);
    const marks: Mark[] = highlights
      .filter((h) => h.page === num)
      .map((h) => ({ quads: h.quads, className: "highlight", id: h.id }));
    if (pending && pending.page === num) {
      marks.push({ quads: pending.quads, className: "highlight highlight-pending" });
    }
    for (const mark of marks) {
      for (const [x, y, w, h] of mark.quads) {
        const el = document.createElement("div");
        el.className =
          mark.id !== undefined && mark.id === flashId
            ? `${mark.className} highlight-flash`
            : mark.className;
        if (mark.id !== undefined) el.dataset.id = mark.id;
        el.style.left = `${x * viewport.scale}px`;
        el.style.top = `${y * viewport.scale}px`;
        el.style.width = `${w * viewport.scale}px`;
        el.style.height = `${h * viewport.scale}px`;
        layer.appendChild(el);
      }
    }
    pageEl.appendChild(layer);
  };

  /** Bring the flashed highlight into view, then let it settle back after FLASH_MS. */
  const revealFlash = (stageEl: HTMLElement) => {
    if (!flashId) return;
    stageEl.querySelector(".highlight-flash")?.scrollIntoView({ block: "center" });
    window.clearTimeout(flashTimer.current);
    flashTimer.current = window.setTimeout(() => {
      stageEl.querySelectorAll(".highlight-flash").forEach((el) => {
        el.classList.remove("highlight-flash");
      });
      setFlashId(null);
    }, FLASH_MS);
  };

  /** The page's blocks, fetched once per page whatever the zoom. A fetch that
   * failed is not kept: the next time the page is laid out asks again. */
  const blocksOf = (num: number) => {
    let blocks = blocksOfPage.current.get(num);
    if (!blocks) {
      blocks = fetchPageBlocks(book.id, num).then(
        (page) => page.blocks,
        () => [], // for now: this page simply has nothing to rest on
      );
      blocksOfPage.current.set(num, blocks);
      void blocks.then((loaded) => {
        if (!loaded) blocksOfPage.current.delete(num);
      });
    }
    return blocks;
  };

  /** The page element under the pointer; null off every page. */
  const pointedAt = (target: EventTarget | null) => {
    const pageEl = target instanceof Element ? target.closest<HTMLElement>(".viewer-page") : null;
    const viewport = pageEl && viewports.current.get(pageEl);
    if (!pageEl || !viewport) return null;
    return pageEl;
  };

  // The pointer resting on a block outlines it; a click keeps it as a capture,
  // shown back as a pending highlight that holds at any zoom.
  const hover = (e: React.MouseEvent) => {
    const at = pointedAt(e.target);
    if (!at) return;
    const pageEl = at;
    const box = hoverBoxes.current.get(pageEl);
    const viewport = viewports.current.get(pageEl);
    if (!box || !viewport) return;
    const rect = pageEl.getBoundingClientRect();
    const block = blockAt(
      hoverable.current.get(pageEl) ?? [],
      (e.clientX - rect.left) / viewport.scale,
      (e.clientY - rect.top) / viewport.scale,
    );
    resting.current.set(pageEl, block ?? undefined);
    box.hidden = !block;
    if (!block) return;
    const [x, y, w, h] = block.bbox;
    box.style.left = `${x * viewport.scale}px`;
    box.style.top = `${y * viewport.scale}px`;
    box.style.width = `${w * viewport.scale}px`;
    box.style.height = `${h * viewport.scale}px`;
  };

  const leave = () => {
    for (const pageEl of stageRef.current?.querySelectorAll<HTMLElement>(".viewer-page") ?? []) {
      const box = hoverBoxes.current.get(pageEl);
      if (box) box.hidden = true;
      resting.current.set(pageEl, undefined);
    }
  };

  const click = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    const pageEl = pointedAt(e.target);
    const block = pageEl && resting.current.get(pageEl);
    if (!pageEl || !block) return;
    const figure = block.kind === "figure";
    onCapture({
      page: Number(pageEl.dataset.page),
      quads: figure ? [block.bbox] : block.lines,
      quote: block.text || (figure ? FIGURE_QUOTE : ""),
      figure: figure || undefined,
    });
  };

  // Render the visible page(s) + text layer + highlights.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!doc || containerWidth <= 0 || !stageEl) return;

    const geometry = `${page}|${mode}|${zoom}|${containerWidth}`;
    const settled = geometry === painted.current && !rendering.current;
    if (settled && stageEl.querySelector(".viewer-page")) {
      // Only the overlays changed (a capture pending or saved, a jump): the pages stay.
      for (const pageEl of stageEl.querySelectorAll<HTMLElement>(".viewer-page")) {
        paintHighlights(pageEl);
      }
      revealFlash(stageEl);
      return;
    }
    painted.current = geometry;
    rendering.current = true;

    let cancelled = false;
    for (const task of renderTasksRef.current) task.cancel();
    renderTasksRef.current = [];
    stageEl.replaceChildren();

    const run = async () => {
      try {
        const pages =
          mode === "double" && page + 1 <= book.page_count ? [page, page + 1] : [page];

        // Fit-width base scale from the first displayed page; in double mode
        // both pages must fit the same width.
        const probe = await doc.getPage(pages[0]);
        if (cancelled) return; // a newer render may have superseded this run
        const base =
          (containerWidth - PAGE_PAD * 2) /
          (probe.getViewport({ scale: 1 }).width * pages.length);
        const scale = base * zoom;

        for (const num of pages) {
          if (cancelled) return;
          const pdfPage = num === pages[0] ? probe : await doc.getPage(num);
          if (cancelled) return;
          const viewport = pdfPage.getViewport({ scale });

          const pageEl = document.createElement("div");
          pageEl.className = "viewer-page";
          pageEl.dataset.page = String(num);
          pageEl.style.width = `${viewport.width}px`;
          pageEl.style.height = `${viewport.height}px`;
          pageEl.style.setProperty("--scale-factor", String(scale));
          viewports.current.set(pageEl, viewport);
          layouts.current.set(
            pageEl,
            pdfPage.getViewport({ scale, dontFlip: true }),
          );

          const canvas = document.createElement("canvas");
          const dpr = Math.min(window.devicePixelRatio || 1, 2);
          canvas.width = Math.floor(viewport.width * dpr);
          canvas.height = Math.floor(viewport.height * dpr);
          canvas.style.width = `${viewport.width}px`;
          canvas.style.height = `${viewport.height}px`;
          pageEl.appendChild(canvas);

          paintHighlights(pageEl);
          stageEl.appendChild(pageEl);

          const renderTask = pdfPage.render({
            canvas,
            viewport,
            transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
          });
          renderTasksRef.current.push(renderTask);
          await renderTask.promise;
          if (cancelled) return;

          const textDiv = document.createElement("div");
          textDiv.className = "textLayer";
          pageEl.appendChild(textDiv);
          const tl = new TextLayer({
            textContentSource: pdfPage.streamTextContent(),
            container: textDiv,
            viewport,
          });
          await tl.render();
          if (cancelled) return;
          textDiv.style.width = `${viewport.width}px`;
          textDiv.style.height = `${viewport.height}px`;

          const hoverBox = document.createElement("div");
          hoverBox.className = "hover-box";
          hoverBox.hidden = true;
          pageEl.appendChild(hoverBox);
          hoverBoxes.current.set(pageEl, hoverBox);
          void blocksOf(num).then((blocks) => {
            if (cancelled || !pageEl.isConnected) return;
            const layout = layouts.current.get(pageEl);
            if (!layout) return;
            const laid = blocks.map((block) => ({
              ...block,
              bbox: toLaidOut(block.bbox, layout),
              lines: block.lines.map((line) => toLaidOut(line, layout)),
            }));
            hoverable.current.set(pageEl, laid);
          });
        }
        rendering.current = false;
        revealFlash(stageEl);
      } catch (e) {
        // RenderingCancelledException — ignore.
        if (!cancelled && !(e instanceof Error && e.name === "RenderingCancelledException")) {
          setError(e instanceof Error ? e.message : String(e));
        }
      }
    };
    void run();

    return () => {
      cancelled = true;
    };
  }, [doc, book, page, mode, zoom, containerWidth, highlights, pending, jump]);

  if (loading) return <div className="viewer-status">Loading document…</div>;
  if (error)
    return (
      <div className="viewer-status viewer-error">
        {error}{" "}
        <button className="viewer-nav" onClick={onLibrary}>
          Library
        </button>
        <button className="viewer-nav" onClick={() => location.reload()}>
          Retry
        </button>
      </div>
    );
  if (!doc) return null;

  const zoomPct = Math.round(zoom * 100);

  return (
    <div className="viewer-root">
      <div className="viewer-bar">
        <button className="viewer-nav" onClick={onLibrary} title="Back to the library">
          Library
        </button>
        <span className="viewer-title" title={book.title}>
          {book.title}
          {book.author && <span className="viewer-author"> · {book.author}</span>}
        </span>
        <span className="viewer-indicator mono">
          p. {page} of {pageCount}
        </span>
        <span className="viewer-controls">
          <button
            onClick={() => setPage(clampPage(page - pageStep, pageCount))}
            title="Previous page"
          >
            ←
          </button>
          <span className="mono">{mode}</span>
          <button
            onClick={() => setPage(clampPage(page + pageStep, pageCount))}
            title="Next page"
          >
            →
          </button>
          <button
            onClick={() => setMode((m) => (m === "single" ? "double" : "single"))}
            title="Toggle page mode"
          >
            {mode === "single" ? "2-up" : "1-up"}
          </button>
          <button onClick={() => setZoom((z) => Math.max(0.25, z / ZOOM_STEP))} title="Zoom out">
            −
          </button>
          <span className="mono">{zoomPct}%</span>
          <button onClick={() => setZoom((z) => Math.min(6, z * ZOOM_STEP))} title="Zoom in">
            +
          </button>
          <button onClick={() => setZoom(1)} title="Fit width">
            fit
          </button>
        </span>
        <button className="viewer-nav" onClick={onOpenFile} title="Open another PDF">
          Open…
        </button>
      </div>
      <div
        className="viewer-scroll"
        ref={scrollRef}
        onMouseMove={hover}
        onMouseLeave={leave}
        onClick={click}
      >
        <div className="viewer-stage" ref={stageRef} data-mode={mode} />
      </div>
    </div>
  );
}
