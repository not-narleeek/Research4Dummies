# Research4Dummies — Project Plan

## 1. Vision

A local-first research reader (PDF) where **a user-connected AI agent manages the app's functionalities**. The user connects an agent once — a local model, an API-key provider, or their paid subscription via OAuth login — and from then on the agent:

1. **On first open of a document**, studies it and writes an **`AGENTS.md`** sidecar: a map of the document plus standing memory of what the reader requires of it (explanation style, depth, what to visualize).
2. **While reading**, makes complex content understandable: explains dense passages, renders mathematics, and **creates visualizations of abstract mathematical expressions** (plots, geometry, phase portraits).
3. Shows everything in a **companion window beside the paper**; the user can **save any card**, and saved cards + agent memory are **restored every time the file reopens**.

Original demo features (library, highlight capture, connections graph Echoes/Interpretations/Before/After, markdown notes) are retained but executed *by the agent*, scheduled in later phases.

## 2. Product goals

| # | Goal | Acceptance criterion |
|---|------|----------------------|
| G1 | Any agent, one setting | All three connector types work (local OpenAI-compatible endpoint, API key, OAuth subscription); identical tool-loop regardless of provider |
| G2 | Document memory | First open of a 30–40 pp paper produces a useful `AGENTS.md` in ≤ 60 s without blocking reading; agent answers "where was I / what does this paper do" on reopen **from AGENTS.md alone** (no full re-read) |
| G3 | Understand anything | Select text or an equation → streamed explanation card with correctly rendered math (KaTeX); works on the demo test set (Turing 1952, Langton, Reynolds) |
| G4 | Visualize the abstract | Select a mathematical expression → visual artifact (interactive where useful) in the companion window |
| G5 | Persistence | Saved cards + AGENTS.md survive restart; reopening a file restores card index, reading position, open questions |
| G6 | Library | Folder import, progress tracking, resume reading — parity with the demo walkthrough |
| G7 | Local-first, user owns data | All memory is plain markdown sidecars next to the PDFs; git-friendly; app works offline except agent calls & web search |

## 3. Core concepts

### 3.1 `AGENTS.md` — per-document memory (the contract)

Sidecar directory per book; `AGENTS.md` is the agent's memory + instruction file, user-editable, read **first** on every open:

```
book.pdf
book.r4d/
  AGENTS.md          ← memory: map, standing requirements, state, card index
  cards/0001-….md    ← saved explanation/visualization cards (markdown + assets)
  assets/            ← figures, region crops
```

Template the first-open job must fill:

```markdown
# AGENTS.md — <title>
> Agent memory for this document. Edit freely; the agent reads this on open.

## Document map
- Type: paper (arXiv 1512.xxxx) · 37 pp · field: mathematical biology
- Structure: §1 Model of the embryo · §2 Chemical substances … key equations (1)–(14) on pp. 3–5
- Notation: morphogens u, v; diffusion constants D_u, D_v; radii r, …
- Difficulty hotspots: stationary-wave derivation (p. 4), Bessel functions (p. 6)

## Reader profile & standing requirements
- Wants: intuition-first explanations; visualize every major equation
- Prefers: analogy before formalism; assumes calculus + linear algebra

## Reading state
- Last position: p. 4 §2.3 · sessions: 2 · cards saved: 3

## Companion cards
| #  | Page | Trigger            | Title                        | File                    |
|----|------|--------------------|------------------------------|-------------------------|
| 1  | 2    | "MORPHOGENESIS"    | Reaction–diffusion intuition | cards/0001-rd-intuition |

## Open threads
- [ ] Unanswered: why does instability require six (not five) modes? (p. 4)
```

Lifecycle: **bootstrap job** (async, interruptible, progress shown in companion window) → outline/TOC + abstract + section sampling, *not* a full 800-page read → write AGENTS.md → per-section deepening happens lazily on demand. Update: agent appends to `Reading state`, `Companion cards`, `Open threads` via an `edit_agents_md` tool — never rewrites wholesale.

### 3.2 Companion cards

One markdown file per saved explanation/visualization: front-matter (`id, page, section, trigger-quote, kind: explain|visualize|qa|connection, created`) + body (markdown/KaTeX + artifact spec). Unsaved ephemeral cards are also kept (session cache) so nothing streams away. Card list lives in the panel with jump-to-anchor.

