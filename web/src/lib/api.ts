// Typed helpers for the app's API. No router, no extra layers.

import type { MotionSpec } from "./motion";

export type Book = {
  id: string;
  title: string;
  author: string; // empty when the file says nothing about it
  page_count: number;
  added_at: string; // ISO-8601 UTC
  last_read_at: string | null; // null: never opened
  last_page: number | null; // 1-based page the reader resumes at
  sessions: number; // reading sessions so far
  memory: boolean; // the document has its AGENTS.md beside it
  agents_md_path: string; // where that file is on disk
  path: string; // where the PDF is on disk; the library never moves files
  file_url: string;
  cover_url: string;
  // name of the exported `<title>.notes.md` beside the PDF; null until one is exported
  notes_file: string | null;
  missing: boolean; // the file has moved or been deleted since it was registered
  year: number | null; // when it was made, as the file or the reader says
  pinned: boolean; // kept at the top of the library
  note_count: number; // notes saved in it
  projects: ProjectRef[]; // the projects it is filed under, in the rail's order
  tags: string[]; // its tags, a to z
};

/** A project as a paper carries it: the catalog's name and its dot's colour. */
export type ProjectRef = { id: string; name: string; color: string };

/** A project of the catalog, with what it holds. */
export type Project = ProjectRef & { position: number; paper_count: number; note_count: number };

export type CoverStyle = "page1" | "art";

export type ExportedNotes = { path: string; file: string; notes: number; answers: number };

/** An answer the reader kept from the agent, as a card beside the PDF. It hangs on
 * the note it was about (`note`: that note's number), or on none. */
export type { MotionSpec, MotionSymbol } from "./motion";

/** An answer the reader kept from the agent, as a card beside the PDF. It hangs on
 * the note it was about (`note`: that note's number), or on none. */
export type Answer = {
  id: string;
  page: number;
  number: number; // its card's number
  question: string;
  answer: string; // markdown, as the agent gave it
  note: number | null;
  motion?: MotionSpec | null; // the equation-in-movement plot it showed, as its spec
  artifact: "explain" | "visualize" | "connections" | "ask" | null; // what the app asked for; null: the reader's own question, kept
  created_at: string; // ISO-8601 UTC
  card: string;
};

const SERVER_DOWN =
  "The app server is not responding. Check that it is running on localhost:8110, then try again: what is open here stays as it is.";

// one box on a page: x, y, width, height in PDF points from its top-left corner
export type Quad = [number, number, number, number];

/** A passage the reader captured: where it sits on its page and the note with it. */
export type Highlight = {
  id: string;
  page: number;
  quads: Quad[]; // one per text line
  content_id: string; // the element of the page this note is of: its page and the box around its boxes
  quote: string;
  thought: string;
  figure: boolean; // the note captures a figure; its quote is the text inside it
  math: boolean; // the note captures an equation, kept whole
  latex: string | null; // an equation's LaTeX, transcribed from the page; null when none was made
  latex_by: "layer" | "agent" | null; // who made it: the text layer, or the agent correcting it
  number: number; // its card's number, shown as NO. n
  created_at: string; // ISO-8601 UTC
  card: string; // the markdown card beside the PDF, relative to the sidecar folder
};

/** A selection that is waiting to be saved or cancelled. A figure's is one box and
 * `figure` is set; its quote is the text inside it. An equation's is one box with
 * `math` set and its LaTeX, when the page's text layer gave one. */
export type Capture = {
  page: number;
  quads: Quad[];
  quote: string;
  figure?: boolean;
  math?: boolean;
  latex?: string | null;
  latex_by?: "layer" | "agent"; // who made the LaTeX: the text layer, or the agent correcting it
  latexTrouble?: string; // why the agent's check left the first reading as it is
};
/** The quote of a figure that holds no text: the crop of its note is what it shows. */
export const FIGURE_QUOTE = "[Figure]";
/** The quote of an equation whose text layer is empty. */
export const EQUATION_QUOTE = "[Equation]";

/** A run of text (one box per line), an equation or a figure the reader can hover
 * and click. Text is selected by dragging over it; an equation and a figure are
 * kept whole. */
export type PageBlock = {
  kind: "text" | "figure" | "math";
  bbox: Quad; // in PDF points from the top-left of the unrotated page
  lines: Quad[];
  text: string;
  mathKind?: "block"; // an equation's; a formula set inside a sentence is an `inline` run of its text block
  inline?: [Quad, string][]; // the formulas inside a text block: each its box and its text
};

