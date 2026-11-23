# UX-SPEC — Interface takeover: paper zoom, custom context menu, in-paper search

> Complements [`NOTES.md`](NOTES.md) (demo interface reference) and [`PLAN.md`](PLAN.md).
> Scope: the app takes over the browser's default "chrome" behaviors — zoom, right-click
> menu, and find — so that the paper, not the web page, is the thing being controlled.
> Three workstreams: **W1 Paper zoom**, **W2 Custom context menu**, **W3 Custom search**.

## 0. Guiding rules

1. **The app owns the chrome.** Browser zoom, browser find, and the native context menu
   never appear inside the reading surface. Every one of their triggers is intercepted
   and remapped to an app action.
2. **Nothing is lost for power users.** Every remapped trigger still performs its
   "spirit" — Ctrl + / - still zooms (the paper), Ctrl+F still finds (in the paper),
   right-click still copies (with richer options).
3. **Selection is a first-class object.** W2 and W3 both consume the same selection
   snapshot (text + range rect + page numbers) produced by one shared module.
4. **Phase-gated actions.** Menu items that need later phases (AGENTS.md bootstrap P3,
   companion cards P4, visualization P5) are *visible but disabled* with a tooltip
   ("available in the companion, connect an agent") until their phase lands. The wiring
   is built now; the backends arrive later.

---

## 1. W1 — Paper zoom (Ctrl + / Ctrl + - resize the paper, not the app)

### 1.1 Behavior

| Trigger | Action |
|---|---|
| `Ctrl` + `+` (or `=`), `Ctrl` + `-` | Zoom the **paper** in/out by one step (`ZOOM_STEP = 1.2`), clamped to `[0.25, 6]` |
| `Ctrl` + `0` | Reset to fit-width (`zoom = 1`) |
| `Ctrl` + `Shift` + `+/-/0` | Same as above (Firefox/OS variants) — must be intercepted too |
| `Ctrl` + mouse wheel / trackpad pinch | Continuous zoom: accumulate wheel deltaY, one step per ~100 px, same clamp |
| Toolbar `− / % / + / fit` | Unchanged (already in `viewer-bar`) |

Browser zoom must not fire for any of these. The app's UI chrome (sidebar, menus, text)
stays at its natural size; only the page canvases rescale.

### 1.2 Implementation notes (grounded in current code)

- `web/src/viewer/PdfViewer.tsx` already has `zoom` state (relative to fit-width),
  `ZOOM_STEP`, the `[0.25, 6]` clamp in the toolbar buttons, and `zoom` in the
  debounced `pushReaderState` payload. Add a `clampZoom(z)` helper and route **all**
  zoom mutations (keys, wheel, buttons) through `setZoom(clampZoom(z))` so keyboard and
  buttons can never diverge.
- **Key interception**: one `window` `keydown` listener in capture phase
  (`addEventListener("keydown", onKey, true)`). When
  `(e.ctrlKey || e.metaKey)` and `e.key` ∈ `{ "+", "=", "-", "0" }` and the event
  target is not `input`/`textarea`/`contenteditable` → `e.preventDefault()` and apply
  the zoom step. `preventDefault()` on keydown reliably suppresses browser zoom in
  Chromium and Firefox.
- **Wheel interception**: `wheel` listener with `{ passive: false }` on
  `.viewer-scroll` (and on `.viewer-stage`). If `e.ctrlKey` → `e.preventDefault()`,
  then step zoom in the wheel direction. This also covers trackpad pinch, which
  browsers report as ctrl+wheel. Do **not** preventDefault non-ctrl wheel (scrolling
  must keep working).
- **Scroll anchoring**: the render effect rebuilds `.viewer-stage` on every zoom
  change (`stageEl.replaceChildren()`). After a zoom-key/wheel step, record the
  current page's `offsetTop` *before* the re-render and restore scroll so the top of
  the current page stays visually stable (pin the current page, not a pixel offset,
  since pixel offsets change meaning across scales).
- **Persistence**: `zoom` already flows into `ReaderState` (150 ms debounce). Restore
  it on mount once the book loads (P1 makes this per-book). `Ctrl+0` also pushes
  `zoom = 1`.
