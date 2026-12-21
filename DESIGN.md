# DESIGN.md - Research4Dummies

## Context (from discovery)

- Artifact type: a reading application (a PDF reader) with an AI conversational companion and a settings surface; regions: the page, the bar over it, the notes drawer, the note card, the agent sheet, the library shelf, the settings sheet, the plot frame.
- Positioning: technical and editorial. A desk a paper lies on, with the reader's pen and marker beside it.
- Audience: researchers reading papers (arXiv, LaTeX-set) and keeping what matters | Primary action: read the page and keep a passage of it as a note.
- Adjectives: quiet, exact, warm, read, kept.
- Visual word translations:
  - quiet -> the chrome is one dark ground with hairlines; nothing glows, nothing is glass, no card carries a shadow unless it is a sheet of paper
  - exact -> one icon stroke (1.5), squared caps, a 4px radius, mono for every readout, tabular numerals
  - warm -> a graphite ground with a warm hue (OKLCH 80), not a blue-black
  - read -> the paper's words are set in the serif wherever the app shows them again (titles, quotes, answers); the app's own words in the sans
  - kept -> the marker stroke: the reader's mark on the page is carried into every place the passage reappears
- Aesthetic essence (3 words): desk, paper, marker.
- Single-minded proposition: the page is the brightest thing on the screen; everything else is furniture around it.
- References: admire the typographic restraint of a printed journal page and the quiet chrome of read-later apps; avoid dashboard gradients, glass panels, purple-on-dark AI chrome, and Tailwind's indigo.
- Mode: dark | Density: balanced; dense in the bar and the drawer, airy around the page.
- Constraints: React + plain CSS (`web/src/index.css`, `web/src/tokens.css`), pdf.js text layer untouched, KaTeX for math, a sandboxed plot frame that cannot read the app's tokens (`web/src/motion-frame/motion.css` repeats the values it needs), WCAG 2.2 AA, `NOTES.md` layout (37px bar, notes drawer on demand, note card centered over a scrim).

## Aesthetic

- Direction: bespoke, "Desk". Closest to Editorial (rules instead of cards) and Swiss (one accent under restraint); diverged by a warm graphite ground and by letting the paper's serif into the chrome.
- Defining trait: boxes are for paper. A note card, a dialog and a cover are sheets (ground `--bg-1`, hairline edge, the one shadow); everything else is separated by a rule or by its ground, never by a border and a shadow together.
- Signature move: the marker stroke. A passage kept on the page is marked in yellow there (`.highlight`, the stroke on the paper) and the same stroke is drawn behind its words in every list, quote and mention that shows them again (`.marked`); the accent's gold marks what is the reader's (their questions, comments, the notes count).

## Typography

