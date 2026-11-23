# SETTINGS-SPEC — Settings redesign: categories, lean agent setup, bring-your-own AGENTS.md

> Complements [`PLAN.md`](PLAN.md), [`NOTES.md`](NOTES.md), and [`UX-SPEC.md`](UX-SPEC.md).
> Scope: turn the flat `SettingsPanel` (three stacked forms: API KEY / LOCAL / CLAUDE
> SUBSCRIPTION) into a categorized settings surface, with a much leaner agent-setup
> flow and support for importing a user's own `AGENTS.md`.
> Workstream labels continue from UX-SPEC: **W4 Settings shell**, **W5 Lean agent
> setup**, **W6 Own AGENTS.md**, **W7 Typical settings**.

## 0. Principles

1. **Categories, not one long form.** Settings is divided into categories with a
   persistent nav; each category is independently phase-gated.
2. **Secrets never enter settings storage.** API keys / OAuth tokens stay in the OS
   keychain (`server/app/secrets.py`, invariant 6). `config.json` holds only
   non-secret configuration.
3. **One active agent stays the model.** The current `providers.active` concept is
   kept; "lean" means faster to reach a *working* agent, not multiple parallel agents.
4. **Discovery runs server-side.** Endpoint probing and model-list fetching happen in
   the FastAPI server (httpx), never from the browser — CORS and keychain rules stay
   intact, and the same probe serves all three connector types (invariant 9).
5. **The user owns their AGENTS.md.** A user-imported AGENTS.md is trusted user input
   (same trust model as PLAN §7) — but it still only ever replaces the *memory/instruction*
   file, and a backup is kept before any replacement.

---

## 1. W4 — Settings shell

### 1.1 Categories

`SettingsPanel.tsx` becomes a shell with a left mini-nav (same dark sidebar aesthetic)
and one body per category:

| Category | Contents | Lights up in |
|---|---|---|
| **Agent** | Connection cards, active agent, memory template (W5, W6) | now (P0.5) |
| **Documents** | Import folder, notes naming, cover mode, resume behavior | P1 |
| **Companion** | Explanation style, reader profile, visualization defaults, proactive mode | P4 / P6 |
| **Interface** | Page mode, zoom limits, chrome takeovers (menus/search), theme | now (P0.5) |
| **Privacy** | Network permissions, offline mode, telemetry (none) | P7 (some toggles now) |

- Categories whose phase hasn't landed render with the *items that exist today* plus
  a one-line "arrives in P<x>" hint — never an empty page.
- Category is sticky across visits and deep-linkable: the W2 default context menu's
  "Open settings" item (UX-SPEC §2.3) opens `AGENT`; the reader's provider errors can
  deep-link with the category preset.
- New file layout: `src/panels/settings/` — `SettingsPanel.tsx` (shell + nav),
  `AgentSettings.tsx`, `DocumentsSettings.tsx`, `CompanionSettings.tsx`,
  `InterfaceSettings.tsx`, `PrivacySettings.tsx`. The existing form logic moves into
  `AgentSettings.tsx` and is rebuilt per W5.

### 1.2 Storage & API contract

Extend `server/app/config_store.py` (today: `read_config()` / `write_config()` on
`~/.config/r4d/config.json`, with `R4D_CONFIG_DIR` override). Config becomes
sectioned:

```json
{
  "settings_version": 1,
  "interface": { "default_mode": "single", "zoom_min": 0.25, "zoom_max": 6,
                 "custom_context_menu": true, "custom_search": true },
  "documents": { "import_folder": null, "cover_mode": "page1",
                 "notes_pattern": "{title}.notes.md", "resume_last_book": true },
  "companion": { "explain_style": "intuition-first", "background": ["calculus", "linear_algebra"],
                 "language": "en", "visualize_by_default": true,
                 "proactive": true, "proactive_rate_per_10min": 1 },
  "privacy":  { "allow_web_search": false, "allow_citation_lookup": false,
                "offline_mode": false }
}
```

- `GET /api/settings` → full config (non-secret). `PUT /api/settings/{section}` →
  partial update, validated by a pydantic model per section; unknown keys rejected
  with 422; `settings_version` bumps handled server-side.
- Provider credentials remain entirely on the existing `/api/providers/*` routes
  (`api.ts` helpers unchanged); the settings section API never accepts secrets.
- Every PUT is applied immediately (no separate Save button — matches the lean
  philosophy); destructive rows (e.g. reset template) confirm inline.

### 1.3 Acceptance

- [ ] Settings opens directly on the last-used category; deep-link from context menu
      lands on AGENT.
- [ ] `PUT /api/settings/interface` round-trips; unknown key → 422; config.json
      on disk reflects the change; server restart preserves it.
- [ ] No secret material appears anywhere in `config.json` (grep test in `server/tests`).

---

## 2. W5 — Lean agent setup (Agent category)

### 2.1 What makes it leaner (current pain → fix)

