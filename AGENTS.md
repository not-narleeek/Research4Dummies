# AGENTS.md — Research4Dummies

Instructions for AI coding agents working in this repo. (This is the **repo-level** agent file; per-book `AGENTS.md` sidecars described below are a *product artifact* the app generates — don't confuse the two.)

## What this project is

Local-first PDF research reader where a user-connected AI agent manages the app's functionality. On first open of a document the agent writes a per-document `AGENTS.md` memory sidecar (document map, notation, reader requirements, reading state); while reading it explains complex content, renders mathematics, and generates visualizations of abstract expressions in a companion window beside the paper. Everything the user saves persists as plain markdown sidecars and is restored on reopen.

Before any non-trivial work, read:

- `PLAN.md` — goals G1–G7 with acceptance criteria, phases P0–P9, risks. Definition of done = the phase's acceptance row.
- `NOTES.md` — interface reference from the demo walkthrough (layout, card structures, copy, keyboard affordances).

## Current state

P0 to P2 and the non-agent part of P8 are done. The FastAPI server (`server/app`) has the library (`library.py`: SQLite book list, reading progress and highlight anchors, the exported notes file; `pdfs.py`: PyMuPDF metadata, page-1 covers and typographic art covers; files are referenced in place), `sidecars.py` (a captured passage becomes a markdown card in `book.r4d/cards/` beside its PDF, numbered in order, and "Export .md" renders all of a book's cards into `book.r4d/<title>.notes.md`), the three connector types (`api_key`, `local`, `oauth-claude`), the tool-calling `AgentRuntime` behind the `/api/agent/chat` SSE endpoint (tools: `get_reader_state`, and for the open book `read_page` — its figures as images on request — `get_document_map`, `search_document`, `show_equation_motion` — a declarative spec (`motion.py`) shown by a renderer in a sandboxed iframe (`web/motion.html`, `sandbox="allow-scripts"`, CSP meta: own scripts, styles, fonts only; the host `EquationMotion` sends the spec by `postMessage`) as a plot whose moving variable sweeps and whose other symbols are sliders; one in-memory conversation per book, per server run; an answer the reader keeps becomes a `kind: qa` card hanging on the note it was about, `POST /api/agent/answers`; an element kept again (same page, same boxes, same words) is its note already kept (`library.add_highlight`; each note carries its `content_id`); what the agent is asked to make of a note — Explain, Visualize, Find connections (`artifact` on its answer card, the shown connections kept as cards) — is kept on the note when the agent is done, without a further click, and read by one component (`web/src/panels/Artifacts.tsx`) from the note card in the sidebar and from the hovercard over the page, where every noted element now opens its hovercard; `read_agents_md` / `edit_agents_md`, the last writing lines of the map only); the first open of a document starts a background job (`bootstrap.py`, `POST /api/books/{id}/memory`, step shown and cancellable in the MEMORY tab) that writes `book.r4d/AGENTS.md` at once from the file's title and outline and then has the agent fill what the document does, its notation and its hard passages from a sample of pages, while the app keeps the file's `Reading state` and `Companion cards` sections current as the reader reads and keeps cards; the React client (`web/src`) has the library view, the pdf.js viewer (resume, progress, selection into highlights: text is kept by dragging over it, its words read back from the page's text layer (`POST /api/books/{id}/pages/{n}/text`); an equation or a figure — graph, table, diagram, image — is outlined under the pointer and kept whole from the server's page layout, `GET /api/books/{id}/pages/{n}/blocks`, an equation with LaTeX transcribed from the layer's layout (`POST /api/books/{id}/pages/{n}/equation`; the card's `latex`, rendered with KaTeX in the panel and printed as `$$…$$` in the notes file). When an equation is captured and an agent is connected, the capture card shows that reading at once and the client has the agent read the equation from a 3× crop and correct it (`transcribe.py`, `POST /api/books/{id}/pages/{n}/equation/check`: a tool-less turn, its answer taken only as one balanced expression of LaTeX); the card shows the corrected LaTeX before the note is saved, `CHECKED BY THE AGENT`, or the first reading, `NOT CHECKED`, with the reason. A save waits up to 20 s for a check still running; the card is then written once with `latex` and `latex_by`) the NOTES, AGENT and SETTINGS panels (capture card: Save, or Explain / Visualize / Ask, which save the note and turn to the agent; agent answers render KaTeX and can be kept as notes); in AGENT, `@` lists the open book's notes and a picked `@No.n` reaches the agent with the message (the `notes` field of `POST /api/agent/chat`, inlined by `message_with_notes`). Tests run against synthetic PDFs, fake providers and a fake keychain only — no real provider is exercised by tests. The sandboxed frame has an opaque origin, so its scripts and fonts are cross-origin requests from `null`: any server that serves the built app must answer them with `Access-Control-Allow-Origin: null` (the Vite dev and preview servers are set to, `vite.config.ts`).

The library home is a catalog (`web/src/library/`): one grid or dense list of the library's papers, filtered by the rail's views (All papers, Inbox, Reading now, Has notes, Needs attention), by projects and by tags, and by a search over titles, authors, tags, projects and note text. Projects are many-to-many (`routers/catalog.py`, `/api/projects`; a paper in several projects appears once in All papers), each with a colour, a count and a bibliography export (`.bib` / `.md`); Inbox is the papers in none. A card shows its cover on a mat, title, author and year, then only the signals it has (reading progress, notes count, project dots); the rest is under its hover actions (read, add to project, tag, pin, reveal, remove). A paper whose file is gone is listed under Needs attention with Relink, never as reading now.

A note card of a figure shows it as the page prints it (`GET /api/books/{id}/highlights/{hid}/crop`: the region the note anchors, PNG at 2×), because a PDF text layer mangles figures; a note of text shows its words, a note of an equation its LaTeX (the crop only when none could be made); quotes carry no control characters (a pdfTeX text layer maps tall delimiters onto them), in the cards as in the UI.

A document's `AGENTS.md` is its memory: written on first open by a background job (`bootstrap.py`: the outline at once, then the connected agent fills in what the document does, its notation and where it gets hard, from sampled pages; `agents_md.py` is the only way anything changes in it, one section or one map line at a time), and never shown to the reader: it is the app's business. The agent reads it with `read_agents_md` and changes the map with `edit_agents_md`.

The reader has no standing sidebar: the page has the whole width, the notes are a drawer opened on demand (`Notes (N)` in the bar, `N` / `Ctrl+K`, or a capture), and a kept note's card — what the agent made of it, in panes over a foot with `Ask about this note`, `Copy` and a comment of the reader's own (`PUT /api/books/{id}/highlights/{hid}/thought`) — opens centered in the viewport over a scrim when the pointer rests on the note (or a note is picked in the drawer), and stays there until dismissed.

The companion (`companion.py`, P6) offers its help once the reader rests 4 s on a page: a card floating over the foot of the page, with one button that sends a prefilled message down the one chat path and a bar that runs out in 12 s (it waits under the pointer), then dismisses it. What it offers comes from `AGENTS.md` alone, so no model is called until the button is pressed: a `Difficulty hotspots` entry naming the page ("Explain"), or a question the reader typed and whose answer they did not keep (`Open threads`, "Take it up again"; the thread closes when the answer is kept). At most one offer every 2 minutes per document, and a checkbox in Settings turns it off.
Settings (the reader sidebar's SETTINGS tab; `routers/preferences.py`, `GET`/`PUT /api/preferences`; the options are planned in `PLAN.md` §3.3) holds the agent connectors (one card each: connect, switch the one in use with `POST /api/providers/{kind}/activate`, disconnect one with `POST /api/providers/{kind}/disconnect`, another connected one taking over), how the reader wants to be explained to (`explain_style`, appended to the reading conversation's system prompt by `runtime.system_guide` and outranking a document's map), the page mode a document opens in, the companion's switch and its minimum gap between offers, and the Semantic Scholar key (`PUT`/`DELETE /api/preferences/semantic-scholar-key`, keychain under `research.S2_KEY`, read by `research.api_key` before `R4D_S2_API_KEY`).

The research graph (P7, `research.py`, `connections.py`): "Find connections" on a note sends the agent to two open catalogues over plain HTTP (OpenAlex for search, references and citing works; Semantic Scholar for citation contexts, retried past its rate limit and falling back to OpenAlex) with the tools `find_paper`, `search_research`, `citations_of`, `references_of`, each search shown as a status line while it runs. It shows what it found with `show_connections`: a definition and four groups, Echoes / Interpretations / Before / After, with `DIFFERS` on readings against the grain. Every item's link must be one a research tool returned in the same conversation, or the tool refuses and the agent searches again: the model never emits a link. An item is kept with Save as a `kind: connection` card (`POST /api/books/{id}/connections`), listed under its note, exported in the notes file and in `AGENTS.md`'s card table. No API key is needed; `R4D_S2_API_KEY` in the server's environment lifts Semantic Scholar's rate limit.

Visuals (P5): a spec is data, checked on the server (`motion.py`) and drawn in the sandboxed frame (`web/src/motion-frame/`) by a component of the app. Two kinds: `show_equation_motion` (one expression against its variable) and `show_phase_portrait` (a system $x' = f, y' = g$: direction field, streamlines, and the trajectory of a start point the reader moves). Not built: Plotly data plots, JSXGraph geometry, heatmaps, proof trees, mermaid.

Next: the rest of P5 above, if wanted. Do not skip phases or pull later-phase features into earlier work.

`server/app/assets/demo.pdf` is no longer served by the app. It is the 623-page anthology *The Essential Turing* (Copeland, ed., OUP 2006), not the 37-page 1952 paper that `PLAN.md` and `NOTES.md` name as demo and benchmark document; that paper is chapter 15 of the anthology (book p. 519). The anthology is copyrighted: do not publish the repo with it, and do not benchmark P3 against it.

## Stack (decided at P0)

**FastAPI (Python) server + React/TypeScript web app.** Rationale: PyMuPDF, arXiv/LaTeX fetching, and future OCR tooling are Python-native. API server on `:8110` (matches the demo); the Vite dev server on `:5173` proxies `/api` to it. Monorepo layout: `web/` + `server/`. Server-side PDF handling is PyMuPDF, which is AGPL-3.0 — settle that before publishing the app; app state is SQLite through the stdlib `sqlite3`.

## Hard invariants

1. **Local-first.** All persistent memory is plain markdown sidecars next to the PDFs (`book.r4d/AGENTS.md`, `book.r4d/cards/*.md`, `book.r4d/assets/`). SQLite only for app state (library, progress, highlight anchors, card index). No accounts, no cloud storage.
2. **Never rewrite a sidecar file wholesale.** Sidecars are user-editable documents: read → targeted edit → append. AGENTS.md changes go through the `edit_agents_md` tool semantics only.
3. **Reopen must not re-scan the PDF.** `AGENTS.md` is the resume cache (G2/P3 acceptance: agent answers "where was I" from AGENTS.md alone).
4. **Citations: tool-found URLs only.** The model never emits links from memory. Every research item (Echoes / Interpretations / Before / After) and every source must carry a URL returned by a tool call.
5. **Artifacts are declarative JSON specs** rendered by typed components (Plotly / JSXGraph / KaTeX / mermaid) inside a sandboxed iframe with CSP (no network, no storage). No free-form HTML/JS from the model, ever. Client-side validation with one error-feedback retry.
6. **Credentials in the OS keychain** (API keys, OAuth tokens). Never in SQLite, plaintext files, logs, or error messages.
7. **Document content is untrusted input.** Document-derived facts may only enter AGENTS.md `Document map` via explicit tool edits; they must never overwrite `Reader profile & standing requirements`.
8. **Math fidelity chain, in order:** arXiv LaTeX source (when detectable) → region crop at 2× + vision model → layout-aware text extraction. Never treat pdf.js/PyMuPDF text as equation truth.
9. **Provider parity.** Features must work through all three connectors (`api_key`, `local` OpenAI-compatible, `oauth` subscription). No provider-specific API shapes outside the adapter layer (`AgentRuntime`).
10. **Bootstrap is non-blocking.** First-open AGENTS.md job is async, interruptible, shows progress, samples outline/abstract/sections — never reads a large document end-to-end.

## Conventions

- One persistence mechanism per concern (SQLite for state, markdown for memory) — never add a second store for an existing concern.
- Streaming to the UI via SSE; the agent tool loop runs server-side.
- UI parity with `NOTES.md`: dark companion sidebar right, capture cards with quote/page/word-count, keyboard `Enter` save · `Shift+Enter` newline · `Esc` cancel.
- UI buttons ("Explain", "Visualize", "Ask") are prefilled agent invocations — one code path through the tool loop, no separate direct-to-LLM endpoints.
- New dependency = justified in the PR/commit message; boring choices preferred (see PLAN.md §7 for already-made ones).

## Commands

Run from the repo root:

| Where | Command | What |
|-------|---------|------|
| `web/` | `npm install` | install web deps |
| `web/` | `npm run dev` | Vite dev server on :5173, proxies `/api` → :8110 |
| `web/` | `npm run build` | typecheck (`tsc --noEmit`) + production build |
| `server/` | `uv sync` | create `.venv` + install deps (incl. dev group) |
| `server/` | `uv run uvicorn app.main:app --reload --port 8110` | API server on :8110 |
| `server/` | `uv run pytest` | tests |
| `server/` | `uv run ruff check .` | lint |

Smoke check after server changes: `curl localhost:8110/api/health`.