- **Zoom indicator**: the existing `%` readout in `viewer-bar` is the single source of
  truth; flash it briefly (`viewer-bar` pulse animation) on any keyboard/wheel zoom so
  the user sees the paper — not the page — responded.

### 1.3 Edge cases

- `Ctrl`+`-` at the 0.25 floor (and `Ctrl`+`+` at 6×) does nothing and does not
  flash the indicator.
- Zoom keys ignored while typing in inputs (same guard as the existing arrow-key
  handler in `PdfViewer.tsx`).
- OS-level shortcuts the page cannot see (e.g. some accessibility zoom utilities)
  are out of scope — acceptable, documented.

### 1.4 Acceptance

- [ ] `Ctrl + / - / 0` and ctrl-wheel resize the paper; browser UI zoom is unchanged
      (verify `document.documentElement.style.fontSize` / `window.devicePixelRatio`-driven
      layout does not change).
- [ ] Viewport stays fixed while the paper rescales; current page remains anchored.
- [ ] Zoom survives a reader-state round-trip (reload restores last zoom once wired to
      per-book state in P1).

---

## 2. W2 — Custom context menu (no native browser menu)

### 2.1 Suppression policy

- One `contextmenu` listener on `.app-root` (`App.tsx`): `e.preventDefault()`, then
  open the custom menu with a context snapshot.
- **Exception**: when the event target is `input`, `textarea`, or `[contenteditable]`,
  the **native** menu stays. Reason: clipboard *paste* needs clipboard-read
  permission that is only granted natively inside editable fields; losing paste in
  the agent prompt box would be worse than a native menu there.
- Close triggers: click anywhere, `Esc`, scroll, resize, selection change, tab switch,
  window blur.

### 2.2 Context snapshot

Built once at open time by `src/lib/selection.ts` (new):

```ts
interface SelectionContext {
  text: string;                // sel.toString(), trimmed; "" if none
  rect: DOMRect | null;        // sel.getRangeAt(0).getBoundingClientRect()
  pages: number[];             // page number(s) the selection spans (1 or 2 in double mode)
  pageRect: DOMRect | null;    // bounding rect of the first selected page element
  inTextLayer: boolean;        // anchorNode is inside a .textLayer
}
```

- Menu **variant A (selection)** opens when `text.length > 0` and `inTextLayer`.
- Menu **variant B (default)** otherwise. A right-click on a word with nothing
  selected does *not* auto-select it in v1 (keep behavior predictable); candidate for
  a later "select word under cursor" enhancement.

### 2.3 Menu items

**Variant A — selection menu** (right-click on selected text):

| Item | Shortcut hint | Action | Availability |
|---|---|---|---|
| Ask AI | | Opens capture flow: quote + optional question → agent (falls back to `AgentPanel` with the quote prefilled until P4 cards exist) | agent connected |
| Visualize this | | Send selection to the visualization pipeline (artifact spec → companion window) | P5; disabled with tooltip before |
| Save | `S` | Quick-save quote as a card/note sidecar entry (P2/P4); until then, disabled tooltip | P2 |
| Search this paper | `F` | Opens the SEARCH sidebar tab (W3) prefilled with the selection | always |
| Define / lookup | | Jump to where the term/symbol is defined — resolves against the `AGENTS.md` document map (notation + hotspots) from P3 | P3 |
| Highlight ▸ | | Submenu: Yellow / Green / Blue / Pink → persist highlight anchor `{page, quads, text, color}` | P2 (submenu renders now; items disabled until P2) |
| Capture region | | Crop the selection rect at 2× via the server (`region crop`, PLAN §5) → attach to a note or send to vision model | P2 |
| Copy | `Ctrl+C` | `navigator.clipboard.writeText(text)` | always |
| Clear selection | | `sel.removeAllRanges()` | always |

Separator rules: agent actions (top block) | paper actions (middle) | clipboard (bottom).

**Variant B — default menu** (no selection):

