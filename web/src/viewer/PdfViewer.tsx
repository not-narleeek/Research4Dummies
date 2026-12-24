import { useEffect, useRef, useState } from "react";
import { READONLY } from "../lib/readonly";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy, PageViewport } from "pdfjs-dist";
import { TextLayer } from "pdfjs-dist";
// Vite ?url import so the worker bundles and resolves at runtime.
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import {
  equationIn,
  fetchPageBlocks,
  FIGURE_QUOTE,
  EQUATION_QUOTE,
  pushReaderState,
  selectionText,
  setProgress,
  workedNote,
  type Answer,
  type Book,
  type Capture,
  type Connection,
  type Highlight,
  type PageBlock,
  type Quad,
} from "../lib/api";
import NotePopover from "./NotePopover";
import type { ArtifactState, ArtifactType } from "../panels/Artifacts";
import Icon from "../Icon";

/** A formula set inside a sentence, as laid out on its page: what the pointer rests
 * on by itself, apart from the sentence around it. */
type Inline = { box: Quad; text: string };

/** Whether two boxes share a row: their overlap is most of the shorter one's height. */
const sameRow = (a: Quad, b: Quad) =>
  Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1]) >= 0.5 * Math.min(a[3], b[3]);

/** How much of a box lies over the page's inline formulas: the share of its width
 * on the rows they are set in, 0 when none. */
const mathCover = (r: Quad, inlines: Inline[]) => {
  let covered = 0;
  for (const { box } of inlines) {
    if (sameRow(r, box)) covered += Math.max(0, Math.min(r[0] + r[2], box[0] + box[2]) - Math.max(r[0], box[0]));
  }
  return r[2] > 0 ? Math.min(1, covered / r[2]) : 0;
};

const INLINE_MIN_CHARS = 3; // a formula's characters a selection must hold to be one
const MATH_RATIO = 0.7; // the share of a selection's characters set as formulas that makes it one
const MATH_SNIPPET_WORDS = 3; // words of prose a short selection may hold around a whole formula

/** What the reader dragged over: a formula, or text. A selection inside one formula
 * is that formula; so is one mostly of formulas; so is a few words around a whole
 * one. A sentence with formulas in it is text: its words are the better part of it. */
function selectionKind(sel: Selection, pageEl: HTMLElement, scale: number, inlines: Inline[]): "text" | "math" {
  const page = pageEl.getBoundingClientRect();
  const toPage = (r: DOMRect): Quad => [
    (r.left - page.left) / scale,
    (r.top - page.top) / scale,
    r.width / scale,
    r.height / scale,
  ];
  const range = sel.getRangeAt(0);
  const picked: Quad[] = [...range.getClientRects()].filter((r) => r.width > 0).map(toPage);
  if (!picked.length || !inlines.length) return "text";
  const whole = union(picked);
  const slack = 1.5;
  if (inlines.some(({ box }) => whole[0] >= box[0] - slack && whole[1] >= box[1] - slack &&
    whole[0] + whole[2] <= box[0] + box[2] + slack && whole[1] + whole[3] <= box[1] + box[3] + slack)) {
    return "math";
  }
  // each piece of text in the selection: how much of it is read, and how much of that lies over a formula
  const words = (text: string) => (text.match(/[A-Za-z]{3,}/g) ?? []).length;
  const totalWords = words(sel.toString());
  const probe = document.createRange();
  const part = document.createRange();
  const walker = document.createTreeWalker(range.commonAncestorContainer, NodeFilter.SHOW_TEXT);
  let chars = 0;
  let math = 0;
  let mathWords = 0;
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    if (!range.intersectsNode(node) || node.data.trim() === "") continue;
    probe.selectNodeContents(node);
    const box = probe.getBoundingClientRect();
    if (!box.width) continue;
    if (mathCover(toPage(box), inlines) >= 0.9) mathWords += words(node.data);
    const from = node === range.startContainer ? range.startOffset : 0;
    const to = node === range.endContainer ? range.endOffset : node.data.length;
    part.setStart(node, from);
    part.setEnd(node, to);
    for (const r of part.getClientRects()) {
      if (r.width <= 0) continue;
      const share = (r.width / box.width) * node.data.length;
      chars += share;
      math += share * mathCover(toPage(r), inlines);
    }
  }
  const ratio = chars > 0 ? math / chars : 0;
  const proseWords = totalWords - mathWords;
  return ratio >= MATH_RATIO || (proseWords <= MATH_SNIPPET_WORDS && math >= INLINE_MIN_CHARS && ratio > 0.2)
    ? "math"
    : "text";
}

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

type Mode = "single" | "double" | "continuous";
const ZOOM_STEP = 1.2;
const PAGE_PAD = 16; // padding around pages inside the scroll area
const PROGRESS_DELAY = 300; // ms of quiet after a page change before saving where the reader is
const RESIZE_SETTLE_MS = 120; // ms of a width standing still before the pages are laid out for it
const FLASH_MS = 1600; // how long a jumped-to highlight stands out

/** The page mode the bar's button switches to from each one, as the button reads it. */
const NEXT_MODE: Record<Mode, { mode: Mode; label: string; title: string }> = {
  single: { mode: "double", label: "2-up", title: "Switch to two pages" },
  double: { mode: "continuous", label: "Scroll", title: "Switch to a continuous scroll" },
  continuous: { mode: "single", label: "1-up", title: "Switch to one page" },
};

// the continuous mode: how far past the viewport, in its heights, a page is drawn, and
// how much further it stays drawn once it is, so one at the edge does not flicker
const DRAW_BEYOND = 0.5;
const KEEP_BEYOND = 1.5;
/** The continuous mode's keys, and how far each scrolls the viewport, in its heights. */
const SCROLL_KEYS: Record<string, number> = { ArrowDown: 0.15, ArrowUp: -0.15, PageDown: 0.9, PageUp: -0.9 };

const clampPage = (page: number, pageCount: number) =>
  Math.max(1, Math.min(page, Math.max(pageCount, 1)));

/** Where the reader asked to be taken: a page, and the highlight to point out on it. */
// where the notes ask the viewer to go: a page, and the note on it to point out (an
// answer kept on no note has a page only)
export type Jump = { page: number; highlightId?: string; nonce: number };

/** What the reader asks of the agent from the page, over a passage. */
export type MenuAction = "explain" | "visualize" | "connect";

