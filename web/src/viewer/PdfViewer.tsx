import { useCallback, useEffect, useRef, useState } from "react";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { TextLayer } from "pdfjs-dist";
// Vite ?url import so the worker bundles and resolves at runtime.
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { fetchCurrentBook, pushReaderState, type Book, type ReaderState } from "../lib/api";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

type Mode = "single" | "double";
const ZOOM_STEP = 1.2;
const PAGE_PAD = 16; // padding around pages inside the scroll area

export default function PdfViewer() {
  const [book, setBook] = useState<Book | null>(null);
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<Mode>("single");
  const [zoom, setZoom] = useState(1.0); // relative to fit-width
  const [containerWidth, setContainerWidth] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const scrollRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const renderTasksRef = useRef<pdfjs.RenderTask[]>([]);

  const pageCount = book?.page_count ?? 0;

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

  // Load the document once.
  useEffect(() => {
    let cancelled = false;
    let loaded: PDFDocumentProxy | null = null;
    (async () => {
      try {
        const b = await fetchCurrentBook();
        if (cancelled) return;
        setBook(b);
        const d = await pdfjs.getDocument(b.file_url).promise;
        if (cancelled) {
          void d.destroy();
          return;
        }
        loaded = d;
        setDoc(d);
        setPage(1);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      void loaded?.destroy();
    };
  }, []);

  // Debounced reader-state reporting per contract.
  useEffect(() => {
    if (!book) return;
    const t = setTimeout(() => {
      const state: ReaderState = {
        page,
        page_count: book.page_count,
        zoom,
        mode,
        title: book.title,
      };
      void pushReaderState(state).catch(() => undefined);
    }, 150);
    return () => clearTimeout(t);
  }, [book, page, mode, zoom]);

  const clampPage = useCallback(
    (p: number) => Math.max(1, Math.min(p, Math.max(pageCount, 1))),
    [pageCount],
  );

  const navigate = useCallback(
    (delta: number) => {
      const step = mode === "double" ? delta * 2 : delta;
      setPage((p) => clampPage(p + step));
    },
    [mode, clampPage],
  );

  // Keyboard arrows; ignore while typing in inputs.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return;
      if (e.key === "ArrowLeft") navigate(-1);
      else if (e.key === "ArrowRight") navigate(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);

  // Render the visible page(s) + text layer.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!doc || !book || containerWidth <= 0 || !stageEl) return;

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
          pageEl.style.width = `${viewport.width}px`;
          pageEl.style.height = `${viewport.height}px`;
          pageEl.style.setProperty("--scale-factor", String(scale));

          const canvas = document.createElement("canvas");
          const dpr = Math.min(window.devicePixelRatio || 1, 2);
          canvas.width = Math.floor(viewport.width * dpr);
          canvas.height = Math.floor(viewport.height * dpr);
          canvas.style.width = `${viewport.width}px`;
          canvas.style.height = `${viewport.height}px`;
          pageEl.appendChild(canvas);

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
          textDiv.style.width = `${viewport.width}px`;
          textDiv.style.height = `${viewport.height}px`;
        }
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
  }, [doc, book, page, mode, zoom, containerWidth]);

  if (loading) return <div className="viewer-status">Loading document…</div>;
  if (error)
    return (
      <div className="viewer-status viewer-error">
        {error}{" "}
        <button onClick={() => location.reload()}>Retry</button>
      </div>
    );
  if (!book || !doc) return null;

  const zoomPct = Math.round(zoom * 100);

  return (
    <div className="viewer-root">
      <div className="viewer-bar">
        <span className="viewer-title">{book.title}</span>
        <span className="viewer-indicator mono">
          p. {page} of {book.page_count}
        </span>
        <span className="viewer-controls">
          <button onClick={() => setPage(clampPage(page - (mode === "double" ? 2 : 1)))} title="Previous page">
            ←
          </button>
          <span className="mono">{mode}</span>
          <button onClick={() => setPage(clampPage(page + (mode === "double" ? 2 : 1)))} title="Next page">
            →
          </button>
          <button onClick={() => setMode((m) => (m === "single" ? "double" : "single"))} title="Toggle page mode">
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
      </div>
      <div className="viewer-scroll" ref={scrollRef}>
        <div className="viewer-stage" ref={stageRef} data-mode={mode} />
      </div>
    </div>
  );
}