export type PageBlocks = { page: number; width: number; height: number; blocks: PageBlock[] };

export type FolderEntry = { name: string; path: string; kind: "dir" | "pdf" };

export type FolderListing = {
  path: string;
  parent: string | null; // null at the filesystem root
  entries: FolderEntry[];
};

export type ReaderState = {
  page: number;
  page_count: number;
  zoom: number;
  mode: PageMode;
  title: string;
};

/** The job that maps a document into its AGENTS.md, as the reader sees it. */
export type MappingJob = {
  status: "running" | "done" | "failed" | "cancelled";
  step: string; // what it is doing now
  detail: string; // how it ended, and why
  started_at: number; // seconds since the epoch
  finished_at: number | null;
};

export type Memory = { agents_md: boolean; path: string | null; job: MappingJob | null };

export type ProviderType = "api-key" | "local" | "oauth-claude";

export type ProviderRow = {
  type: ProviderType;
  connected: boolean; // configured, and its credentials not known to be rejected
  model?: string;
  base_url?: string;
  detail?: string; // why a configured provider cannot be used
  provider?: string; // api-key only: anthropic | openai | glm | custom
};

export type ProvidersResponse = {
  active: ProviderType | null;
  providers: ProviderRow[];
};

export type ApiProvider = "anthropic" | "openai" | "custom" | "glm";

export type ApiKeyPayload = {
  provider: ApiProvider;
  model: string;
  base_url?: string;
  api_key: string;
};

export type LocalPayload = { base_url: string; model: string };

export type OAuthStatus = {
  state: "idle" | "pending" | "connected" | "error";
  detail?: string;
};

/** Why a failed request failed, as its response says it: the error's `detail` when it
 * carries one, the raw text otherwise, and the app server being down when a server
 * error says nothing at all. */
async function failure(res: Response, what: string): Promise<Error> {
  const text = await res.text().catch(() => "");
  // A server error with nothing to say is the dev proxy reporting a dead server.
  if (res.status >= 500 && text === "") return new Error(SERVER_DOWN);
  let detail: string | null = null;
  try {
    const d = (JSON.parse(text) as { detail?: unknown } | null)?.detail;
    if (typeof d === "string") detail = d;
    else if (Array.isArray(d)) {
      // validation errors: [{"msg": "...", ...}]
      detail = d.map((item) => (typeof item?.msg === "string" ? item.msg : JSON.stringify(item))).join("; ");
    }
  } catch {
    // not JSON: the raw text is all there is
  }
  return new Error(detail ?? `${what} failed (${res.status})${text ? `: ${text}` : ""}`);
}

async function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    // Nothing came back at all: the app server is down, not the request.
    throw new Error(SERVER_DOWN);
  }
  if (!res.ok) throw await failure(res, `${method} ${url}`);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const getJson = <T>(url: string) => send<T>("GET", url);
const postJson = <T>(url: string, body: unknown) => send<T>("POST", url, body);

export const fetchBooks = () => getJson<Book[]>("/api/books");

export const fetchCurrentBook = () => getJson<{ book: Book | null }>("/api/books/current");

export const importFolder = (path: string) =>
  postJson<{ added: Book[]; unreadable: string[] }>("/api/books/import", { path });

export const openBook = (path: string) => postJson<Book>("/api/books", { path });