type Props = {
  book: Book;
  /** The page mode to open in, from the reader's preferences; the toolbar toggles it from there. */
  initialMode?: Mode;
  highlights: Highlight[];
  /** The passage just selected, waiting to be saved or cancelled. */
  pending: { page: number; quads: Quad[] } | null;
  jump: Jump | null;
  /** An agent is in use: the page offers what it can do with a passage. */
  agent: boolean;
  /** The answers and connections kept as cards: a passage's are shown over it. */
  answers: Answer[];
  connections: Connection[];
  artifactState: ArtifactState;
  /** Ask the agent for an artifact of a kept note (its tab on the hovercard). */
  onRun: ((type: ArtifactType, highlight: Highlight) => void) | undefined;
  /** Open the agent on a kept note, for a question of the reader's own. */
  onAsk: ((highlight: Highlight) => void) | undefined;
  onDeleteAnswer: (answer: Answer) => void;
  onCapture: (capture: Capture) => void;
  /** Have the agent explain or visualize a passage, or find its connections. */
  onMenuAction: (action: MenuAction, capture: Capture) => void;
  /** Show a note's card in the notes drawer, as well as on the page. */
  onOpenNote: (highlight: Highlight) => void;
  /** Put the reader's comment on a kept note, in place of the one it had; the note as it now is. */
  onComment: (highlight: Highlight, thought: string) => Promise<Highlight>;
  onDeleteConnection: (connection: Connection) => void;
  onLibrary: () => void;
  onOpenFile: () => void;
  /** The sheet laid over the page, and how it is opened and closed. */
  sheet: "agent" | "settings" | null;
  onSheet: (sheet: "agent" | "settings" | null) => void;
  /** The notes drawer: how many notes there are, whether it is open, and how it is toggled. */
  notesCount: number;
  notesOpen: boolean;
  onNotes: () => void;
  /** The page shown, whenever it changes. */
  onPage?: (page: number) => void;
};

type Mark = { quads: Quad[]; className: string; id?: string };

/** A page's blocks with their boxes moved from the unrotated page into the page as
 * it is laid out: page points from its top-left, so they hold at any zoom. */
type Hoverable = Omit<PageBlock, "bbox" | "lines"> & { bbox: Quad; lines: Quad[] };

/** What the pointer rests on, once it has rested a moment: a passage to act on (a
 * block of the page, or the text just selected), or a note already kept of what is
 * under it, whose menu opens its card. `box` is outlined, `line` is under the pointer. */
type Target =
  | {
      key: string;
      kind: "menu";
      page: number;
      block: Hoverable | null; // null for a selection of text
      blockKind: "text" | "figure" | "math"; // what the passage is, a selection's being text
      selection?: Quad[]; // the text the reader dragged over, one box per line
      box: Quad;
      line: Quad;
    }
  | { key: string; kind: "info"; page: number; highlight: Highlight; box: Quad; line: Quad };

/** A float over the page: what it is shown for and where. A pinned one (a text
 * selection's) stays until it is used or dismissed, wherever the pointer goes. The
 * menus, a passage's and a kept note's, sit over the pointer's line. A note's card has
 * no spot: it is centered in the viewport, and stays until dismissed. */
type Floater = { target: Target; spot: Spot | null; pinned: boolean };

/** What a float's buttons keep: a block of the page, or a selection of text or of a formula. */
type Kept = {
  block: Hoverable | null;
  page: number;
  selection?: Quad[];
  kind?: "text" | "math" | "figure"; // a selection's: what its float took it to be
};

/** Where a float is put: centered on `x` (in the viewer root's frame), over the line
 * the pointer rests on, or under the passage when there is no room over it; `room`
 * is how much of it fits. */
type Spot = { x: number; y: number; below: boolean; room: number };

/** A page laid out on the stage, and the render still running for it, if any. */
type Mounted = { el: HTMLElement; task: pdfjs.RenderTask | null };

/** The continuous mode: the pages to have drawn, and the wider band they stay drawn in. */
type Drawn = { draw: [number, number]; keep: [number, number] } | null;

/** Where the reader is in the continuous mode, as the page under the top of the
 * viewport and how far into it that top lies: a place to come back to after a change
 * of zoom or width. */
type Place = { page: number; into: number };

const MENU_HALF_WIDTH = 180; // half of the widest float, to keep it on the page
const DWELL_MS = 250; // how long the pointer rests before the float opens
const JUMP_SCROLL_MS = 300; // scroll events in this window are the app's own, not the reader's
const SAME_NOTE_PT = 4; // how far (page points) a selection's box may lie from its note's
const GRACE_MS = 300; // how long a shown float outlives the pointer leaving it
const COOLDOWN_MS = 400; // after a float is dismissed, the pointer rests anew before one opens
const FLOAT_GAP = 8;
const NEAR_PT = 6; // how far (page points) the pointer may be over the leading and still rest on a line

const contains = ([x, y, w, h]: Quad, px: number, py: number) =>
  px >= x && px <= x + w && py >= y && py <= y + h;

const union = (quads: Quad[]): Quad => {
  const x0 = Math.min(...quads.map((q) => q[0]));
  const y0 = Math.min(...quads.map((q) => q[1]));
  return [
    x0,
    y0,
    Math.max(...quads.map((q) => q[0] + q[2])) - x0,
    Math.max(...quads.map((q) => q[1] + q[3])) - y0,
  ];
};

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

/** The block the point rests on: an equation or a figure before the text; of two
 * that overlap, the smaller one. Text is not one: it is selected by dragging. */
function blockAt(blocks: Hoverable[], x: number, y: number): Hoverable | null {
  let found: Hoverable | null = null;
  let area = Infinity;
  for (const block of blocks) {
    const [bx, by, bw, bh] = block.bbox;
    if (x < bx || x > bx + bw || y < by || y > by + bh) continue;
    if (bw * bh < area) {
      found = block;
      area = bw * bh;
    }
  }
  return found;
}

/** The page the reader's selection starts on; null when it is not over a page's text. */
function selectedPage(sel: Selection): HTMLElement | null {
  const node: Node | null | undefined = sel.anchorNode;
  const el = node instanceof Element ? node : node?.parentElement ?? null;
  const pageEl = el?.closest<HTMLElement>(".viewer-page") ?? null;
  return pageEl?.querySelector(".textLayer")?.contains(el) ? pageEl : null;
}

/** The selection's boxes on its page, in page points: the pieces the text layer
 * cuts a line into are one box per line, and nothing outside the page is kept. */
function selectionQuads(sel: Selection, pageEl: HTMLElement, scale: number): Quad[] {
  const page = pageEl.getBoundingClientRect();
  const boxes: Quad[] = [];
  for (const r of sel.getRangeAt(0).getClientRects()) {
    const x = Math.max(r.left, page.left);
    const y = Math.max(r.top, page.top);
    const right = Math.min(r.right, page.right);
    const bottom = Math.min(r.bottom, page.bottom);
    if (right - x > 1 && bottom - y > 1) boxes.push([x, y, right - x, bottom - y]);
  }
  boxes.sort((a, b) => a[1] - b[1]);
  const lines: Quad[] = [];
  for (const box of boxes) {
    const last = lines[lines.length - 1];
    const overlap = last && Math.min(last[1] + last[3], box[1] + box[3]) - Math.max(last[1], box[1]);
    if (last && overlap > 0.5 * Math.min(last[3], box[3])) {
      const [lx, ly] = [Math.min(last[0], box[0]), Math.min(last[1], box[1])];
      last[2] = Math.max(last[0] + last[2], box[0] + box[2]) - lx;
      last[3] = Math.max(last[1] + last[3], box[1] + box[3]) - ly;
      last[0] = lx;
      last[1] = ly;
    } else {
      lines.push(box);
    }
  }
  return lines.map(([x, y, w, h]) => [(x - page.left) / scale, (y - page.top) / scale, w / scale, h / scale]);
}