| Item | Shortcut hint | Action |
|---|---|---|
| Copy | | Copy current selection if any exists in the app (disabled when none) |
| Select all | `Ctrl+A` | Select the text layer of the visible page(s) — *not* the whole document |
| — | | |
| Previous page | `←` | Existing `navigate(-1)` |
| Next page | `→` | Existing `navigate(1)` |
| Zoom in / Zoom out / Reset zoom | `Ctrl +/−/0` | W1 actions |
| Fit width | | `setZoom(1)` |
| Toggle single/double page | | Existing mode toggle |
| — | | |
| Open settings | | Switch sidebar to SETTINGS tab |

(`Ctrl+A` must also be intercepted in the same capture-phase key handler as W1 to
prevent native select-all of the whole DOM.)

### 2.4 Component design

- `src/components/ContextMenu.tsx`: controlled component
  `{ variant, x, y, context, onClose }`. Portal to `document.body`
  (`ReactDOM.createPortal`), `position: fixed`.
- **Positioning**: open with the menu's top-left at the cursor; flip left when
  `x + menuWidth > innerWidth`, flip up when `y + menuHeight > innerHeight`; measure
  with a hidden render + `getBoundingClientRect` before painting (one frame).
- **Keyboard**: `Esc` closes; `↑/↓` move; `→` enters submenu; `Enter` activates;
  first item is auto-focused; disabled items are skipped by arrow navigation but
  shown greyed.
- **State**: `App.tsx` holds `{open, x, y, context}`; the `contextmenu` listener and
  the W1 key handler live in one shared hook `src/hooks/appChrome.ts` so the
  interception logic stays in one testable place.
- **Styling**: dark menu consistent with the sidebar (NOTES.md "dark companion
  sidebar"); 1 px border, subtle shadow, section separators, shortcut hints right-
  aligned, disabled items at 45% opacity with tooltip on hover.

### 2.5 Action dispatch layer

`src/lib/selectionActions.ts` — every menu item maps to a function with the same
signature `(ctx: SelectionContext) => void`, each declaring `availableInPhase`. This
is the single seam where P2 highlight anchors, P3 define-lookup, P4 cards, and P5
visualize plug in later without touching the menu component.

### 2.6 Acceptance

- [ ] Right-click anywhere in the reading surface opens the custom menu; the native
      menu never appears (except inside inputs/textareas).
- [ ] Selection menu shows correct enabled/disabled items for the current phase;
      Copy and Search this paper work end-to-end on day one.
- [ ] Menu opens inside the viewport on every edge/corner right-click; keyboard
      navigation works; `Esc`/outside-click closes.
- [ ] Clipboard round-trip verified: select → menu → Copy → paste elsewhere.

---

## 3. W3 — Custom in-paper search (browser find deactivated)

### 3.1 Suppression

Intercepted in the same capture-phase key handler as W1:

| Native trigger | Remap |
|---|---|
| `Ctrl/Cmd + F` | Open the SEARCH sidebar tab, focus its input (prefill with selection if any) |
| `F3`, `Ctrl + G` | Next hit |
| `Shift + F3`, `Ctrl + Shift + G` | Previous hit |
| `Esc` (search focused) | Clear hits, close search panel highlights |

### 3.2 UI — SEARCH sidebar tab

Sidebar gains a third tab: `AGENT · SEARCH · SETTINGS` (`App.tsx` `Tab` union gains
`"search"`). Panel layout:

```
[ input                    × ]      ← clear button
[ Aa ] [ word ]  p.12/37 indexing…   ← case toggle, whole-word toggle, status line
─────────────────────────────────────
p. 3 · 2 hits
  …text <mark>morphogen</mark> field…
p. 4 · 5 hits
  …
─────────────────────────────────────
12 hits on 5 pages · Enter next · Esc clear
```

- Input debounced 200 ms; results grouped by page, newest page order ascending.
- Clicking a result: `setPage(p)` (respecting double mode pairing) → highlight all
  hits on that page → the "current" hit pulses; Enter/Shift+Enter cycle through
  hits across pages.
- Status line shows progress while indexing ("Indexing p. 4/37…") then summary.

### 3.3 Engine

- **Extraction**: per page, `doc.getPage(n).getTextContent()` → join items, using
  `item.hasEOL` to insert line breaks, then collapse whitespace. Cache
  `Map<number, string>` on the module; built lazily on first search and reused
  across searches (and later by Ask-AI's `search_document` tool — one cache serves
  both, PLAN §3.3).
- **Indexing**: pages processed in chunks of 5 via `requestIdleCallback` (fallback
  `setTimeout 0`) so a 800-page scan never blocks typing; results stream in as pages
  complete.
- **Matching**: v1 = case-insensitive substring; the `Aa` toggle switches to
  case-sensitive, `word` toggle to word-boundary matching. No regex in v1.
- **Hit highlighting on the page**: overlay approach — for the navigated-to page,
  re-run `getTextContent()` with `item.transform` to compute each text item's rect,
  locate hit substrings, and render absolutely-positioned `.search-hit` divs (yellow,
  30% alpha) over the page element; `.search-hit.current` gets a stronger outline.
  This avoids depending on `pdfjs-dist/web/pdf_viewer`'s `PDFFindController` (which
  would drag in the full viewer component library). If a future pdf.js version makes
  `PDFFindController` cleanly importable, swapping is an allowed refactor.
