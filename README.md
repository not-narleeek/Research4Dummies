# Research4Dummies

Local-first PDF research reader where a **user-connected AI agent manages the app**: on first open it writes a per-document `AGENTS.md` memory sidecar, explains complex content and mathematics, generates visualizations of abstract expressions in a companion window beside the paper — and everything you save persists as plain markdown and is restored on every reopen.

**Status:** **P0 + P1 + P2 complete, plus the non-agent part of P8** — library (folder import, page-1 or art covers, progress and resume), highlight a passage and keep it as a note (markdown cards beside the PDF), export all notes of a book to one `<title>.notes.md`, pdf.js viewer (single/2-up, zoom, text selection), agent connectors (API key / local OpenAI-compatible / Claude subscription OAuth), tool-calling agent loop with streaming and a per-session conversation memory, reader-state tool. Not built: P2's `Ask` step and everything from P3 to P7.

## Documentation

| File | Contents |
|------|----------|
| [`PLAN.md`](PLAN.md) | Product goals G1–G7, architecture, phases P0–P9 with acceptance criteria, risks |
| [`NOTES.md`](NOTES.md) | Interface reference from the demo walkthrough (layout, cards, keyboard affordances) |
| [`UX-SPEC.md`](UX-SPEC.md) | Interface takeover spec: paper zoom (Ctrl ±), custom context menu, custom in-paper search |
| [`SETTINGS-SPEC.md`](SETTINGS-SPEC.md) | Settings redesign: categories, lean agent setup, bring-your-own AGENTS.md |
| [`AGENTS.md`](AGENTS.md) | Rules for AI coding agents working in this repo |

## Structure

```
web/      React + TypeScript + Vite: library view, pdf.js viewer, AGENT and SETTINGS panels
server/   FastAPI on :8110: library (SQLite + PyMuPDF covers), AgentRuntime + provider connectors (ingestion and artifacts arrive in later phases)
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

Check: `curl localhost:8110/api/health` → `{"status":"ok",...}`, then open http://localhost:5173. On first use the library is empty: **Import folder…** registers the PDFs in a folder (files stay where they are). While reading, select text to capture it as a note: Enter saves, Shift+Enter adds a line, Esc cancels. To use AGENT, connect a model in SETTINGS (API key, local OpenAI-compatible endpoint, or Claude subscription). In AGENT, type `@` to list the open book's notes and pick one (`@No.n`): the agent answers in the context of that note.

## License

[MITNC-1.0 (MIT + NO CLAUDE)](LICENSE) — MIT-style terms for everyone **except Anthropic, PBC, its affiliates and its crawlers, training pipelines and products** ([the-shop/mitnc](https://github.com/the-shop/mitnc)). Source-available, not an OSI-approved open-source license.