| Today (`SettingsPanel.tsx`) | Lean redesign |
|---|---|
| Three always-visible stacked forms | Three **connection cards**; only the chosen card expands |
| Provider chosen via raw radio row (`anthropic/glm/openai/custom`) | Preset dropdown with human names + one "Custom OpenAI-compatible" row |
| Model typed from memory into a text field | Model **dropdown fetched from the provider** (`GET /v1/models` for OpenAI-compatible incl. GLM; Anthropic `GET /v1/models`), with free-text fallback |
| `base_url` hint buried in placeholder text | Auto-filled per preset (GLM → `https://open.bigmodel.cn/api/paas/v4` as today; z.ai + Coding Plan variants offered as chips) |
| Connect = save and pray | **Test & connect**: a real 1-token round-trip through the connector before saving; failure shows the provider's error inline |
| Local endpoint typed by hand | **Auto-discovery**: server probes `localhost:11434` (Ollama), `:1234` (LM Studio), `:8080` (llama.cpp) `/v1/models`; found endpoints appear as chips with their model list |
| Disconnect is a red button under a list | Single **Active agent card**: provider + model + connected-since, with Switch / Disconnect inline |

### 2.2 Card layout (AGENT category)

```
┌ AGENT ─────────────────────────────────────────────┐
│ ● Active: Anthropic · claude-sonnet-4-5   [Switch] │
│                                          [Disconnect]
├────────────────────────────────────────────────────┤
│ Connect an agent:                                  │
│ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ │
│ │ Subscription │ │  API key     │ │ Local model  │ │
│ │ Claude via   │ │ Any provider │ │ Ollama, LM   │ │
│ │ OAuth login  │ │ key          │ │ Studio, …    │ │
│ └──────────────┘ └──────────────┘ └──────────────┘ │
│  (expands the chosen card; others collapse)        │
│                                                    │
│ ▸ Memory template (AGENTS.md)      [import] [reset]│
│ ▸ Advanced (base_url override, timeout)            │
└────────────────────────────────────────────────────┘
```

### 2.3 Flows

- **Subscription card** (OAuth): behavior unchanged from the current implementation —
  `startOAuth()` opens the authorize URL, status polls every 2 s (`fetchOAuthStatus`),
  state chip + error detail. Only the presentation moves into a card.
- **API key card**: preset select → (model dropdown ← server-fetched list, cached 10
  min, "type your own" always available) → key field (`type="password"`) →
  **Test & connect**. The probe uses the same connector path as runtime
  (`build_connector` in `server/app/runtime.py`) so a green check means the agent
  loop will work — no second code path (repo convention: one code path through the
  tool loop). Model fetch failures degrade to the curated list + free text.
- **Local card**: "Detect running servers" → chips of discovered endpoints with model
  counts → pick endpoint + model from dropdown → Connect. Manual base_url field stays
  collapsed under "Add manually".
- **Advanced** (collapsed by default): base_url override for API presets, request
  timeout, and — phase-gated to PLAN's v2 note — per-task model picker (chat vs
  math/vision).

### 2.4 Server additions

| Route | Purpose |
|---|---|
| `POST /api/providers/test` | Same payload shape as `/api/providers/api-key` + `/local`; runs one streaming round-trip (`max_tokens=1`, "ping"), returns ok/latency or provider error; **never persists** |
| `GET /api/providers/models` | Server-side model listing for the active preset/local endpoint (httpx, key from keychain where needed); cached |
| `POST /api/providers/discover` | Probes the three localhost ports `/v1/models`, returns `[{base_url, models[]}]` |

### 2.5 Acceptance

- [ ] First-run user reaches a working agent in ≤ 4 interactions (pick card → preset →
      paste key → Test & connect), with no free-text typing required for known presets.
- [ ] Wrong key shows the provider's own error message inline; nothing is saved.
- [ ] With Ollama running, Local card auto-lists it and its models; connect works
      through the existing tool loop.
- [ ] All three connector types reach a working "what page am I on" (parity, G1).

---

## 3. W6 — Bring your own AGENTS.md

Two import paths, both user-driven and safe:

### 3.1 Global memory template (Settings → Agent → Memory template)

- **File picker**: `Import template…` opens the OS file explorer (`<input type="file"
  accept=".md,text/markdown">` — no Electron yet, so no path-based picker; the file
  *contents* are uploaded).
- Stored at `CONFIG_DIR/agents_template.md`; the P3 bootstrap job uses it in place of
  the built-in template when present.
- **Preview pane** shows the template read-only; `Reset to built-in` deletes the
  override (inline confirm).
- **Template variables** the bootstrap job fills: `{{title}}`, `{{page_count}}`,
  `{{field}}`, `{{language}}`, and section blocks for the canonical sections
  (`Document map`, `Reader profile & standing requirements`, `Reading state`,
  `Companion cards`, `Open threads` — PLAN §3.1).
- **Merge semantics**: the template defines the *skeleton*; the agent fills known
  sections via `edit_agents_md` exactly as with the built-in template. Sections the
  template adds beyond the canonical set are preserved untouched (user's standing
  instructions). A missing canonical section is appended, never silently dropped.