- **Clearing**: leaving the SEARCH tab or pressing `Esc` removes all overlays and
  resets the hit cursor.

### 3.4 Integration

- W2 "Search this paper" → opens SEARCH tab, prefills input, runs immediately.
- The same extracted-text cache backs the future `search_document` agent tool (P3+),
  so the agent answers "where does Turing define morphogen?" from the identical index.

### 3.5 Acceptance

- [ ] `Ctrl+F` never opens the native find; the SEARCH tab opens and focuses instead.
- [ ] Searching a 37-page PDF yields grouped, correct results with snippets;
      clicking navigates and highlights; Enter cycles; Esc clears.
- [ ] Typing remains responsive while a large document is indexing (progress visible).
- [ ] Search survives double-page mode (hits shown on the correct sub-page).

---

## 4. Keyboard map (final state, app-wide)

| Keys | Action |
|---|---|
| `←` / `→` | Previous / next page (existing) |
| `Ctrl` `+` / `−` | Paper zoom in / out |
| `Ctrl` `0` | Fit width |
| `Ctrl` wheel / pinch | Paper zoom |
| `Ctrl+F` / `F3` | Open search / next hit |
| `Shift+F3` | Previous hit |
| `Ctrl+A` | Select visible page text |
| `Esc` | Close menu / clear search / clear selection |

All handled by the single capture-phase listener in `src/hooks/appChrome.ts`; all
no-ops when typing in `input`/`textarea`/`contenteditable`.

## 5. Implementation plan

| Workstream | Effort (PLAN.md scale) | Suggested slot |
|---|---|---|
| W1 Paper zoom | S | Immediately (P0.5) — touches only `PdfViewer.tsx` + new hook |
| W2 Context menu | M | Shell + Copy/Select-all/page actions now; Highlight & Capture region light up in P2; Ask AI in P4; Visualize in P5 |
| W3 Custom search | M | Extraction + panel now; hit-overlay polish rides along with P2 selection work |

Order within a phase: W1 → W2 shell → W3, then menu items activate as their phases
land via `selectionActions.ts`.

## 6. Risks & decisions

- **Paste in the custom menu**: needs clipboard-read permission; decision — keep the
  native menu inside editable fields rather than shipping a broken paste.
- **Browser zoom suppression is best-effort at OS level**: OS/accessibility zoom keys
  are invisible to the page; accepted.
- **Hit overlay vs text-layer highlighting**: overlay rects computed from
  `getTextContent` transforms are approximate for rotated/skewed text (rare in
  papers); accepted for v1, revisit if the demo set shows drift.
- **Select-all scope**: page-visible only, not whole document — deliberate, matches
  the reading mental model.
- **Search index reuse**: one text cache serves both UI search and the future agent
  `search_document` tool; do not fork the logic.
