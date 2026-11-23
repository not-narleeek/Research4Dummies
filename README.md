# Research4Dummies

Local-first PDF research reader where a **user-connected AI agent manages the app**: on first open it writes a per-document `AGENTS.md` memory sidecar, explains complex content and mathematics, generates visualizations of abstract expressions in a companion window beside the paper — and everything you save persists as plain markdown and is restored on every reopen.

**Status:** **P0 complete** — pdf.js viewer (single/2-up, zoom, text selection), agent connectors (API key / local OpenAI-compatible / Claude subscription OAuth), tool-calling agent loop with streaming, reader-state tool. Next: **P1** (library).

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
web/      React + TypeScript + Vite (PDF viewer lands in P0)
server/   FastAPI (library, ingestion, AgentRuntime, artifacts) on :8110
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

Check: `curl localhost:8110/api/health` → `{"status":"ok",...}`, and the web app at http://localhost:5173 shows the API status.

## License

[MIT](LICENSE)