- Display: Source Serif 4 Variable (`--font-paper`; the paper's words: titles, quotes, answers, dialog titles) | source: Fontsource (`@fontsource-variable/source-serif-4`, with its italic) | license: OFL
- Body: Source Sans 3 Variable (`--font-ui`; the app's words) | source: Fontsource (`@fontsource-variable/source-sans-3`) | license: OFL
- Mono: Source Code Pro (`--font-mono`; page indicator, zoom, readouts, paths, LaTeX, settings detail) | source: Fontsource (`@fontsource/source-code-pro`) | license: OFL
- Scale: ratio 1.25 (major third), base 14px

| step | size | line-height | use |
|------|------|-------------|-----|
| lg | 22px | 1.3 | shelf and dialog titles |
| md | 17.5px | 1.6 | the companion's answers in the note card |
| sm | 14px | 1.5 | body, buttons, fields |
| xs | 12px | 1.4 | labels, meta, readouts; nothing is set smaller |

- Weights: 400 / 500 / 600 | Measure: answers 62ch in the card, 40ch in the sheet | Tracking: labels `0.06em` in small caps (`--track-label`); titles `-0.01em`.
- KaTeX inherits the serif inside answers (`.artifacts-split .artifact-text .katex`).

## Color

- Strategy: the indigo-on-dark AI look is the thing to not be. A warm graphite ground with three strengths of ink, one accent (the reader's marker, a yellow-gold that reads on dark and is the yellow of a real highlighter on white), and one cool second (the pen, for what is live under the pointer on the page and for links).
- Distribution: 60 ground and ink / 30 paper white / 10 accent and pen.
- Palette (role -> OKLCH | hex):

| role | OKLCH | hex | use |
|------|-------|-----|-----|
| bg-0 | 0.175 0.005 80 | #12100e | the bar, the desk, the wells |
| bg-1 | 0.205 0.005 80 | #181715 | a panel, a sheet, the note card |
| bg-2 | 0.24 0.005 80 | #201f1d | a raised row, a field |
| bg-3 | 0.285 0.005 80 | #2b2a27 | under the pointer |
| bg-page | 0.245 0.005 80 | #22201e | the desk the paper lies on |
| line | 0.31 0.006 80 | #32302d | a hairline |
| line-strong | 0.52 0.006 80 | #6b6965 | a control's edge (3.0:1 on bg-2, 3.3:1 on bg-1) |
| ink | 0.93 0.006 85 | #eae8e3 | what is read first |
| ink-bright | 0.98 0.004 85 | | the primary button under the pointer |
| ink-2 | 0.78 0.008 85 | #bab7b2 | what is read second |
| ink-3 | 0.68 0.008 85 | #9a9893 | labels and meta (4.98:1 on bg-3) |
| accent | 0.8 0.14 84 | #e8b543 | the marker, on the chrome |
| marker | 0.897 0.182 97 | rgb(250 204 21) | the stroke on the white page |
| pen | 0.76 0.075 240 | #85b8dc | live on the page, links, the curve |
| pen-line | 0.55 0.16 242 | rgb(0 120 197) | the outline on white paper (4.7:1) |
| ok | 0.8 0.1 150 | #8ed09c | kept, checked |
| err | 0.7 0.15 25 | #ed756e | failed |
| paper | | #fff | the sheet |

- Dark mode only: the app is dark by design (the page is the light).
- Status is never colour alone: every coloured state carries its word (Checked, Not checked, IN USE, a DIFFERS border and label).

## Spacing, radius, shadow

- Spacing base: 4px; scale 4, 8, 12, 16, 20, 24, 32 (`--s-1` to `--s-8`); the 37px bar takes half steps (6px, 10px, 14px).
- Radius: 3px (`--r-xs`: a stroke, a badge, a mark), 4px (`--r`: controls, chips, the frame's badge), 8px (`--r-lg`: sheets, cards, dialogs, covers), the pill for a count.
- Shadow approach: defined edge for everything; the one soft shadow (`--shadow-sheet`) belongs to paper only (the note card, the dialog, a cover under the pointer). Never both on one element.

## Layout and composition

- Grid: the page has the whole width; the bar (37px) puts the document at its left and what the reader does at its right; the notes are a drawer on demand; the note card is centered over a scrim with two asymmetric columns (0.9fr / 1.1fr, divided by a rule) over a full-width foot.
- Spacing rhythm: tight within a group (a label and its field 6px; rows in the drawer 2px), generous between sections (a sheet's sections 24px).
- Signature layout move: the page is the light. Every other surface is darker than it and nothing is drawn on it except the reader's marks.
- Density: balanced | Scanning: F in the drawer and the sheet, Z across the bar.
- Responsive: desktop-first; the note card's columns give way to a stack under 760px; the plot frame's chips stack in a frame narrower than 350px (a container query).

## Components and states

- Button hierarchy: one primary per surface (filled `--ink`, `--ink-bright` under the pointer, text in `--bg-0`), secondary outlined (`--line-strong` edge), tertiary as plain words; never coloured by meaning. A destructive word (Disconnect, Remove) is a quiet tertiary in `--err`.
- States: every control has hover (ground `--bg-3`), active, focus-visible (a 2px gold ring, drawn inward where children clip), disabled (`--ink-disabled`, no tooltip); a save waits for a check with its state written in words.
- Inputs: a visible label above each field (settings), the correct type, inline errors that keep the input; a focused field carries the gold ring.
- Tables and lists: text left, numerals right in tabular mono; light row separators; the cards table in `AGENTS.md` is not UI.
- Overlays: the note card (centered, scrim, Escape, focus returns to the note), the sheets (right, from under the bar), the dialog (centered sheet), the mention list (a popover over the composer, 6px clear of its focus ring).
- Empty / loading / error: the agent's log says how to start; a note never asked about says so and offers the verb; loading is a word in the trace (`Looking up the agent in use…`); an error says what and offers Try again.
- Focus ring: `outline: 2px solid var(--accent)`, offset 1px (inward, -2px, for segmented buttons, rows, the composer).

## Motion

- Duration scale: 120ms (hover, press) / 160ms (entrances, fades) / 240ms (a sheet) / 1.6s (the flash of a note just kept, the one long one).
- Easing: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`; no bounce, no elastic.
- What animates: transform and opacity only (entrances: card, sheet, drawer, toast, float; the chevron's turn); reduced-motion: entrances become a fade and the flash is dropped (`prefers-reduced-motion` blocks in index.css and motion.css).
- Signature motion: the sweep of the moving variable across the plot; the gold dot is the value.

## Iconography

- Set: drawn in `web/src/Icon.tsx` (13 glyphs: close, arrow-up-right, copy, check, redo, chevron-down, arrow-up, caret-right, arrow-left, arrow-right, plus, settings) | grid: 16 | stroke: 1.5 | caps and joins: square, mitre | radius match: squared, as the 4px radius.
- No text glyph stands for an icon (no ✕ ↗ ⧉ ✓ ↻ ⌄ ▸ → ← ↑); each is decorative (`aria-hidden`), the control carries the name.

## Imagery and illustration

- Mode: the page itself (pdf.js canvas), page-1 covers and typographic art covers (PyMuPDF), the plot (SVG, in the frame).
- Rules: a figure's note shows the crop as the page prints it; a missing book's cover is greyed to 45%.
- Avoid: decorative gradients (the one gradient is the marker stroke), glass, glows, stock illustration.
- Text-over-image contrast: nothing is set over the page except the reader's marks.

## Accessibility

- Contrast: checked by script over the tokens' real text/ground pairs (113 pairs, the lowest real one 4.97:1; boundaries `--line-strong` 3.0:1, the pen's outline on white 4.7:1) | Focus: visible, gold, 26 `:focus-visible` rules, no `outline: none`
- Keyboard: fully operable (bar, drawer `N` / `Ctrl+K`, `Esc` everywhere, the long source of a note opens from the keyboard, the mention list is a listbox) | Targets: 28px icon buttons in a 37px bar, 32px and up elsewhere
- Color independence: yes (every state carries its word) | Reduced motion: yes (6 blocks) | Notes: the document never scrolls (pdf.js's scratch canvas is taken out of the flow), so the bar is never scrolled away.

## Tokens (source of truth)

`web/src/tokens.css`:

```css
:root {
  --font-ui: "Source Sans 3 Variable", "Source Sans Pro", system-ui, sans-serif;
  --font-paper: "Source Serif 4 Variable", "Source Serif Pro", Georgia, serif;
  --font-mono: "Source Code Pro", ui-monospace, "SF Mono", Menlo, monospace;
  --text-xs: 12px; --text-sm: 14px; --text-md: 17.5px; --text-lg: 22px;
  --s-1: 4px; --s-2: 8px; --s-3: 12px; --s-4: 16px; --s-5: 20px; --s-6: 24px; --s-8: 32px;
  --r-xs: 3px; --r: 4px; --r-lg: 8px; --r-pill: 999px;
  --shadow-sheet: 0 1px 2px rgb(0 0 0 / 0.35), 0 6px 18px rgb(0 0 0 / 0.45);
  --bg-0 … --bg-page, --line, --line-strong, --ink, --ink-bright, --ink-2, --ink-3,
  --ink-disabled, --scrim, --paper, --accent, --marker-rgb, --pen, --pen-line-rgb, --ok, --err;
  --t-fast: 120ms; --t-base: 160ms; --t-slow: 240ms; --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
}
```

- Adapter: plain CSS custom properties; `web/src/motion-frame/motion.css` repeats the subset the sandboxed frame needs (it has an opaque origin and cannot import the app's sheet).

## Cards and surfaces

- Sheets (the note card, the dialog, a cover): `--bg-1`, a hairline, `--r-lg`, the one shadow. Panels and the drawer: `--bg-1`, a hairline on their inner edge, no radius, no shadow. Fields, chips, the readout badge: `--bg-2`, a `--line-strong` or `--line` edge, `--r`.
- Nesting: no box inside a box. The plot frame is no box of its own (the plot and its deck stand on the column's ground); chips are the deepest box.

## Slop audit

- Date: 2026-12-21 | Result: fixed 19 tells, pass
- Caught and corrected: Inter/system-ui as the primary face (now the Source superfamily); ~40 literal hex colours (now 15, all tokens with hex fallbacks); the Tailwind indigo accent and the cyan-to-emerald gradient on the curve (now the marker's gold and the pen's blue, flat); glow shadows on the bar, the drawer and the count (now none); hairline border and shadow stacked on the note card, the dialog and the covers (now the shadow only); a gradient panel background and a glass blur under the bar; radius 6/8/10/12/16/999 at once (now 3/4/8/pill); text glyphs as icons; placeholder-as-label in settings; pills coloured by kind (figure/math) with no word; `@media (prefers-reduced-motion)` honoured in 6 blocks (entrances become fades); the deck of a plot had inline labels (its rows broke) and the x labels of a plot were placed from a stale height (they fell over the deck); a blank agent log (now one line that says how to start); the mention list sat on the composer's focus ring (now 6px clear, with its whole edge); the mention list's edge was a stub without a bottom; the document scrolled by pdf.js's scratch canvas (now out of the flow); a form label in the mono face.
- Craft layer: every control has hover, focus-visible, disabled; entrances under 300ms except the kept-note flash; one icon grid and stroke; targets 28px and up in the bar.
- Accessibility gate: contrast by script (above), focus by tabbing the bar (9 stops, each with a 2px ring), reduced motion, labels on every settings field, the long source of a note operable from the keyboard.

## Changelog

- 2026-12-21: the design system written (tokens, the icon set, the frame's styles) and the whole interface rebuilt on it; the plot frame's deck and readout fixed; the agent's empty state.