/** Adds the PDF and answers it; null when it was in the library already (200, not 201). */
export const addPaper = async (path: string): Promise<Book | null> => {
  let res: Response;
  try {
    res = await fetch("/api/books", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
  } catch {
    throw new Error(SERVER_DOWN);
  }
  if (!res.ok) throw await failure(res, "POST /api/books");
  return res.status === 201 ? ((await res.json()) as Book) : null;
};

export const setProgress = (id: string, page: number) =>
  send<void>("PUT", `/api/books/${id}/progress`, { page });

export const removeBook = (id: string) => send<void>("DELETE", `/api/books/${id}`);

/** ---- The catalog over the library: projects, tags, and what a paper says of itself ---- */

export const fetchProjects = () => getJson<Project[]>("/api/projects");

export const createProject = (name: string, color: string) =>
  postJson<Project>("/api/projects", { name, color });

/** Give a project another name or colour; only what the change names. */
export const updateProject = (id: string, change: { name?: string; color?: string }) =>
  send<Project>("PATCH", `/api/projects/${id}`, change);

export const deleteProject = (id: string) => send<void>("DELETE", `/api/projects/${id}`);

/** Make these the projects a paper is in: several at once, or none (the Inbox). */
export const setBookProjects = (id: string, projectIds: string[]) =>
  send<Book>("PUT", `/api/books/${id}/projects`, { project_ids: projectIds });

export const setBookTags = (id: string, tags: string[]) =>
  send<Book>("PUT", `/api/books/${id}/tags`, { tags });

/** Change what the library says of a paper; only what the change names. */
export const updateBook = (
  id: string,
  change: { title?: string; author?: string; year?: number | null; pinned?: boolean },
) => send<Book>("PATCH", `/api/books/${id}`, change);

/** Point a paper at its file where it now is; the notes and where the reader got to stay. */
export const relinkBook = (id: string, path: string) => postJson<Book>(`/api/books/${id}/relink`, { path });

/** The papers whose saved notes hold every word of the query. */
export const searchNotes = (q: string) =>
  getJson<{ ids: string[] }>(`/api/books/search?q=${encodeURIComponent(q)}`);

/** Ask the desktop to show the paper's file in its file manager. */
export const revealBook = (id: string) => postJson<{ ok: boolean }>(`/api/books/${id}/reveal`, {});

/** Open the paper's exported notes file in whatever the desktop opens markdown with. */
export const openBookNotes = (id: string) => postJson<{ ok: boolean }>(`/api/books/${id}/notes.md/open`, {});

export type ClipboardResult = { added: Book[]; errors: { line: number; reason: string }[] };

/** Register what the clipboard holds, one entry to a line: paths, folders, arXiv links. */
export const importClipboard = (text: string, downloadDir?: string) =>
  postJson<ClipboardResult>("/api/books/clipboard", { text, download_dir: downloadDir });

export const fetchHighlights = (id: string) =>
  getJson<Highlight[]>(`/api/books/${id}/highlights`);

export const saveHighlight = (id: string, capture: Capture, thought: string) => {
  const { latexTrouble: _trouble, ...note } = capture;
  return postJson<Highlight>(`/api/books/${id}/highlights`, { ...note, thought });
};

/** Have the agent read a captured equation from its page and correct the LaTeX its
 * text layer was transcribed to: the corrected LaTeX, or why it was not corrected. */
export const checkEquationLatex = (id: string, capture: Capture) =>
  postJson<{ latex: string | null; checked: boolean; detail: string }>(
    `/api/books/${id}/pages/${capture.page}/equation/check`,
    { quads: capture.quads, latex: capture.latex ?? "", text: capture.quote },
  );

export const removeHighlight = (id: string, highlightId: string) =>
  send<void>("DELETE", `/api/books/${id}/highlights/${highlightId}`);

/** Put the reader's comment on a kept note, in place of the one it had. */
export const setNoteThought = (id: string, highlightId: string, thought: string) =>
  send<Highlight>("PUT", `/api/books/${id}/highlights/${highlightId}/thought`, { thought });

/** The region of its page a note anchors, as the page prints it: the text layer
 * mangles equations and figures. */
export const highlightCropUrl = (bookId: string, highlightId: string) =>
  `/api/books/${bookId}/highlights/${highlightId}/crop`;

export const fetchPageBlocks = (id: string, page: number) =>
  getJson<PageBlocks>(`/api/books/${id}/pages/${page}/blocks`);

/** The text of what the reader selected on a page: the words inside the boxes. */
export const selectionText = (id: string, page: number, quads: Quad[]) =>
  postJson<{ text: string }>(`/api/books/${id}/pages/${page}/text`, { quads });

/** The equation inside a box of a page: its text, and its LaTeX (null when the page's
 * text layer gave none). */
export const equationIn = (id: string, page: number, bbox: Quad) =>
  postJson<{ text: string; latex: string | null }>(`/api/books/${id}/pages/${page}/equation`, {
    quads: [bbox],
  });

/** Write the book's notes into one `<title>.notes.md` beside its PDF. */
export const exportNotes = (id: string) =>
  postJson<ExportedNotes>(`/api/books/${id}/notes.md`, {});

/** Write a document's AGENTS.md in the background: the outline at once, the agent's map after. */
export const mapDocument = (id: string) => postJson<Memory>(`/api/books/${id}/memory`, {});

/** The link to an exported notes file (a download once it exists). */
export const notesDownloadUrl = (id: string) => `/api/books/${id}/notes.md`;

/** Fetch a file the server sends as a download and keep it under the name the server
 * gives it (`fallback` when it gives none). */
async function keepDownload(url: string, fallback: string, what: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(url);
  } catch {
    throw new Error(SERVER_DOWN); // nothing came back at all: the app server is down
  }
  if (!res.ok) throw await failure(res, what);
  const disposition = res.headers.get("content-disposition") ?? "";
  const named = /filename\*=utf-8''([^;]+)/.exec(disposition) ?? /filename="([^"]+)"/.exec(disposition);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await res.blob());
  link.download = named ? decodeURIComponent(named[1]) : fallback;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** The book's PDF with every note marked on its page, kept as a download. */