### 3.3 Settings

Everything that is not about one book lives in the SETTINGS tab of the reader's sidebar, in four groups. Values are the reader's, kept in the app's config file (`config_store`), secrets in the keychain; none is ever written from document content.

| Group | Setting | What it does | Status |
|-------|---------|--------------|--------|
| Agent | API key · Local model · Claude subscription | One card per connector: connect, switch the one in use, disconnect one without losing the others | built |
| Explaining | How to explain things to you | Free text (≤ 600 chars) appended to the agent's system prompt for every reading conversation; it holds over a document's map | built |
| Reading | Open documents in | Page mode (one / two pages) a document opens in | built |
| Reading | Offer help on the pages a document gets hard | The companion on or off | built |
| Reading | At most one offer | 30 s / 1 / 2 / 5 min between two offers on one document | built |
| Research | Semantic Scholar API key | Lifts the catalogue's rate limit for finding connections; keychain, never returned | built |
| Library | Covers | page 1 / art; set where it shows, in the library toolbar | built, stays there |
| Agent | Model per task class | A local model for chat-like explains, a strong one for math and vision | v2 (§7), not built |

Not settings on purpose: where sidecars and notes are written (always beside the PDF, G7), the viewer's zoom and mode toggle (per view, on the toolbar), and anything a document says about the reader (that belongs to its `AGENTS.md`, and the Explaining setting outranks it).

### 3.4 Agent connectors (G1)

One `AgentRuntime` interface — `stream(messages, tools, images)` with tool-calls — three connector implementations:

| Connector | Covers | Notes |
|-----------|--------|-------|
| `api_key` | Anthropic, OpenAI, Google, custom base URL | key stored encrypted (OS keychain) |
| `local`   | Ollama (:11434), LM Studio (:1234), llama.cpp | OpenAI-compatible discovery; flag vision-capable models |
| `oauth`   | Claude Pro/Max (PKCE flow, same pattern as Claude Code), ChatGPT | tokens + refresh in OS keychain |

All app functionality is exposed to the agent as tools: `get_reader_state`, `read_document_section`, `search_document`, `get_selection_context`, `capture_region_image(page, rect)`, `read_agents_md` / `edit_agents_md`, `save_card`, `list_cards`, `render_artifact(spec)`, `navigate(page)`, later `web_search`, `semantic_scholar`. UI buttons ("Explain", "Visualize") are just prefilled agent invocations. An optional **MCP bridge** can later expose the same tool registry to external local agents (e.g. Claude Code) driving the app.

## 4. Architecture

```
Browser (React + pdf.js viewer)          Companion window (right panel)
  │ selection, page events, SSE stream     cards, KaTeX, artifact sandbox
  ▼                                        (iframe: no network, CSP)
Local server (single process)
  ├─ Library service      SQLite: books, progress, highlights, cards index
  ├─ Ingestion service    text/TOC extraction, arXiv LaTeX fetch, region crops
  ├─ AgentRuntime         tool loop, streaming, provider connectors
  ├─ Artifact renderer    declarative spec → Plotly/JSXGraph/KaTeX/mermaid
  └─ Sidecar service      AGENTS.md + cards/ read/write, never whole-file rewrite
```

## 5. Math strategy (the hard part)

Equation fidelity chain, first match wins:
1. **arXiv source**: detect arXiv id (metadata/first-page regex) → fetch LaTeX source → agent reads true equations; best quality, preferred path.
2. **Region capture + vision model**: user selects an equation → server crops that page region at 2× scale → sent as image to a vision-capable model. Default path for selections; cached per selection-hash.
3. **Layout-aware text extraction** (PyMuPDF / pdf.js text layer) for prose context; known to mangle math, never trusted alone for equations.
4. Later: `pix2tex`-style OCR fallback for local non-vision models.

Rendering back: KaTeX (inline/display), and for visuals — declarative artifact specs (see §6/P5).

## 6. Dev plan

Effort: S ≤ 3 d, M ≈ 1 wk, L ≥ 2 wk (single dev, rough).