export default function PdfViewer({
  book,
  initialMode,
  highlights,
  pending,
  jump,
  agent,
  answers,
  connections,
  artifactState,
  onRun,
  onAsk,
  onDeleteAnswer,
  onCapture,
  onMenuAction,
  onOpenNote,
  onComment,
  onDeleteConnection,
  onLibrary,
  onOpenFile,
  sheet,
  onSheet,
  notesCount,
  notesOpen,
  onNotes,
  onPage,
}: Props) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(() => clampPage(book.last_page ?? 1, book.page_count));
  const [mode, setMode] = useState<Mode>(initialMode ?? "single");
  const [zoom, setZoom] = useState(1.0); // relative to fit-width
  const [containerWidth, setContainerWidth] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [flashId, setFlashId] = useState<string | null>(null);
  // the continuous mode: each page's size, read once before its sheets are laid out;
  // the pages to have drawn near the viewport
  const [sizes, setSizes] = useState<{ width: number; height: number }[] | null>(null);
  const [drawn, setDrawn] = useState<Drawn>(null);
  // the float over the page: what it is shown for, and where it is put
  const [float, setFloat] = useState<Floater | null>(null);
  const shownKey = useRef<string | null>(null); // the passage the float is shown for
  const pendingKey = useRef<string | null>(null); // ... the one the pointer has just come to
  const dwell = useRef<number>(undefined);
  // the pointer has left the float's passage: it is kept this long, then follows
  // the pointer to what it rests on now, if any
  const grace = useRef<number | undefined>(undefined);
  const next = useRef<{ target: Target; clientX: number } | null>(null);
  const pressing = useRef(false); // the button is held: a selection may be being dragged
  const cooldown = useRef(0); // until this moment a dismissed float's passage does not reopen one
  // the note a jump from the notes opens its card for, until the page change the jump
  // causes has been made; the scroll or page button is not the reader's leaving
  const jumpOpens = useRef<string | undefined>(undefined);
  const ownScrollAt = useRef(0); // when the app last scrolled the page itself (a jump, a key)

  const rootRef = useRef<HTMLDivElement>(null);
  const floatRef = useRef<HTMLDivElement>(null); // the float is outside the scroll area, under the pointer all the same
  const [rootHeight, setRootHeight] = useState(0); // a float over a line is put from the root's foot
  const scrollRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  // the pages on the stage, by number, with the render running for each
  const mounted = useRef(new Map<number, Mounted>());
  const viewports = useRef(new WeakMap<HTMLElement, PageViewport>());
  // the same viewports unflipped: their matrix takes the top-left frame the
  // server's blocks are in (the rendering viewport flips y, as PDF has it up)
  const layouts = useRef(new WeakMap<HTMLElement, PageViewport>());
  // what the pointer can rest on, per page element: the page's blocks once laid out
  const hoverable = useRef(new WeakMap<HTMLElement, Hoverable[]>());
  const inlineOf = useRef(new WeakMap<HTMLElement, Inline[]>()); // ... the formulas set inside its sentences
  const hoverBoxes = useRef(new WeakMap<HTMLElement, HTMLElement>());
  const resting = useRef(new WeakMap<HTMLElement, Hoverable | undefined>());
  const blocksOfPage = useRef(new Map<number, Promise<PageBlock[]>>());
  // page | mode | zoom | width of the pages now on stage, and whether a render is under way
  const painted = useRef("");
  const rendering = useRef(false);
  const flashTimer = useRef<number>(undefined);
  // the continuous mode: the scale its pages are drawn at; a page to scroll to once its
  // sheet is laid out; where the reader was before the sheets are laid out again
  const scale = useRef(1);
  const scrollTo = useRef<number | null>(null);
  const place = useRef<Place | null>(null);
  const laid = useRef(false); // the continuous sheets are on the stage
  // what is drawn over the pages, for every painting wherever it runs
  const overlays = useRef({ highlights, pending, flashId });

  useEffect(() => {
    overlays.current = { highlights, pending, flashId };
  });

  const pageCount = book.page_count;
  const pageStep = mode === "double" ? 2 : 1;

  // Track container width for fit-width scaling.
  // Re-runs when loading/error resolve: the scroll container only exists in the
  // loaded tree, and this effect must not bail out permanently on mount.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    // While the window is dragged, or the notes drawer slides, every frame has a new
    // width, and to lay the pages out for each is to tear them down and begin again,
    // with nothing finished until the drag stops. So the pages are laid out once, on
    // mounting, and then for the width where a change came to rest (after a quiet
    // spell): for none of the widths in between. Until then they keep the width they
    // were laid out at, and the scroll area simply has more or less room beside them.
    let timer: number | undefined;
    const width = () => {
      if (el.clientWidth > 0) setContainerWidth(el.clientWidth);
    };
    const ro = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(width, RESIZE_SETTLE_MS);
    });
    ro.observe(el);
    width();
    const stop = () => {
      window.clearTimeout(timer);
      ro.disconnect();
    };
    const root = rootRef.current;
    if (!root) return stop;
    const rootRo = new ResizeObserver(() => setRootHeight(root.clientHeight));
    rootRo.observe(root);
    setRootHeight(root.clientHeight);
    return () => {
      stop();
      rootRo.disconnect();
    };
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
    if (READONLY) return;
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

  // A note was picked in the notes: go to its page, point the passage out, and open
  // its card over the page.
  useEffect(() => {
    if (!jump) return;
    goTo(jump.page);
    setFlashId(jump.highlightId ?? null);
    const noted = jump.highlightId ? highlights.find((h) => h.id === jump.highlightId) : undefined;
    if (!noted) return;
    jumpOpens.current = `info:${noted.id}`;
    openCard(noted);
  }, [jump, pageCount]);

  /** The float goes. `again` false when an action was taken: the passage may then
   * show a float at once; a dismissal makes the pointer rest on it anew first. */
  const closeFloat = (again = true) => {
    if (again) cooldown.current = Date.now() + COOLDOWN_MS;
    // a selection's float goes with its selection: left selected, the browser would
    // drag those words instead of selecting anew the next time the reader presses
    if (float?.pinned) window.getSelection()?.removeAllRanges();
    window.clearTimeout(dwell.current);
    window.clearTimeout(grace.current);
    grace.current = undefined;
    next.current = null;
    pendingKey.current = null;
    shownKey.current = null;
    setFloat(null);
  };
  // The page moves under a float, or the passage it is shown for changes: the float
  // goes, but not for the note a jump just opened: its own page change is no dismissal.
  useEffect(closeFloat, [mode, zoom, pending]);
  useEffect(() => {
    if (!(float?.target.kind === "info" && float.target.key === jumpOpens.current)) closeFloat();
    jumpOpens.current = undefined;
  }, [page]);
  // a note's card outlives a change to the notes (a comment of its own put on it):
  // it shows the note as it now is, until the note itself is gone
  useEffect(() => {
    const shown = float?.target;
    if (!shown || shown.kind !== "info") return closeFloat();
    const noted = highlights.find((h) => h.id === shown.highlight.id);
    if (!noted) return closeFloat();
    if (noted !== shown.highlight) setFloat({ ...float!, target: { ...shown, highlight: noted } });
  }, [highlights]);
  useEffect(() => {
    if (!float) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // the focus a pinned float took goes back to the page, not to a button that is gone
      const held = floatRef.current?.contains(document.activeElement);
      if (held) (document.activeElement as HTMLElement | null)?.blur();
      closeFloat();
    };
    // a pinned float is a selection's: with the selection, it goes
    const onSelection = () => {
      const sel = window.getSelection();
      if (sel?.isCollapsed || sel?.rangeCount === 0) closeFloat();
    };
    // a press outside the float and the page (the sidebar, the bars) dismisses it
    const onPress = (e: PointerEvent) => {
      if (!(e.target instanceof Node) || floatRef.current?.contains(e.target)) return;
      if (e.target instanceof Element && e.target.closest(".viewer-scroll")) return;
      closeFloat();
    };
    window.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    if (float.pinned) document.addEventListener("selectionchange", onSelection);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPress);
      document.removeEventListener("selectionchange", onSelection);
    };
  }, [float]);
  // a selection's float takes the focus, so the keyboard reaches its buttons
  useEffect(() => {
    if (!float?.pinned) return;
    floatRef.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
  }, [float?.pinned]);

  useEffect(() => () => window.clearTimeout(flashTimer.current), []);

  // Keyboard: the left and right arrows turn the page, and in the continuous mode the
  // vertical arrows and Page Up/Down scroll it, a page being longer than the viewport.
  // Each is the app's own, not the browser's to scroll as well. Ignored while typing
  // in inputs or working in a float.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.closest(".page-float"))) return;
      const scroll = mode === "continuous" ? SCROLL_KEYS[e.key] : undefined;
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight" && scroll === undefined) return;
      e.preventDefault();
      if (e.key === "ArrowLeft") goTo(page - pageStep);
      else if (e.key === "ArrowRight") goTo(page + pageStep);
      else if (scroll !== undefined) scrollRef.current?.scrollBy({ top: scroll * scrollRef.current.clientHeight });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, pageStep, mode]);

  /** Draw this page's highlights (saved ones, the pending one) over its canvas. */
  const paintHighlights = (pageEl: HTMLElement) => {
    const viewport = viewports.current.get(pageEl);
    if (!viewport) return;
    pageEl.querySelector(".highlight-layer")?.remove();
    const layer = document.createElement("div");
    layer.className = "highlight-layer";
    const num = Number(pageEl.dataset.page);
    const { highlights, pending, flashId } = overlays.current;
    const marks: Mark[] = highlights
      .filter((h) => h.page === num)
      .map((h) => ({
        quads: h.quads,
        className: workedNote(h, answers, connections) ? "highlight highlight-worked" : "highlight",
        id: h.id,
      }));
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
    if (!overlays.current.flashId) return;
    const mark = stageEl.querySelector(".highlight-flash");
    if (mark) {
      ownScrollAt.current = Date.now(); // the scroll to it is the app's own
      mark.scrollIntoView({ block: "center" });
    }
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

  /** The page element under the pointer and its viewport; null off every page. */
  const pointedAt = (target: EventTarget | null) => {
    const el = target instanceof Element ? target.closest<HTMLElement>(".viewer-page") : null;
    const viewport = el && viewports.current.get(el);
    return el && viewport ? { el, viewport } : null;
  };

  /** What a passage becomes when it is kept: its boxes on the page and its words.
   * An equation is kept whole, with the LaTeX its text layer was transcribed to.
   * Null for words that could not be read: they are not kept. */
  const captureOf = async ({ block, page: num, selection, kind }: Kept): Promise<Capture | null> => {
    if (!block) {
      const quads = selection ?? [];
      try {
        const { text } = await selectionText(book.id, num, quads);
        if (!text) return null;
        if (kind !== "math") return { page: num, quads, quote: text };
        // a formula the reader dragged over: read like one set apart, with its LaTeX
        const capture: Capture = { page: num, quads, quote: text, math: true, latex: null };
        try {
          const { text: own, latex } = await equationIn(book.id, num, union(quads));
          return { ...capture, quote: own || text, latex };
        } catch {
          return capture;
        }
      } catch {
        return null;
      }
    }
    if (block.kind === "text") return { page: num, quads: block.lines, quote: block.text };
    if (block.kind === "figure") {
      return { page: num, quads: [block.bbox], quote: block.text || FIGURE_QUOTE, figure: true };
    }
    const capture: Capture = {
      page: num,
      quads: [block.bbox],
      quote: block.text || EQUATION_QUOTE,
      math: true,
      latex: null,
    };
    try {
      const { text, latex } = await equationIn(book.id, num, block.bbox);
      return { ...capture, quote: text || EQUATION_QUOTE, latex };
    } catch {
      return capture;
    }
  };

  /** The line the pointer is over the leading of: a page's blocks are set line by
   * line, with the space between them in no block, and the pointer crosses it on
   * its way from a line to the float over it. Null further than NEAR_PT from any. */
  const blockNear = (pageEl: HTMLElement, x: number, y: number): Hoverable | null => {
    let found: Hoverable | null = null;
    let distance = NEAR_PT;
    for (const block of hoverable.current.get(pageEl) ?? []) {
      const [bx, by, bw, bh] = block.bbox;
      if (x < bx - 2 || x > bx + bw + 2) continue;
      const gap = y < by ? by - y : y > by + bh ? y - (by + bh) : 0;
      if (gap <= distance) {
        found = block;
        distance = gap;
      }
    }
    return found;
  };

  /** What the pointer rests on: a kept note, whose menu opens its card; else the
   * page's block under it, to act on. Null over a blank margin. */
  const targetAt = (pageEl: HTMLElement, x: number, y: number): Target | null => {
    const num = Number(pageEl.dataset.page);
    // what is kept of this element already: its note
    const noted = highlights.find((h) => h.page === num && h.quads.some((q) => contains(q, x, y)));
    if (noted) {
      // the line the pointer is on, so a hover to come speaks of it
      return { ...infoTarget(noted), line: noted.quads.find((q) => contains(q, x, y)) ?? noted.quads[0] };
    }
    // a formula inside a sentence comes before the sentence: it is what the pointer is on
    const formula = (inlineOf.current.get(pageEl) ?? []).find(({ box }) => contains(box, x, y));
    if (formula) {
      const { box, text } = formula;
      return {
        key: `menu:math:inline:${box.join(",")}`,
        kind: "menu",
        page: num,
        block: { kind: "math", bbox: box, lines: [box], text },
        blockKind: "math",
        box,
        line: box,
      };
    }
    const block = blockAt(hoverable.current.get(pageEl) ?? [], x, y) ?? blockNear(pageEl, x, y);
    if (!block) return null;
    const kind = block.kind; // (narrowed for the float's buttons)
    return {
      key: `menu:${block.kind}:${block.bbox.join(",")}`,
      kind: "menu",
      page: num,
      block,
      blockKind: kind,
      box: block.bbox,
      line: block.lines.find((q) => contains(q, x, y)) ?? block.bbox,
    };
  };

  // The pointer resting on a passage outlines it; once it has rested a moment,
  // what can be done with it floats over the pointer's line: a run of text, an
  // equation or a figure to keep, explain, and so on; or, for a passage the agent
  // has already worked on, a menu that opens what it said. A click keeps an equation
  // or a figure whole, opens a kept note, and text is kept by dragging over it, the
  // drag's selection getting the same float, pinned until it is used or dismissed.
  const hover = (e: React.MouseEvent) => {
    // over the float, the bridge included: it stays, wherever the pointer was between
    if (e.target instanceof Element && e.target.closest(".page-float")) {
      window.clearTimeout(grace.current);
      next.current = null;
      return;
    }
    // a pinned float (a selection's) is not the pointer's to move: a click, Escape,
    // an action or a scroll dismiss it
    if (float?.pinned) return;
    // the button is held: a selection may be being dragged, and what was shown goes
    if (pressing.current) {
      if (float) closeFloat();
      return;
    }
    const at = pointedAt(e.target);
    const root = rootRef.current;
    if (!at || !root) return;
    const { el: pageEl, viewport } = at;
    const box = hoverBoxes.current.get(pageEl);
    if (!box) return;
    const rect = pageEl.getBoundingClientRect();
    const x = (e.clientX - rect.left) / viewport.scale;
    const y = (e.clientY - rect.top) / viewport.scale;
    const target = targetAt(pageEl, x, y);
    const kept = target?.kind === "menu" && target.block && target.block.kind !== "text" ? target.block : undefined;
    resting.current.set(pageEl, kept);
    box.hidden = !target;
    pageEl.style.cursor = kept ? "pointer" : "";
    if (!target) {
      box.hidden = true;
      if (!float) {
        // nothing shown, nothing waited for: the pointer is over a margin
        if (pendingKey.current !== null) {
          window.clearTimeout(dwell.current);
          pendingKey.current = null;
        }
        return;
      }
    }
    // the float is shown for this passage, or about to be: nothing changes
    if (target && (target.key === shownKey.current || target.key === pendingKey.current)) {
      if (float) window.clearTimeout(grace.current);
      return;
    }
    if (target) {
      const [bx, by, bw, bh] = target.box;
      // the passage is pointed out by what it is: an equation, a figure, a run of text
      box.className = `hover-box${target.kind === "menu" ? ` hover-box-${target.blockKind}` : ""}`;
      box.style.left = `${bx * viewport.scale}px`;
      box.style.top = `${by * viewport.scale}px`;
      box.style.width = `${bw * viewport.scale}px`;
      box.style.height = `${bh * viewport.scale}px`;
    }

    // shown for another passage: the pointer has left it. It stays a grace period,
    // so that it does not vanish on the way to itself or flicker between lines;
    // then it gives way to what is under the pointer, if any.
    if (float) {
      next.current = target && { target, clientX: e.clientX };
      if (grace.current === undefined) {
        grace.current = window.setTimeout(() => {
          grace.current = undefined;
          const to = next.current;
          next.current = null;
          setFloat(null);
          shownKey.current = null;
          if (to) openAt(to.target, to.clientX);
        }, GRACE_MS);
      }
      return;
    }
    // nothing shown yet: the pointer rests a moment before the float opens
    window.clearTimeout(dwell.current);
    pendingKey.current = target?.key ?? null;
    if (!target) return;
    const { clientX } = e;
    // just dismissed: the pointer rests on it a while longer before it opens again
    const rest = Math.max(DWELL_MS, cooldown.current - Date.now());
    dwell.current = window.setTimeout(() => {
      pendingKey.current = null;
      openAt(target, clientX);
    }, rest);
  };

  /** A note's target: what the pointer rests on when it rests on a kept note. */
  const infoTarget = (highlight: Highlight): Target => ({
    key: `info:${highlight.id}`,
    kind: "info",
    page: highlight.page,
    highlight,
    box: union(highlight.quads),
    line: highlight.quads[0],
  });

  /** A float goes over the pointer's line of its passage (under the passage when
   * there is no room over it), inside the page's width and the viewer's height: a
   * passage's menu, or a kept note's. */
  const openAt = (target: Target, clientX = 0, pinned = false) => {
    shownKey.current = target.key;
    const pageEl = stageRef.current?.querySelector<HTMLElement>(`.viewer-page[data-page="${target.page}"]`);
    const viewport = pageEl && viewports.current.get(pageEl);
    const root = rootRef.current;
    if (!pageEl || !viewport || !root) return;
    const rect = pageEl.getBoundingClientRect();
    const rootRect = root.getBoundingClientRect();
    const viewRect = scrollRef.current?.getBoundingClientRect() ?? rootRect;
    const [, by, , bh] = target.box;
    const over = rect.top + target.line[1] * viewport.scale - rootRect.top - FLOAT_GAP;
    const under = rect.top + (by + bh) * viewport.scale - rootRect.top + FLOAT_GAP;
    const half = Math.min(MENU_HALF_WIDTH, rect.width / 2);
    const from = rect.left + half;
    const to = rect.right - half;
    const below = over - viewRect.top < 56;
    const y = below ? under : over;
    const room = below ? viewRect.bottom - under - 8 : over - viewRect.top - 8;
    setFloat({
      target,
      pinned,
      spot: { x: Math.min(Math.max(clientX, from), to) - rootRect.left, y, below, room: Math.max(96, room) },
    });
  };

  /** A kept note's card goes to the center of the viewport, wherever its passage is,
   * and stays until it is dismissed; the card needs no page laid out. */
  const openCard = (highlight: Highlight) => {
    const target = infoTarget(highlight);
    shownKey.current = target.key;
    setFloat({ target, spot: null, pinned: false });
  };

  const leave = (e: React.MouseEvent) => {
    // into the float, which is laid outside the scroll area: it stays
    if (e.relatedTarget instanceof Node && floatRef.current?.contains(e.relatedTarget)) return;
    // a pinned float stays too: only a click, Escape, a scroll or an action dismiss it;
    // so does a note's card, wherever the pointer goes from its passage
    if (float?.pinned || float?.spot === null) return;
    closeFloat();
    for (const pageEl of stageRef.current?.querySelectorAll<HTMLElement>(".viewer-page") ?? []) {
      const box = hoverBoxes.current.get(pageEl);
      if (box) box.hidden = true;
      pageEl.style.cursor = "";
      resting.current.set(pageEl, undefined);
    }
  };

  /** A float's button: the passage is kept, and the agent is asked what was chosen. */
  const act = async (action: "add" | MenuAction) => {
    if (float?.target.kind !== "menu") return;
    const target = float.target;
    closeFloat(false);
    const capture = await captureOf({ ...target, kind: target.blockKind });
    if (capture) {
      if (action === "add") onCapture(capture);
      else onMenuAction(action, capture);
    }
  };

  const release = async (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    const at = pointedAt(e.target);
    if (!at) return;
    const { el: pageEl, viewport } = at;
    const num = Number(pageEl.dataset.page);

    // the release of a drag over text: the selection is what the float is for, its
    // words its quote when it is kept. One that runs past this page is dropped: a
    // note is of one page.
    const sel = window.getSelection();
    const from = sel && sel.rangeCount > 0 && !sel.isCollapsed ? selectedPage(sel) : null;
    if (from && sel) {
      const quads = from === pageEl ? selectionQuads(sel, pageEl, viewport.scale) : [];
      if (quads.length) {
        // a few words dragged over a formula are the formula; a sentence with formulas in it is text
        const blockKind = selectionKind(sel, pageEl, viewport.scale, inlineOf.current.get(pageEl) ?? []);
        // the words of a note kept already are that note, not a passage to keep anew.
        // They are known by their words: a line kept whole rests on the page's own
        // line box, and the same words dragged over give boxes a point or two off
        // around a formula, so the boxes only have to lie where the note's do
        const words = sel.toString().replace(/\s+/g, "");
        const around = union(quads);
        const noted = highlights.find(
          (h) =>
            h.page === num &&
            !h.math &&
            !h.figure &&
            h.quote.replace(/\s+/g, "") === words &&
            union(h.quads).every((v, k) => Math.abs(v - around[k]) <= SAME_NOTE_PT),
        );
        if (noted) {
          // selected, the words would be dragged instead of selected anew next time
          sel.removeAllRanges();
          openCard(noted);
          return;
        }
        openAt(
          {
            key: `selection:${blockKind}:${num}:${quads.map((q) => q.join(",")).join(";")}`,
            kind: "menu",
            page: num,
            block: null,
            blockKind,
            selection: quads,
            box: union(quads),
            line: quads[0],
          },
          e.clientX,
          true,
        );
        return;
      }
    }

    // a click that selected nothing: on a kept note it opens the note's card; an
    // equation or a figure it keeps whole; on text it keeps nothing (its words are
    // kept from the float, or by dragging)
    const rect = pageEl.getBoundingClientRect();
    const x = (e.clientX - rect.left) / viewport.scale;
    const y = (e.clientY - rect.top) / viewport.scale;
    const noted = highlights.find((h) => h.page === num && h.quads.some((q) => contains(q, x, y)));
    if (noted) {
      openCard(noted);
      return;
    }
    const block = resting.current.get(pageEl);
    if (!block) return;
    onCapture((await captureOf({ block, page: num }))!);
  };

  /** Take a page off the stage: its render, if still running, is cancelled. */
  const unmountPage = (num: number) => {
    const page = mounted.current.get(num);
    page?.task?.cancel();
    page?.el.remove();
    mounted.current.delete(num);
  };
  const unmountAll = () => {
    for (const num of [...mounted.current.keys()]) unmountPage(num);
  };
  useEffect(() => unmountAll, []);

  /** Lay one page out at `scale` inside `host`: its sheet sized, its highlights, its
   * canvas rendered, then its text layer and what the pointer can rest on. Resolves
   * when the page is whole, or at once if it is taken off the stage while being made. */
  const mountPage = async (doc: PDFDocumentProxy, num: number, scale: number, host: HTMLElement) => {
    const pdfPage = await doc.getPage(num);
    if (!host.isConnected) return;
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

    const me: Mounted = { el: pageEl, task: null };
    mounted.current.set(num, me);
    host.appendChild(pageEl);
    paintHighlights(pageEl);
    // the page is whole only while it is the one mounted under its number
    const live = () => mounted.current.get(num) === me;
    me.task = pdfPage.render({
      canvas,
      viewport,
      transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
    });
    try {
      await me.task.promise;
      if (!live()) return;
      const textDiv = document.createElement("div");
      textDiv.className = "textLayer";
      pageEl.appendChild(textDiv);
      const tl = new TextLayer({
        textContentSource: pdfPage.streamTextContent(),
        container: textDiv,
        viewport,
      });
      await tl.render();
      if (!live()) return;
      textDiv.style.width = `${viewport.width}px`;
      textDiv.style.height = `${viewport.height}px`;

      const hoverBox = document.createElement("div");
      hoverBox.className = "hover-box";
      hoverBox.hidden = true;
      pageEl.appendChild(hoverBox);
      hoverBoxes.current.set(pageEl, hoverBox);
      void blocksOf(num).then((blocks) => {
        if (!live()) return;
        const layout = layouts.current.get(pageEl);
        if (!layout) return;
        const laid = blocks.map((block) => ({
          ...block,
          bbox: toLaidOut(block.bbox, layout),
          lines: block.lines.map((line) => toLaidOut(line, layout)),
        }));
        hoverable.current.set(pageEl, laid);
        // the formulas set inside the page's sentences, and the text layer's pieces
        // that are one of them whole, marked as math for what reads the layer
        const inlines: Inline[] = laid.flatMap((block) =>
          (block.inline ?? []).map(([box, text]) => ({ box, text })),
        );
        inlineOf.current.set(pageEl, inlines);
        if (inlines.length) {
          const page = pageEl.getBoundingClientRect();
          for (const span of pageEl.querySelectorAll<HTMLElement>(".textLayer span")) {
            const r = span.getBoundingClientRect();
            const cover = mathCover(
              [(r.left - page.left) / scale, (r.top - page.top) / scale, r.width / scale, r.height / scale],
              inlines,
            );
            if (cover < 0.9) continue;
            span.dataset.contentType = "math";
            span.dataset.mathKind = "inline";
          }
        }
      });
    } catch (e) {
      // a page taken off the stage has its render cancelled: that is no failure
      if (!live() || (e instanceof Error && e.name === "RenderingCancelledException")) return;
      throw e;
    }
  };

  // The paged modes: the page shown (two in the double one), laid out again when the
  // page, the mode, the zoom or the width changes. Overlays alone are painted by the
  // effect below.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!doc || mode === "continuous" || containerWidth <= 0 || !stageEl) return;
    const geometry = `${page}|${mode}|${zoom}|${containerWidth}`;
    // the same pages at the same size are already on the stage: nothing to lay out
    if (geometry === painted.current && !rendering.current) return;
    painted.current = geometry;
    rendering.current = true;
    let cancelled = false;
    unmountAll();
    stageEl.replaceChildren();

    const run = async () => {
      try {
        const pages =
          mode === "double" && page + 1 <= pageCount ? [page, page + 1] : [page];

        // Fit-width base scale from the first displayed page; in double mode
        // both pages must fit the same width.
        const probe = await doc.getPage(pages[0]);
        if (cancelled) return; // a newer render may have superseded this run
        const base =
          (containerWidth - PAGE_PAD * 2) /
          (probe.getViewport({ scale: 1 }).width * pages.length);
        for (const num of pages) {
          if (cancelled) return;
          await mountPage(doc, num, base * zoom, stageEl);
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
  }, [doc, page, mode, zoom, containerWidth, pageCount]);

  // Only the overlays changed (a capture pending or saved, a note asked about, a
  // jump): the pages stay, and what is drawn over them is drawn again.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!stageEl) return;
    for (const pageEl of stageEl.querySelectorAll<HTMLElement>(".viewer-page")) paintHighlights(pageEl);
    revealFlash(stageEl);
  }, [highlights, pending, answers, connections, jump, flashId]);

  // Continuous: every page's size, read once before any sheet is laid out, so nothing
  // shifts under the reader as they arrive.
  useEffect(() => {
    if (!doc || mode !== "continuous" || sizes) return;
    let cancelled = false;
    (async () => {
      const read: { width: number; height: number }[] = [];
      for (let num = 1; num <= doc.numPages; num++) {
        const { width, height } = (await doc.getPage(num)).getViewport({ scale: 1 });
        if (cancelled) return;
        read.push({ width, height });
      }
      setSizes(read);
    })().catch((e) => setError(e instanceof Error ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [doc, mode, sizes]);

  /** Take the reader to a page: in the paged modes it is the page shown; in the
   * continuous one it is scrolled to the top of the viewport, as soon as its sheet is
   * laid out. The scroll is the app's own, not the reader's leaving what is shown. */
  const goTo = (to: number) => {
    const target = clampPage(to, pageCount);
    setPage(target);
    if (mode !== "continuous") return;
    ownScrollAt.current = Date.now();
    if (!scrollToPage(target)) scrollTo.current = target;
  };

  /** Continuous: scroll a page's sheet to the top of the viewport. False when the
   * sheets are not laid out yet. */
  const scrollToPage = (num: number): boolean => {
    const scroll = scrollRef.current;
    const slot = stageRef.current?.querySelector<HTMLElement>(`.viewer-slot[data-page="${num}"]`);
    if (!scroll || !slot) return false;
    // the sheet comes to rest as far from the top as the first one does at scroll 0
    scroll.scrollTop += slot.getBoundingClientRect().top - scroll.getBoundingClientRect().top - PAGE_PAD;
    return true;
  };

  /** Continuous: the reader's place, as the page under the top of the viewport and how
   * far into it that top lies. Null with no sheet on the stage. */
  const placeAtTop = (): Place | null => {
    const scroll = scrollRef.current;
    const stage = stageRef.current;
    if (!scroll || !stage) return null;
    const top = scroll.getBoundingClientRect().top + 1;
    for (const slot of stage.children) {
      const r = slot.getBoundingClientRect();
      if (r.bottom <= top) continue;
      return { page: Number((slot as HTMLElement).dataset.page), into: Math.max(0, (top - r.top) / r.height) };
    }
    return null;
  };

  // Continuous: the stage is a column of empty sheets, one per page and each its
  // page's size; the pages themselves are drawn into the sheets near the viewport
  // (below). Laid out again when the zoom or the width changes, around the place the
  // reader was; entered from another mode, it opens on the page the reader is on.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!doc || mode !== "continuous" || !sizes || containerWidth <= 0 || !stageEl) {
      laid.current = false;
      return;
    }
    scale.current = ((containerWidth - PAGE_PAD * 2) / sizes[0].width) * zoom;
    unmountAll();
    stageEl.replaceChildren(
      ...sizes.map(({ width, height }, at) => {
        const slot = document.createElement("div");
        slot.className = "viewer-slot";
        slot.dataset.page = String(at + 1);
        slot.style.width = `${width * scale.current}px`;
        slot.style.height = `${height * scale.current}px`;
        return slot;
      }),
    );
    const pending = scrollTo.current; // a page asked for before the sheets were laid out
    const was = laid.current ? place.current : null;
    place.current = scrollTo.current = null;
    laid.current = true;
    if (pending !== null || !was) ownScrollAt.current = Date.now(); // the scroll below is the app's own
    const scroll = scrollRef.current;
    if (was && scroll) {
      // back into the page they were in, as far into it as before
      const slot = stageEl.querySelector<HTMLElement>(`.viewer-slot[data-page="${was.page}"]`);
      if (slot) {
        const r = slot.getBoundingClientRect();
        scroll.scrollTop += r.top - scroll.getBoundingClientRect().top + was.into * r.height - PAGE_PAD;
      }
    } else scrollToPage(pending ?? page);
    trackScroll();
    return () => {
      place.current = placeAtTop(); // read while the old sheets are still laid out
    };
  }, [doc, mode, sizes, zoom, containerWidth]);

  /** Continuous, wherever the reader has scrolled to: the page filling most of the
   * viewport is the one they are on (unless the app scrolled there itself, to a page
   * it chose), and the pages near the viewport are the ones to have drawn. */
  const trackScroll = (own = false) => {
    const scroll = scrollRef.current;
    const stage = stageRef.current;
    if (!scroll || !stage) return;
    const view = scroll.getBoundingClientRect();
    const slots = stage.children;
    let keep: [number, number] | null = null;
    let near: [number, number] | null = null;
    let current = 0;
    let shown = 0;
    for (let at = 0; at < slots.length; at++) {
      const r = slots[at].getBoundingClientRect();
      const beyond = Math.max(view.top - r.bottom, r.top - view.bottom, 0);
      if (beyond > view.height * KEEP_BEYOND) continue;
      const num = at + 1;
      keep = [keep?.[0] ?? num, num];
      if (beyond <= view.height * DRAW_BEYOND) near = [near?.[0] ?? num, num];
      const visible = Math.min(r.bottom, view.bottom) - Math.max(r.top, view.top);
      if (visible > shown) {
        shown = visible;
        current = num;
      }
    }
    const next: Drawn = near && keep ? { draw: near, keep } : null;
    // the pages to draw are stated once per change, not once per scroll event
    setDrawn((was) =>
      was && next && was.draw[0] === next.draw[0] && was.draw[1] === next.draw[1] &&
      was.keep[0] === next.keep[0] && was.keep[1] === next.keep[1]
        ? was
        : next,
    );
    if (!own && current > 0) setPage(current);
  };

  // Continuous: the pages near the viewport are drawn into their sheets, and dropped
  // again further off, so the document is whole on the stage and few pages in memory.
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!doc || mode !== "continuous" || !drawn || !stageEl) return;
    for (const num of [...mounted.current.keys()]) {
      if (num < drawn.keep[0] || num > drawn.keep[1]) unmountPage(num);
    }
    let cancelled = false;
    (async () => {
      for (let num = drawn.draw[0]; num <= drawn.draw[1]; num++) {
        if (cancelled) return;
        if (mounted.current.has(num)) continue;
        const slot = stageEl.querySelector<HTMLElement>(`.viewer-slot[data-page="${num}"]`);
        if (slot) await mountPage(doc, num, scale.current, slot);
        revealFlash(stageEl);
      }
    })().catch((e) => {
      if (cancelled || (e instanceof Error && e.name === "RenderingCancelledException")) return;
      setError(e instanceof Error ? e.message : String(e));
    });
    return () => {
      cancelled = true;
    };
  }, [doc, mode, drawn, sizes, zoom, containerWidth]);

  if (loading) return <div className="viewer-status">Loading document…</div>;
  if (error)
    return (
      <div className="viewer-status viewer-error">
        {error}{" "}
        <button className="btn" onClick={onLibrary}>
          Library
        </button>
        <button className="btn" onClick={() => location.reload()}>
          Retry
        </button>
      </div>
    );
  if (!doc) return null;

  const zoomPct = Math.round(zoom * 100);
  const nextMode = NEXT_MODE[mode];
  const shown = float?.target;
  // the float's passage (its menu's buttons), or the kept note whose menu opens its card
  const passage = shown?.kind === "menu" ? shown : null;
  const noted = shown?.kind === "info" ? shown : null;

  return (
    // the pointer is followed from the root: the float is laid outside the scroll
    // area, and moving onto it must count as resting on its passage still
    <div className="viewer-root" ref={rootRef} onMouseMove={hover}
      onMouseLeave={leave}
      // the page's words are selected, never dragged
      onDragStart={(e) => e.preventDefault()}
    >
      <div className="viewer-bar">
        <span className="viewer-title" title={book.title}>
          {book.title}
          {book.author && <span className="viewer-author"> · {book.author}</span>}
        </span>
        <span className="viewer-indicator mono">
          p. {page} of {pageCount}
        </span>
        {/* the bar's right end: back to the library, the page and zoom in one segment,
            then the document's tools in another; a tool that is open is lit */}
        <div className="viewer-end">
          <button className="viewer-ghost" onClick={onLibrary} title="Back to the library">
            <Icon name="arrow-left" /> Library
          </button>
          <div className="viewer-seg" role="group" aria-label="Pages and zoom">
            <button
              onClick={() => goTo(page - pageStep)}
              title="Previous page"
              aria-label="Previous page"
            >
              <Icon name="arrow-left" />
            </button>
            <span className="viewer-seg-read mono viewer-seg-mode">
              {mode === "continuous" ? "scroll" : mode}
            </span>
            <button
              onClick={() => goTo(page + pageStep)}
              title="Next page"
              aria-label="Next page"
            >
              <Icon name="arrow-right" />
            </button>
            <button onClick={() => setMode(nextMode.mode)} title={nextMode.title}>
              {nextMode.label}
            </button>
            <button onClick={() => setZoom((z) => Math.max(0.25, z / ZOOM_STEP))} title="Zoom out">
              −
            </button>
            <span className="viewer-seg-read mono viewer-seg-zoom">{zoomPct}%</span>
            <button onClick={() => setZoom((z) => Math.min(6, z * ZOOM_STEP))} title="Zoom in">
              +
            </button>
            <button onClick={() => setZoom(1)} title="Fit width">
              fit
            </button>
          </div>
          <button className="viewer-ghost" onClick={onOpenFile} title="Open another PDF">
            Open…
          </button>
          <div className="viewer-seg" role="group" aria-label="Document tools">
            <button
              className={`viewer-tool${notesOpen ? " on" : ""}`}
              onClick={onNotes}
              title="The notes of this document (N)"
              aria-pressed={notesOpen}
            >
              Notes
              {notesCount > 0 && <span className="viewer-count">{notesCount}</span>}
            </button>
            <button
              className={`viewer-tool${sheet === "agent" ? " on" : ""}`}
              onClick={() => onSheet(sheet === "agent" ? null : "agent")}
              title="The agent's conversation"
              aria-pressed={sheet === "agent"}
            >
              Agent
            </button>
            <button
              className={`viewer-tool viewer-gear${sheet === "settings" ? " on" : ""}`}
              onClick={() => onSheet(sheet === "settings" ? null : "settings")}
              title="Settings"
              aria-label="Settings"
              aria-pressed={sheet === "settings"}
            >
              <Icon name="settings" />
            </button>
          </div>
        </div>
      </div>
      <div
        className="viewer-scroll"
        ref={scrollRef}
        onMouseDown={(e) => {
          // a press on the page: a selection may be starting, and what was shown goes
          if (e.button === 0) {
            pressing.current = true;
            closeFloat();
          }
        }}
        onMouseUp={(e) => {
          pressing.current = false;
          void release(e);
        }}
        onScroll={(e) => {
          if (e.target !== e.currentTarget) return;
          // the app's own scroll (a jump, a page button) is not the reader's leaving
          const own = Date.now() - ownScrollAt.current < JUMP_SCROLL_MS;
          if (!own) closeFloat();
          if (mode === "continuous") trackScroll(own);
        }}
      >
        <div className="viewer-stage" ref={stageRef} data-mode={mode} />
      </div>
      {float && noted && float.spot === null && (
        // the card in the center of the viewport, over a scrim: a press on the scrim
        // or anywhere else outside the card closes it
        <div className="page-float page-float-layer">
          <NotePopover
            key={noted.highlight.id}
            ref={floatRef}
            highlight={noted.highlight}
            bookId={book.id}
            answers={answers}
            connections={connections}
            state={artifactState}
            onClose={() => closeFloat()}
            onComment={onComment}
            onRun={
              onRun &&
              ((type, highlight) => {
                closeFloat();
                onRun(type, highlight);
              })
            }
            onAsk={(highlight) => {
              closeFloat();
              onAsk?.(highlight);
            }}
            onDeleteAnswer={onDeleteAnswer}
            onDeleteConnection={onDeleteConnection}
            onOpen={() => {
              closeFloat();
              onOpenNote(noted.highlight);
            }}
          />
        </div>
      )}
      {float && float.spot !== null && (
        <div
          className="page-float"
          ref={floatRef}
          data-below={float.spot.below ? "" : undefined}
          // a press on a button must not undo the selection the float is for
          onMouseDown={(e) => e.preventDefault()}
          style={
            float.spot.below
              ? { left: float.spot.x, top: float.spot.y, maxHeight: float.spot.room }
              : { left: float.spot.x, bottom: rootHeight - float.spot.y, maxHeight: float.spot.room }
          }
        >
          <div
            className="page-menu"
            role="toolbar"
            aria-label={noted ? "This note" : "This passage"}
            onKeyDown={(e) => {
              if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
              const buttons = [
                ...e.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"),
              ];
              const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
              if (at < 0) return;
              e.preventDefault();
              buttons[(at + (e.key === "ArrowRight" ? 1 : buttons.length - 1)) % buttons.length]?.focus();
            }}
          >
            {noted ? (
              <button className="page-menu-btn" onClick={() => openCard(noted.highlight)}>
                Expand note
              </button>
            ) : passage && (
              <>
                <button className="page-menu-btn" onClick={() => void act("add")}>
                  Add to note
                </button>
                {agent && (
                  <>
                    {passage.blockKind === "math" && (
                      <button className="page-menu-btn" onClick={() => void act("visualize")}>
                        Visualize
                      </button>
                    )}
                    <button className="page-menu-btn" onClick={() => void act("explain")}>
                      {passage.blockKind === "figure" ? "Explain figure" : "Explain"}
                    </button>
                    {passage.blockKind === "text" && (
                      <button className="page-menu-btn" onClick={() => void act("connect")}>
                        Find connections
                      </button>
                    )}
                  </>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