export const downloadAnnotatedPdf = (id: string) =>
  keepDownload(`/api/books/${id}/annotated.pdf`, "notes.pdf", "Exporting the PDF");

/** A project's papers as a BibTeX or Markdown bibliography, kept as a download. */
export const downloadBibliography = (projectId: string, format: "bib" | "md") =>
  keepDownload(`/api/projects/${projectId}/bibliography?format=${format}`, "bibliography.bib", "Exporting the bibliography");

export type PageMode = "single" | "double" | "continuous";

/** Preferences that are not about one book. `s2_key_set` says whether a Semantic
 * Scholar key is stored; the key itself never leaves the keychain. */
export type Preferences = {
  cover_style: CoverStyle;
  companion: boolean;
  companion_gap: 30 | 60 | 120 | 300; // seconds between two offers on one document
  page_mode: PageMode; // how a document opens
  note_color: string; // "#rrggbb" over a kept passage, on the page and behind its words
  worked_color: string; // the same over a note the agent has added to
  explain_style: string; // how the reader wants the agent to explain, in their words
  s2_key_set: boolean;
};

/** What the app assumes about the reader's preferences until the server's are read,
 * and if they cannot be read; the reader waits for them, since the viewer opens in
 * its page mode. The two colours are the design's own: the marker and the pen's line. */
export const DEFAULT_PREFERENCES: Preferences = {
  cover_style: "page1",
  companion: true,
  companion_gap: 120,
  page_mode: "single",
  note_color: "#facc15",
  worked_color: "#0078c7",
  explain_style: "",
  s2_key_set: false,
};

/** Whether the agent has added to a note: an answer or a connection kept on it. The
 * page shades such a note in the reader's second colour, to tell it from a plain one. */
export const workedNote = (note: { number: number }, answers: Answer[], connections: Connection[]) =>
  answers.some((a) => a.note === note.number) || connections.some((c) => c.note === note.number);

export const fetchPreferences = () => getJson<Preferences>("/api/preferences");

/** Change one preference; the ones not named stay as they are. */
export const setPreferences = (change: Partial<Preferences>) =>
  send<void>("PUT", "/api/preferences", change);

export const setCoverStyle = (cover_style: CoverStyle) => setPreferences({ cover_style });

/** Store the Semantic Scholar key that lifts its rate limit; an empty key is refused. */
export const setS2Key = (api_key: string) =>
  send<void>("PUT", "/api/preferences/semantic-scholar-key", { api_key });

export const clearS2Key = () => send<void>("DELETE", "/api/preferences/semantic-scholar-key");

/** The companion's one offer for a page the reader rests on: why the page is hard
 * (`hotspot`) or a question the reader left open on it (`thread`), with the message
 * its button sends; null when the page is not one. */
export type Companion = { kind: "hotspot" | "thread"; page: number; text: string; message: string };

export const fetchCompanion = (id: string, page: number) =>
  getJson<Companion | null>(`/api/books/${id}/companion?page=${page}`);

export const listFolder = (path?: string) =>
  getJson<FolderListing>(path ? `/api/fs?path=${encodeURIComponent(path)}` : "/api/fs");

export const pushReaderState = (state: ReaderState) =>
  postJson<void>("/api/reader/state", state);

export const fetchProviders = () => getJson<ProvidersResponse>("/api/providers");

export const connectApiKey = (payload: ApiKeyPayload) =>
  postJson<void>("/api/providers/api-key", payload);

export const connectLocal = (payload: LocalPayload) =>
  postJson<void>("/api/providers/local", payload);

