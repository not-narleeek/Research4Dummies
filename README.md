# Research4Dummies

Local-first PDF research reader where a **user-connected AI agent manages the app**: on first open it writes a per-document `AGENTS.md` memory sidecar, explains complex content and mathematics, puts equations in movement in a companion window beside the paper, and traces a passage through the literature — and everything you save persists as plain markdown beside the PDF and is restored on every reopen.

## Screenshots

| | |
|---|---|
| ![Library shelf](docs/screenshots/library.jpg) | ![A passage kept as a note](docs/screenshots/capture-card.jpg) |
| The library: covers (page 1 or art), progress, resume where you left off. | Drag over text to keep it: the capture card, then **Save**, **Explain**, **Visualize** or **Ask**. |
| ![Note card](docs/screenshots/note-card.jpg) | ![Agent panel](docs/screenshots/agent.jpg) |
| Rest on a note: its card opens over the page with what the agent made of it. | The agent panel: one conversation per book, answers with KaTeX, `@` to refer to a note. |
| ![Equation capture](docs/screenshots/equation.jpg) | ![Equation in movement](docs/screenshots/motion.jpg) |
| An equation is outlined under the pointer and kept whole, as LaTeX transcribed from the page and checked by the agent. | **Visualize**: a declarative spec drawn in a sandboxed frame, the variable sweeping, the other symbols on sliders. |
| ![Figure capture](docs/screenshots/figure.jpg) | ![Notes drawer](docs/screenshots/notes.jpg) |
| A figure is kept as the page prints it; a note card shows the crop, never the mangled text layer. | The notes drawer: every note, kept answer and connection, exported to one `<title>.notes.md`. |
| ![Research graph](docs/screenshots/connections.jpg) | ![Settings](docs/screenshots/settings.jpg) |
| **Find connections**: Echoes / Interpretations / Before / After, every link tool-found, each item saved as a card. | Settings: connectors, how you want to be explained to, page mode, the companion's offers. |

