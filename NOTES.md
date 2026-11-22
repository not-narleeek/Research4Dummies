# Interface notes — video walkthrough (45 s, no audio, CapCut outro)

App: local web app at `localhost:8110`. Demo doc: Turing, *The Chemical Basis of Morphogenesis* (37 pages). Layout: PDF reader center (~70%), dark companion sidebar right (~30%). Top bar: `Library` button · doc title + author · page indicator (`p. 2 of 37`) · view controls (single/double page, zoom) · `Open…` · sidebar tabs `FINDINGS` / `NOTES` · notes-file picker.

## Screens

### 1. Reader + empty FINDINGS state
- Sidebar explains itself: **"Highlight a passage, right-click, and find its connections."**
- Four connection categories, each with a one-line definition:
  - **Echoes** — who quotes or alludes to it
  - **Interpretations** — how it's read, including readings that differ
  - **Before** — what shaped it
  - **After** — what it went on to shape

### 2. Highlight → capture flow
- User highlights text ("MORPHOGENESIS" on title page; later the word "Zygote").
- Sidebar opens a capture card: **NOTE OF PAGE 2** with the quoted text, a free-text question field ("what is a zygote?"), and two options: ☑ **Save to notes**, ☑ **Ask the companion** → buttons `Cancel` / `Save & ask`.
- Keyboard affordances shown: `SHIFT+ENTER` newline · `ESC` cancels · Enter saves.

### 3. FINDINGS — streaming search
- Card header: `NO. 1 · "MORPHOGENESIS*" · P: 2 · 2 WORDS · Save`.
- Status line streams the query as it evolves: "SEARCHING — Searching for Turing morphogenesis* 1952…" → rewrites itself ("Searching for Morphogenesis Mathematical Biophysics* 1959…") — i.e. multiple search iterations are generated and shown live.

### 4. Finding card (result)
- A synthesized **definition** of the highlighted concept at top.
- Category tabs with counts: `Echoes 2 · Interpretations 3 · Before 2 · After 2`.
- Items per category: author(s) in caps, linked title, 1–2 sentence relevance summary, per-item `Save` button.
- **`DIFFERS` badge** on interpretations that read the passage against the grain (e.g. Eric Davidson "dismissed reaction-diffusion self-organization as untestable speculation…"; Francis Crick also flagged).
  - Echoes examples: Philip Ball & Matthew Webber (Royal Society commentary tracing reach from developmental biology into geomorphology); Alfred Gierer & Hans Meinhardt (referee pointed them to Turing's paper).

### 5. Ask the companion (free question)
- From the capture card with a question typed: **MY QUESTION** "what is a zygote?" → **ANSWER TO YOUR QUESTION** panel, multi-paragraph answer that ties back to the reading context ("In Turing's context, the zygote is the starting point from which…").
- **SOURCES** list (numbered): *Encyclopædia Britannica — Zygote*, *Wikipedia — Zygote*, each with a one-line "why this source" note and its own `Save`.
- Status chip `Saved` once stored; footer input "Add a thought (optional), then Enter to save" + `Cancel` / `Save`.

### 6. NOTES tab
- Saved notes stack top→bottom, newest capture first: `NO. 2 · "Zygote*" · P: 2 · 1 WORD` then `NO. 1 · "MORPHOGENESIS*"`.
- Each note keeps: quote, page, word count, your thought/question, companion answer (or definition), category counts (Echoes 2 · Interpretations 3 · Before 2 · After 1), and the saved item lists.

### 7. Library view
- Header: **Library · 6 BOOKS**. Toolbar: `Covers: page 1` (dropdown, switchable to `Covers: art`) · `Select` · `Import folder…` · `Open…` · `Back to reading`.
- Card grid; each card: cover thumbnail, title, author (small caps), status line:
  - `p. 2 of 37 · 5% · Reading now · Last read: now · Notes: <title>.notes.md`
  - `p. 1 of 19 · 13% · Last read 3 min ago · No notes file`
  - `Not started · Added 13 min ago · No notes file`
- Demo library: Turing (Morphogenesis), Karl Sims (Evolving Virtual Creatures), Thomas S. Ray (An Approach to the Synthesis of Life), Chris Langton (Computation at the Edge of Chaos), Craig Reynolds (Flocks, Herds, and Schools), Bedau et al. (Open Problems in Artificial Life).

## Functional inventory
1. PDF reader with page navigation, single/double page, zoom, page indicator.
2. Library of PDFs: folder import, cover thumbnails (page-1 or art mode), reading progress + "reading now" state persisted.
3. Text highlight → capture card (quote + optional question) → save / ask.
4. Passage connections pipeline: LLM-generated evolving search queries (streamed live) → results grouped Echoes / Interpretations / Before / After, each item summarized with citation-link, per-item save; dissenting readings flagged `DIFFERS`.
5. Free Q&A grounded with sources, each source justified + saveable.
6. Markdown notes sidecar `<book title>.notes.md`, user-selectable per book; notes tab mirrors its content.
7. Inline "add a thought" annotation on any answer/finding.