export const startOAuth = () =>
  postJson<{ authorize_url: string }>("/api/providers/oauth-claude/start", {});

export const fetchOAuthStatus = () => getJson<OAuthStatus>("/api/providers/oauth-claude/status");

/** Make a connected provider the one the agent uses. */
export const activateProvider = (type: ProviderType) =>
  postJson<void>(`/api/providers/${type}/activate`, {});

/** Forget one provider: its config entry and its keychain secret. */
export const disconnectProvider = (type: ProviderType) =>
  postJson<void>(`/api/providers/${type}/disconnect`, {});

/** Forget a book's conversation: the next message starts a new one. */
export const resetConversation = (bookId: string) =>
  postJson<{ ok: boolean }>("/api/agent/reset", { book: bookId });

export const fetchAnswers = (bookId: string) => getJson<Answer[]>(`/api/books/${bookId}/answers`);

/** Keep an answer as a card beside the PDF: on the page of the first note it refers to. */
export const saveAnswer = (
  bookId: string,
  kept: {
    question: string;
    answer: string;
    notes: string[];
    motion?: MotionSpec;
    artifact?: "explain" | "visualize" | "connections" | "ask"; // what the app asked for
  },
) => postJson<Answer>("/api/agent/answers", { book: bookId, ...kept });

export const removeAnswer = (answerId: string) =>
  send<void>("DELETE", `/api/agent/answers/${answerId}`);

/** The four groups a passage's connections come in. */
export const CONNECTION_GROUPS = ["echoes", "interpretations", "before", "after"] as const;
export type ConnectionGroup = (typeof CONNECTION_GROUPS)[number];

/** One paper connected to a passage: what the agent showed, and what a kept card holds. */
export type ConnectionItem = {
  title: string;
  authors: string;
  year: number | null;
  url: string; // found by a research tool; the server refuses any other
  why: string; // 1-2 sentences on the connection
  quote: string; // echoes only: the citing sentence
  differs: boolean; // interpretations only: reads the passage against the grain
  category: ConnectionGroup;
};

/** What the `show_connections` tool shows: a definition of the passage and the four groups. */
export type ConnectionSpec = {
  definition: string;
  groups: Record<ConnectionGroup, ConnectionItem[]>;
};

/** A connection kept as a card beside the PDF, on the note it was found for (`note`). */
export type Connection = ConnectionItem & {
  id: string;
  number: number; // its card's number
  page: number;
  note: number | null;
  created_at: string;
  card: string;
};

export const fetchConnections = (bookId: string) =>
  getJson<Connection[]>(`/api/books/${bookId}/connections`);

/** Keep one shown connection as a card, on the page of the note it was found for. */
export const saveConnection = (
  bookId: string,
  kept: { note: string | null; category: ConnectionGroup; item: ConnectionItem },
) => postJson<Connection>(`/api/books/${bookId}/connections`, kept);

export const removeConnection = (bookId: string, connectionId: string) =>
  send<void>("DELETE", `/api/books/${bookId}/connections/${connectionId}`);

export type AgentEvent =
  | { type: "text_delta"; text: string }
  | { type: "tool_call"; name: string; input: unknown }
  | { type: "tool_result"; name: string; result: unknown }
  | { type: "done"; stop_reason?: string }
  | { type: "error"; message: string; code?: "auth_failed" };

/**
 * POST /api/agent/chat and stream SSE events. Must use fetch + ReadableStream
 * because EventSource cannot POST.
 */
export async function agentChat(
  message: string,
  notes: string[], // ids of the saved notes the message refers to as @No.n; they travel with it
  onEvent: (event: AgentEvent) => void,
  bookId?: string, // the open book, whose pages the agent can read
  signal?: AbortSignal,
  opts: { thread?: boolean } = {}, // `thread`: the reader typed the question, as against
  // a button's, so it is left open until its answer is kept
): Promise<void> {
  const res = await fetch("/api/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, notes, book: bookId, thread: opts.thread ?? false }),
    signal,
  });

  if (!res.ok || !res.body) throw new Error(`agent chat failed (${res.status})`);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line.
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const dataLine = frame
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim())
        .join("\n");
      if (!dataLine) continue;
      try {
        onEvent(JSON.parse(dataLine) as AgentEvent);
      } catch {
        // Skip malformed frames; the server controls the protocol.
      }
    }
  }
}