The captures were taken reading *Attention Is All You Need* (Vaswani et al., 2017, [arXiv:1706.03762](https://arxiv.org/abs/1706.03762)); the paper's source is Apache-2.0.

## What it does

- **Library.** Import a folder (files stay in place): title, author, page-1 or art covers, `p. x of y · %` progress, resume on reopen.
- **Viewer.** pdf.js, single or 2-up, zoom, resume on the page you left.
- **Capture.** Drag over text to keep it as a note; an equation or a figure is outlined under the pointer and kept whole. Notes are markdown cards in `book.r4d/cards/` beside the PDF; **Export .md** renders them into `book.r4d/<title>.notes.md`.
- **Math fidelity.** An equation's LaTeX is read from the page layout, then the agent reads a 3× crop and corrects it (`CHECKED BY THE AGENT`, or the first reading, `NOT CHECKED`, with the reason).
- **Agent.** Explain, Visualize, Ask and Find connections are prefilled invocations down one tool-calling loop: the agent reads the page (its figures as images), the document map, and searches the document. An answer you keep becomes a card hanging on its note; what the agent made of a note stays on the note card.
- **Document memory.** First open starts a background job that writes `book.r4d/AGENTS.md` (outline at once, then what the document does, its notation, its difficulty hotspots) and keeps the reading state current — so reopen answers "where was I" without rescanning the PDF.
- **Visuals.** `show_equation_motion` (one expression against its variable) and `show_phase_portrait` (a system $x' = f,\ y' = g$ with a start point you move), drawn by a typed renderer inside a sandboxed iframe. No free-form HTML or script from the model, ever.
- **Research graph.** OpenAlex and Semantic Scholar lookups; items grouped Echoes / Interpretations / Before / After with `DIFFERS` on readings against the grain. Every link is one a tool returned in the same conversation.
- **Companion.** After 4 s on a page the document's memory calls hard, one discreet offer (explain the hotspot, take up an open thread); at most one every 2 minutes, off in Settings.
- **Connectors.** API key (Anthropic, OpenAI, GLM or any OpenAI-compatible endpoint), a local OpenAI-compatible server, or a Claude subscription over OAuth. Credentials live in the OS keychain.

**Status.** P0–P2 and P6–P7 built; P3's bootstrap and P4's explain engine built, the arXiv LaTeX-source fetch of the math chain (§5 of `PLAN.md`) not; P5 built for the two kinds above; the non-agent part of P8 built. Not built: Plotly data plots, JSXGraph geometry, heatmaps, proof trees, mermaid; the MCP bridge (P9); `UX-SPEC.md` and `SETTINGS-SPEC.md` are specs, not all of it implemented.

## Documentation

| File | Contents |
|------|----------|
| [`PLAN.md`](PLAN.md) | Product goals G1–G7, architecture, phases P0–P9 with acceptance criteria, risks |
| [`NOTES.md`](NOTES.md) | Interface reference from the demo walkthrough (layout, cards, keyboard affordances) |
| [`DESIGN.md`](DESIGN.md) | The "desk, paper, marker" theme: typography, color tokens, component rules |
| [`UX-SPEC.md`](UX-SPEC.md) | Interface spec, not yet implemented: paper zoom (Ctrl ±), custom context menu, custom in-paper search |
| [`SETTINGS-SPEC.md`](SETTINGS-SPEC.md) | Settings redesign spec: categories, lean agent setup, bring-your-own AGENTS.md |
| [`AGENTS.md`](AGENTS.md) | Rules for AI coding agents working in this repo |

## Structure

```
web/      React + TypeScript + Vite: library view, pdf.js viewer, notes drawer and note cards,
          AGENT and SETTINGS panels, the sandboxed plot frame (motion.html)
server/   FastAPI on :8110: library (SQLite + PyMuPDF covers), sidecars, AgentRuntime + provider
          connectors, document memory (bootstrap), research lookups, spec validation
docs/     screenshots
```

Everything a document accumulates lives beside it, as plain markdown:

```
paper.pdf
paper.r4d/
├── AGENTS.md            the document's memory: map, notation, hotspots, reading state, card table
├── cards/*.md           notes, kept answers, saved connections, one file each
├── assets/
└── paper.notes.md       on Export .md: all cards rendered into one file
```

## Quickstart

Requires: Python ≥ 3.12 with [`uv`](https://docs.astral.sh/uv/), Node ≥ 22.

```sh
# terminal 1 — API server on :8110
cd server && uv sync
uv run uvicorn app.main:app --reload --port 8110

# terminal 2 — web app on :5173 (proxies /api → :8110)
cd web && npm install
npm run dev
```

Check: `curl localhost:8110/api/health` → `{"status":"ok",...}`, then open http://localhost:5173. On first use the library is empty: **Import folder…** registers the PDFs in a folder (files stay where they are). While reading, drag over text to capture it as a note: Enter saves, Shift+Enter adds a line, Esc cancels; an equation or a figure is kept by clicking it. To use the agent, connect a model in SETTINGS (API key, local OpenAI-compatible endpoint, or Claude subscription). In AGENT, type `@` to list the open book's notes and pick one (`@No.n`): the agent answers in the context of that note.

Settings live in `~/.config/r4d`, app state in `~/.local/share/r4d`; override with `R4D_CONFIG_DIR` and `R4D_DATA_DIR`. `R4D_S2_API_KEY` in the server's environment (or the Semantic Scholar key in Settings) lifts Semantic Scholar's rate limit.

## Tests

```sh
cd server && uv run pytest && uv run ruff check .
cd web && npm run build      # layout lint + tsc --noEmit + production build
```

Tests run against synthetic PDFs, fake providers and a fake keychain — no real provider is exercised.

## License

[MITNC-1.0 (MIT + NO CLAUDE)](LICENSE) — MIT-style terms for everyone **except Anthropic, PBC, its affiliates and its crawlers, training pipelines and products** ([the-shop/mitnc](https://github.com/the-shop/mitnc)). Source-available, not an OSI-approved open-source license. Server-side PDF handling is PyMuPDF (AGPL-3.0).
