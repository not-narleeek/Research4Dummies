// Typed helpers for the app's API. No router, no extra layers.

export type Book = {
  id: string;
  title: string;
  author: string; // empty when the file says nothing about it
  page_count: number;
  added_at: string; // ISO-8601 UTC
  last_read_at: string | null; // null: never opened
  last_page: number | null; // 1-based page the reader resumes at
  path: string; // where the PDF is on disk; the library never moves files
  file_url: string;
  cover_url: string;
  missing: boolean; // the file has moved or been deleted since it was registered
};

// one box on a page: x, y, width, height in PDF points from its top-left corner
export type Quad = [number, number, number, number];

/** A passage the reader captured: where it sits on its page and the note with it. */
export type Highlight = {
  id: string;
  page: number;
  quads: Quad[]; // one per text line
  quote: string;
  thought: string;
  number: number; // its card's number, shown as NO. n
  created_at: string; // ISO-8601 UTC
  card: string; // the markdown card beside the PDF, relative to the sidecar folder
};

/** A selection that is waiting to be saved or cancelled. */
export type Capture = { page: number; quads: Quad[]; quote: string };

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
  mode: "single" | "double";
  title: string;
};

export type ProviderRow = {
  type: "api-key" | "local" | "oauth-claude";
  connected: boolean;
  model?: string;
  base_url?: string;
  detail?: string;
};

export type ProvidersResponse = {
  active: string | null;
  providers: ProviderRow[];
};

export type ApiKeyPayload = {
  provider: "anthropic" | "openai" | "custom" | "glm";
  model: string;
  base_url?: string;
  api_key: string;
};

export type LocalPayload = { base_url: string; model: string };

export type OAuthStatus = {
  state: "idle" | "pending" | "connected" | "error";
  detail?: string;
};

async function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    // Error responses carry {"detail": ...}; show that rather than raw JSON.
    const text = await res.text().catch(() => "");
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
    throw new Error(
      detail ?? `${method} ${url} failed (${res.status})${text ? `: ${text}` : ""}`,
    );
  }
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

export const setProgress = (id: string, page: number) =>
  send<void>("PUT", `/api/books/${id}/progress`, { page });

export const removeBook = (id: string) => send<void>("DELETE", `/api/books/${id}`);

export const fetchHighlights = (id: string) =>
  getJson<Highlight[]>(`/api/books/${id}/highlights`);

export const saveHighlight = (id: string, capture: Capture, thought: string) =>
  postJson<Highlight>(`/api/books/${id}/highlights`, { ...capture, thought });

export const removeHighlight = (id: string, highlightId: string) =>
  send<void>("DELETE", `/api/books/${id}/highlights/${highlightId}`);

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

export const disconnectProviders = () =>
  postJson<void>("/api/providers/disconnect", {});

export const resetConversation = () =>
  postJson<{ ok: boolean }>("/api/agent/reset", {});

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
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch("/api/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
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
