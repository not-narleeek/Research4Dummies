# AGENTS.md — Research4Dummies

Instructions for AI coding agents working in this repo. (This is the **repo-level** agent file; per-book `AGENTS.md` sidecars described below are a *product artifact* the app generates — don't confuse the two.)

## What this project is

Local-first PDF research reader where a user-connected AI agent manages the app's functionality. On first open of a document the agent writes a per-document `AGENTS.md` memory sidecar (document map, notation, reader requirements, reading state); while reading it explains complex content, renders mathematics, and generates visualizations of abstract expressions in a companion window beside the paper. Everything the user saves persists as plain markdown sidecars and is restored on reopen.

Before any non-trivial work, read:

- `PLAN.md` — goals G1–G7 with acceptance criteria, phases P0–P9, risks. Definition of done = the phase's acceptance row.
- `NOTES.md` — interface reference from the demo walkthrough (layout, card structures, copy, keyboard affordances).

## Current state

P0 to P2 and the non-agent part of P8 are done. The FastAPI server (`server/app`) has the library (`library.py`: SQLite book list, reading progress and highlight anchors, the exported notes file; `pdfs.py`: PyMuPDF metadata, page-1 covers and typographic art covers; files are referenced in place), `sidecars.py` (a captured passage becomes a markdown card in `book.r4d/cards/` beside its PDF, numbered in order, and "Export .md" renders all of a book's cards into `book.r4d/<title>.notes.md`), the three connector types (`api_key`, `local`, `oauth-claude`), the tool-calling `AgentRuntime` behind the `/api/agent/chat` SSE endpoint (tools: `get_reader_state`, and for the open book `read_page` — its figures as images on request — `get_document_map`, `search_document`, `show_equation_motion` — a declarative spec (`motion.py`) shown by a renderer in a sandboxed iframe (`web/motion.html`, `sandbox="allow-scripts"`, CSP meta: own scripts, styles, fonts only; the host `EquationMotion` sends the spec by `postMessage`) as a plot whose moving variable sweeps and whose other symbols are sliders; one in-memory conversation per book, per server run; an answer the reader keeps becomes a `kind: qa` card hanging on the note it was about, `POST /api/agent/answers`; `read_agents_md` / `edit_agents_md`, the last writing lines of the map only); the first open of a document starts a background job (`bootstrap.py`, `POST /api/books/{id}/memory`, step shown and cancellable in the MEMORY tab) that writes `book.r4d/AGENTS.md` at once from the file's title and outline and then has the agent fill what the document does, its notation and its hard passages from a sample of pages, while the app keeps the file's `Reading state` and `Companion cards` sections current as the reader reads and keeps cards; the React client (`web/src`) has the library view, the pdf.js viewer (resume, progress, hover-and-click selection into highlights: the pointer outlines a text passage or a figure — graph, table, diagram, image — from the server's page layout, `GET /api/books/{id}/pages/{n}/blocks`) the NOTES, AGENT and SETTINGS panels (capture card: Save, or Explain / Visualize / Ask, which save the note and turn to the agent; agent answers render KaTeX and can be kept as notes); in AGENT, `@` lists the open book's notes and a picked `@No.n` reaches the agent with the message (the `notes` field of `POST /api/agent/chat`, inlined by `message_with_notes`). Tests run against synthetic PDFs, fake providers and a fake keychain only — no real provider is exercised by tests. The sandboxed frame has an opaque origin, so its scripts and fonts are cross-origin requests from `null`: any server that serves the built app must answer them with `Access-Control-Allow-Origin: null` (the Vite dev and preview servers are set to, `vite.config.ts`).
A document's `AGENTS.md` is its memory: written on first open by a background job (`bootstrap.py`: the outline at once, then the connected agent fills in what the document does, its notation and where it gets hard, from sampled pages; `agents_md.py` is the only way anything changes in it, one section or one map line at a time), and never shown to the reader: it is the app's business. The agent reads it with `read_agents_md` and changes the map with `edit_agents_md`.

The companion (`companion.py`, P6) offers its help once the reader rests 4 s on a page: a slim strip above the sidebar's panel, one button that sends a prefilled message down the one chat path. What it offers comes from `AGENTS.md` alone, so no model is called until the button is pressed: a `Difficulty hotspots` entry naming the page ("Explain"), or a question the reader typed and whose answer they did not keep (`Open threads`, "Take it up again"; the thread closes when the answer is kept). At most one offer every 2 minutes per document, and a checkbox in Settings turns it off.

Next: **P7** (research graph) and the rest of P5, both agent work. Do not skip phases or pull later-phase features into earlier work.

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
