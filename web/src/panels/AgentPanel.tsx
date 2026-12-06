import { useEffect, useRef, useState } from "react";
import { agentChat, resetConversation, type AgentEvent } from "../lib/api";

type Entry =
  | { kind: "user"; text: string }
  | { kind: "text"; text: string }
  | { kind: "log"; line: string }
  | { kind: "error"; message: string }
  | { kind: "done" };

function eventToEntry(event: AgentEvent): Entry {
  switch (event.type) {
    case "text_delta":
      return { kind: "text", text: event.text };
    case "tool_call":
      return { kind: "log", line: `→ ${event.name}(${JSON.stringify(event.input)})` };
    case "tool_result":
      return { kind: "log", line: `← ${event.name} ${JSON.stringify(event.result)}` };
    case "error":
      return { kind: "error", message: event.message };
    case "done":
      return { kind: "done" };
  }
}

function errorEntry(e: unknown): Entry {
  return { kind: "error", message: e instanceof Error ? e.message : String(e) };
}

export default function AgentPanel({ activeProvider }: { activeProvider: string | null }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const logRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom as the log grows.
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries]);

  const send = async () => {
    const message = draft.trim();
    if (!message || streaming) return;
    setDraft("");
    setStreaming(true);
    setEntries((prev) => [...prev, { kind: "user", text: message }]);
    try {
      await agentChat(message, (event) =>
        setEntries((prev) => {
          const entry = eventToEntry(event);
          // Merge consecutive text deltas into one block.
          const last = prev[prev.length - 1];
          if (entry.kind === "text" && last?.kind === "text") {
            return [...prev.slice(0, -1), { kind: "text", text: last.text + entry.text }];
          }
          return [...prev, entry];
        }),
      );
    } catch (e) {
      setEntries((prev) => [...prev, errorEntry(e)]);
    } finally {
      setStreaming(false);
    }
  };

  // The server keeps the conversation; it has to forget it too, or the next
  // message would be answered with context the log no longer shows.
  const newConversation = async () => {
    try {
      await resetConversation();
      setEntries([]);
    } catch (e) {
      setEntries((prev) => [...prev, errorEntry(e)]);
    }
  };

  if (!activeProvider) {
    return <div className="panel-hint">Connect an agent in Settings</div>;
  }

  return (
    <div className="panel-agent">
      <div className="agent-log" ref={logRef}>
        {entries.map((entry, i) => {
          if (entry.kind === "user")
            return (
              <p key={i} className="agent-text agent-user">
                {entry.text}
              </p>
            );
          if (entry.kind === "text")
            return (
              <p key={i} className="agent-text">
                {entry.text}
              </p>
            );
          if (entry.kind === "log")
            return (
              <p key={i} className="agent-log-line mono">
                {entry.line}
              </p>
            );
          if (entry.kind === "error")
            return (
              <p key={i} className="agent-error">
                {entry.message}
              </p>
            );
          return <hr key={i} className="agent-done" />;
        })}
      </div>
      <textarea
        className="agent-input"
        placeholder={streaming ? "streaming…" : "Ask the companion…"}
        value={draft}
        rows={3}
        disabled={streaming}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            void send();
          }
        }}
      />
      <div className="agent-bar">
        <button
          className="btn"
          onClick={newConversation}
          disabled={streaming}
        >
          New conversation
        </button>
      </div>
    </div>
  );
}