| Phase | Scope | Effort | Acceptance |
|-------|-------|--------|------------|
| **P0** Skeleton + connect an agent | Monorepo `web/`+`server/`; pdf.js viewer (single/double page, zoom, page indicator); Settings → connect agent (all 3 connectors, keychain storage); minimal agent loop w/ tool-calling streaming into a debug panel | L | Each connector type connects; agent answers "what page am I on" via `get_reader_state` |
| **P1** Library | Folder import (title/author/pages from metadata), SQLite, page-1 cover thumbnails, card grid with `p. x of y · % · Reading now · Last read`, resume | M | Import a 6-PDF folder; progress + resume parity with demo |
| **P2** Selection & capture | Text-layer selection → highlight anchors (page, quads, text) persisted; capture card (quote, optional question, `Save` / `Ask`); Enter/Esc/Shift+Enter keys | M | Highlight + capture survive reopen |
| **P3** Ingestion + AGENTS.md bootstrap | Extraction chain §5 (arXiv LaTeX fetch; TOC/section map); async bootstrap job w/ progress + cancel; AGENTS.md template fill; reopen loads AGENTS.md first; auto-update reading state | L | G2 acceptance: Turing PDF → AGENTS.md ≤ 60 s; second open answers "where was I" from AGENTS.md only |
| **P4** Companion window + explain engine | Right panel; streaming markdown cards w/ KaTeX; selection actions Explain / Visualize / Ask; region-crop→vision path; card save → sidecar + index; restore-on-open; jump-to-anchor | L | G3 + G5 acceptance |
| **P5** Math visualization | Sandboxed artifact renderer (iframe, CSP: no network/storage); **declarative JSON specs** → typed renderers: `plot` (Plotly), `geometry` (JSXGraph), `phase_portrait`, `heatmap`, `proof_tree`, `mermaid`; interactive params (sliders) in spec; agent render tool w/ client-side validation + one error-feedback retry | L | G4: select diffusion equation → interactive plot with parameter sliders; select stability claim → phase portrait |
| **P6** Proactive companion | On page/section change, agent (rate-limited, opt-out) surfaces relevant cached cards or offers one discreet help action; open questions logged to AGENTS.md `Open threads` | M | Reading Turing §§2–4 surfaces cached cards; new hotspot triggers one offer, not spam |
| **P7** Research graph (original features, agent-run) | Highlight → connections: tool-found items only, grouped **Echoes / Interpretations / Before / After** (Semantic Scholar references/citations + citation-context quotes + web search); `DIFFERS` flag from curation call; streamed query status; per-item save as cards | L | Real cited items w/ tool-found URLs only; counts + save parity with demo |
| **P8** Export & polish | Export sidecar → clean `<title>.notes.md` (Obsidian-friendly); cover art mode; empty states ("Highlight a passage…" explainer); offline/API-failure states (capture stays local) | S–M | Exported notes.md opens clean in Obsidian |
| **P9** (optional) MCP bridge | Expose tool registry as MCP server; external local agent (e.g. Claude Code) can drive the app | M | External agent completes Explain flow |

**Milestones**: M1 "connected reader" = P0–P2 · M2 "paper makes sense" = P3–P4 · M3 "see the math" = P5–P6 · M4 "research companion" = P7–P8.

## 7. Key decisions & risks

- **Declarative artifacts over free-form HTML**: agent emits validated JSON specs; app renders. Predictable, safe, testable; a free-form "power mode" iframe is opt-in later, never default.
- **Hallucinated citations**: unchanged rule from the original plan — every research item must carry a URL found by a tool call; the model may never emit links from memory.
- **Math extraction is the main quality risk**: mitigate via arXiv-source preference + region vision path; measure on a fixed test set (Turing/Langton/Reynolds) before P4 sign-off.
- **Big documents**: outline-only bootstrap + lazy per-section analysis + per-task token budget cap; local model for chat-like explains if configured, strong model for math/vision tasks (model picker per task class in settings, v2).
- **Credential safety**: API keys + OAuth tokens in OS keychain (safeStorage/keyring), never in SQLite/plaintext; local connector needs no auth.
- **AGENTS.md trust**: it is a user-editable instruction file — treated as trusted user input, same as settings; app never lets *document content* overwrite it silently (document-derived facts go to `Document map` only via explicit tool edits, diffable).
- **No re-read tax**: reopen must not re-scan the PDF; AGENTS.md is the resume cache — enforce in P3 acceptance test.

## 8. Out of scope (v1)

Multi-user/sync, mobile, writing annotations back into the PDF, EPUB (PDF only for v1), cross-document knowledge graphs, agent fine-tuning/training.
