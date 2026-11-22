# AGENTS.md — Research4Dummies

Instructions for AI coding agents working in this repo. (This is the **repo-level** agent file; per-book `AGENTS.md` sidecars described below are a *product artifact* the app generates — don't confuse the two.)

## What this project is

Local-first PDF research reader where a user-connected AI agent manages the app's functionality. On first open of a document the agent writes a per-document `AGENTS.md` memory sidecar (document map, notation, reader requirements, reading state); while reading it explains complex content, renders mathematics, and generates visualizations of abstract expressions in a companion window beside the paper. Everything the user saves persists as plain markdown sidecars and is restored on reopen.

Before any non-trivial work, read:

- `PLAN.md` — goals G1–G7 with acceptance criteria, phases P0–P9, risks. Definition of done = the phase's acceptance row.
- `NOTES.md` — interface reference from the demo walkthrough (layout, card structures, copy, keyboard affordances).

## Current state

Planning phase — no code yet. Work starts at P0 (skeleton + agent connectors). Do not skip phases or pull later-phase features (P5 artifacts, P7 research graph) into earlier work.

## Stack decision (resolve at P0)

Not yet chosen. Default unless the user says otherwise: **FastAPI (Python) server + React/TypeScript web app**. Rationale: PyMuPDF, arXiv/LaTeX fetching, and future OCR tooling are Python-native. Dev server on port `:8110` (matches the demo). Monorepo layout: `web/` + `server/`.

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
