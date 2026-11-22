// Typed helpers for the P0 API contract (see project brief). No router, no extra layers.

export type Book = {
  id: string;
  title: string;
  page_count: number;
  file_url: string;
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

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`POST ${url} failed (${res.status})${text ? `: ${text}` : ""}`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`GET ${url} failed (${res.status})`);
  return (await res.json()) as T;
}

export const fetchCurrentBook = () => getJson<Book>("/api/books/current");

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

export type AgentEvent =
  | { type: "text_delta"; text: string }
  | { type: "tool_call"; name: string; input: unknown }
  | { type: "tool_result"; name: string; result: unknown }
  | { type: "done"; stop_reason?: string }
  | { type: "error"; message: string };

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