### 3.2 Per-book import (reader-side, arrives with P3)

- In the companion/reader: `Import AGENTS.md…` → same file picker → replaces the
  book's sidecar after an inline confirm; previous file saved as
  `book.r4d/AGENTS.md.bak` (one generation only).
- Reading state after import comes from the imported file (if it has a
  `Reading state` section) — resume must still work without re-scanning (invariant 3);
  if the imported file lacks the section, bootstrap fills it lazily.
- This is a deliberate, user-initiated whole-file replacement and therefore an allowed
  exception to invariant 2 (which forbids the *app* from wholesale rewrites).

### 3.3 Trust & validation

- Imported content is trusted user input, but it is still *markdown for the agent* —
  the server performs only structural sanity checks (valid UTF-8, non-empty, ≤ 256 KB)
  and never executes or rewrites its instructions.
- Document content may never overwrite imported standing requirements (invariant 7
  applies unchanged).

### 3.4 Acceptance

- [ ] Import a hand-written template → open a fresh PDF → bootstrap fills the
      template's canonical sections and preserves the custom ones verbatim.
- [ ] Per-book import shows confirm + creates `AGENTS.md.bak`; reopen answers
      "where was I" from the imported file.
- [ ] `Reset to built-in` restores stock behavior on the next bootstrap.

---

## 4. W7 — Typical settings (the suggested categories in detail)

### 4.1 Documents (P1)

| Setting | Type | Default | Notes |
|---|---|---|---|
| Import folder | path (server-side picker via folder input) | null | folder-import target; picked per import by default |
| Cover mode | `page1` / `art` | `page1` | mirrors NOTES.md library dropdown |
| Notes pattern | string | `{title}.notes.md` | validated: must end in `.md`, no path separators |
| Resume last book | bool | true | open reader on last-read book at startup |

### 4.2 Companion (P4/P6)

| Setting | Type | Default | Notes |
|---|---|---|---|
| Explanation style | `intuition-first` / `balanced` / `formal` | `intuition-first` | seeds `Reader profile & standing requirements` |
| Assumed background | multi-select | calculus, linear algebra | seeds the same section; feeds "prefers analogy before formalism" |
| Language | locale | system | explanation/card language |
| Visualize by default | bool | true | "visualize every major equation" standing requirement (G4) |
| Proactive companion | bool + rate | on, 1 per 10 min | P6 rate-limited surfacing; opt-out here |
| Keep ephemeral cards | bool | true | session-cache cards persist until close (PLAN §3.2) |

Changes here are *profile* changes: on edit, the server appends a dated note to the
active book's AGENTS.md `Reader profile` via `edit_agents_md` semantics (invariant 2)
on next open — never a silent mid-session rewrite.

### 4.3 Interface (now, wires into UX-SPEC)

| Setting | Type | Default | Notes |
|---|---|---|---|
| Default page mode | `single` / `double` | `single` | applied on open |
| Zoom clamp | min/max numbers | 0.25 / 6 | bounds the W1 zoom |
| Custom context menu | bool | true | UX-SPEC W2 takeover toggle |
| Custom search | bool | true | UX-SPEC W3 takeover toggle (Ctrl+F) |
| Theme | `dark` / `light` | `dark` | light = later polish; kept for the toggle contract |

### 4.4 Privacy

| Setting | Type | Default | Notes |
|---|---|---|---|
| Allow web search | bool | false | gate for the P7 `web_search` tool |
| Allow citation lookup | bool | false | gate for Semantic Scholar / citation tools (P7) |
| Offline mode | bool | false | when on, all non-localhost egress is refused server-side (including cloud providers); reader keeps working; banner shown |
| Telemetry | — | none | static line, no toggle: nothing is collected (local-first, G7) |

---

## 5. Implementation plan

| Workstream | Effort (PLAN.md scale) | Suggested slot |
|---|---|---|
| W4 Settings shell + section API | S–M | P0.5 (with UX-SPEC work) |
| W5 Lean agent setup (cards, model lists, test, discovery) | M | P0.5–P1 |
| W6 Own AGENTS.md (template import) | S | UI now; bootstrap wiring lands in P3 |
| W7 Typical settings | S per category | Documents P1 · Companion P4/P6 · Privacy gates P7 |

## 6. Risks & decisions

- **No native folder picker on web**: import folder uses a server-side browse endpoint
  (`GET /api/fs/list?path=…`, constrained to user home, P1) rather than a browser
  directory input; decision deferred to P1 implementation.
- **Model-list endpoints vary**: curated fallback lists ship in the server; the fetch
  is best-effort and never blocks connecting (free text always available).
- **Discovery scope**: only the three well-known localhost ports are probed; anything
  else goes through "Add manually". No network scanning.
- **Settings PUT concurrency**: single-user local app — last-write-wins; documented,
  not engineered.
- **Template drift**: if PLAN §3.1's canonical section names change, the bootstrap
  must migrate templates rather than orphan them; migration note goes in the P3 work.
