import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import EquationMotion from "./EquationMotion";
import type { MotionSpec } from "../lib/motion";
import {
  agentChat,
  resetConversation,
  type AgentEvent,
  type Answer,
  type Highlight,
} from "../lib/api";

// One line of the log: the reader's message, the agent's answer, what the agent is
// doing between the two, an error, or the end of an answer (with what it said).
type Entry =
  | { kind: "user"; text: string }
  | { kind: "text"; text: string }
  | { kind: "status"; line: string }
  | { kind: "motion"; spec: MotionSpec }
  | { kind: "error"; message: string }
  | { kind: "done"; question: string; text: string; notes: string[]; motion?: MotionSpec };

// What a tool call reads as to the reader: the document being read, not JSON.
const STATUS: Record<string, (input: { page?: number; see_figures?: boolean; query?: string }) => string> = {
  get_reader_state: () => "Checking where you are…",
  read_page: (i) => `Reading p. ${i.page}${i.see_figures ? " and its figures" : ""}…`,
  get_document_map: () => "Looking at the document's sections…",
  search_document: (i) => `Searching the document for “${i.query}”…`,
  read_agents_md: () => "Reading its notes on the document…",
  edit_agents_md: () => "Updating its notes on the document…",
};

function eventToEntry(event: AgentEvent): Entry {
  switch (event.type) {
    case "text_delta":
      return { kind: "text", text: event.text };
    case "tool_call": {
      const say = STATUS[event.name];
      return {
        kind: "status",
        line: say ? say(event.input as never) : `Running ${event.name}…`,
      };
    }
    case "tool_result":
      throw new Error("what the agent read is not shown");
    case "error":
      return { kind: "error", message: event.message };
    case "done":
      throw new Error("made where the log can be looked at");
  }
}

/** The entry for the end of an exchange: the question, the answer it got, the notes
 * asked about, and the equation in movement it showed, if it showed one. */
function doneOf(prev: Entry[]): Entry {
  let text = "";
  for (let i = prev.length - 1; i >= 0 && prev[i].kind === "text"; i--) {
    const piece: Extract<Entry, { kind: "text" }> = prev[i] as never;
    text = piece.text + text;
  }
  const motion = prev.findLast((entry) => entry.kind === "motion");

  const asked = prev.findLast((entry) => entry.kind === "user");
  const question = asked?.kind === "user" ? asked.text : "";
  const notes =
    asked?.kind === "user"
      ? splitMentions(question).filter((part) => part.note !== null).map((part) => `No.${part.note}`)
      : [];
  return {
    kind: "done",
    question,
    text,
    notes,
    motion: motion?.kind === "motion" ? motion.spec : undefined,
  };
}

function errorEntry(e: unknown): Entry {
  return { kind: "error", message: e instanceof Error ? e.message : String(e) };
}

// A saved note is referred to as @No.n. The picker inserts that name, and the
// server sends the note's content along with the message (POST /api/agent/chat).
type Part = { text: string; note: number | null }; // note: the note's number, or null for plain text

function splitMentions(text: string): Part[] {
  return text.split(/(@No\.\d+(?!\d))/).map((part, i) => ({
    text: part,
    note: i % 2 === 1 ? Number(part.slice(4)) : null,
  }));
}

// the `@` being typed: at the start of the text or after a blank, then what follows it up to the caret
const MENTION_AT_CARET = /(?:^|\s)@([^\s@]*)$/;

/** The `@` the caret is in: where it sits and what was typed after it. Null anywhere
 * else, and on a complete name of an existing note: that is a reference, not one
 * being typed. */
function mentionAt(
  text: string,
  caret: number,
  highlights: Highlight[],
): { at: number; query: string } | null {
  const match = MENTION_AT_CARET.exec(text.slice(0, caret));
  if (!match) return null;
  const query = match[1].toLowerCase();
  if (highlights.some((h) => `no.${h.number}` === query)) return null;
  return { at: caret - match[1].length - 1, query };
}

function matches(highlight: Highlight, query: string): boolean {
  return `no.${highlight.number} p${highlight.page} ${highlight.quote} ${highlight.thought}`
    .toLowerCase()
    .includes(query);
}

export default function AgentPanel({
  bookId,
  activeProvider,
  highlights,
  ask,
  onSaveAnswer,
}: {
  bookId: string;
  activeProvider: string | null;
  /** The open book's saved notes, offered on `@`. */
  highlights: Highlight[];
  /** Set by "Ask", "Explain" or "Visualize" on a capture or a note: `send` is a whole
   * message to send at once, `mention` only a reference for the input (nonce: once per click). */
  ask: { mention: string; nonce: number; send?: string } | null;
  /** Keep an answer as a card beside the PDF. */
  onSaveAnswer: (
    kept: { question: string; answer: string; notes: string[]; motion?: MotionSpec },
  ) => Promise<Answer>;
}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  // the `@` being typed (`at`: its offset in the draft); null: no picker
  const [picker, setPicker] = useState<{ at: number; query: string } | null>(null);
  const [active, setActive] = useState(0);
  const [caret, setCaret] = useState<number | null>(null);
  // answers kept as notes: the log entry they ended at -> the card's number
  const [keptNotes, setKeptNotes] = useState<Record<number, number>>({});
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const options = picker ? highlights.filter((h) => matches(h, picker.query)) : [];
  const selected = Math.min(active, Math.max(options.length - 1, 0));

  // Auto-scroll to bottom as the log grows.
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries]);

  // Keep the highlighted note in view as the arrows move through the list.
  useEffect(() => {
    listRef.current?.children[selected]?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  // After a note is picked, the caret belongs right after its name.
  useEffect(() => {
    if (caret === null) return;
    inputRef.current?.setSelectionRange(caret, caret);
    setCaret(null);
  }, [caret]);

  // "Ask" on a note or capture puts its reference in the input; the question is the
  // reader's to type. "Explain" and "Visualize" send a whole message at once.
  useEffect(() => {
    if (!ask) return;
    setDraft(ask.send ?? ask.mention);
    setPicker(null);
    inputRef.current?.focus();
    if (ask.send) void send(ask.send);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ask]);

  const send = async (typed?: string) => {
    const message = (typed ?? draft).trim();
    if (!message || streaming) return;
    const referred = new Set(splitMentions(message).map((part) => part.note));
    setDraft("");
    setPicker(null);
    setStreaming(true);
    setEntries((prev) => [...prev, { kind: "user", text: message }]);
    try {
      await agentChat(
        message,
        highlights.filter((h) => referred.has(h.number)).map((h) => h.id),
        (event) =>
          setEntries((prev) => {
            if (event.type === "done") return [...prev, doneOf(prev)];
            // an equation in movement is shown as the agent writes it; one the server
            // refused is taken away, and the agent writes it again
            if ("name" in event && event.name === "show_equation_motion") {
              if (event.type === "tool_call") {
                const spec = event.input as MotionSpec;
                return [...prev, { kind: "motion", spec }];
              }
              const ok = ("result" in event && (event.result as { ok?: boolean } | null)?.ok) ?? false;
              const last = prev[prev.length - 1];
              return ok || last?.kind !== "motion" ? prev : prev.slice(0, -1);
            }
            if (event.type === "tool_result") return prev; // what the agent read is not shown
            const entry = eventToEntry(event);
            // Merge consecutive text deltas into one block.
            const last = prev[prev.length - 1];
            if (entry.kind === "text" && last?.kind === "text") {
              return [...prev.slice(0, -1), { kind: "text", text: last.text + entry.text }];
            }
            return [...prev, entry];
          }),
        bookId,
        undefined,
        { thread: typed === undefined }, // typed by the reader, not sent by a button
      );
    } catch (e) {
      setEntries((prev) => [...prev, errorEntry(e)]);
    } finally {
      setStreaming(false);
    }
  };

  const keep = async (index: number) => {
    const entry = entries[index];
    if (entry.kind !== "done") return;
    try {
      const saved = await onSaveAnswer({
        question: entry.question,
        answer: entry.text,
        notes: highlights.filter((h) => entry.notes.includes(`No.${h.number}`)).map((h) => h.id),
        motion: entry.motion,
      });
      setKeptNotes((all) => ({ ...all, [index]: saved.number }));
    } catch (e) {
      setEntries((prev) => [...prev, errorEntry(e)]);
    }
  };

  // The server keeps the conversation; it has to forget it too, or the next
  // message would be answered with context the log no longer shows.
  const newConversation = async () => {
    try {
      await resetConversation(bookId);
      setEntries([]);
      setKeptNotes({});
    } catch (e) {
      setEntries((prev) => [...prev, errorEntry(e)]);
    }
  };

  // The picker follows the caret: open on the `@` being typed, closed anywhere else.
  const trackMention = (textarea: HTMLTextAreaElement) => {
    setPicker(mentionAt(textarea.value, textarea.selectionStart, highlights));
  };

  const pick = (highlight: Highlight) => {
    if (!picker) return;
    const now = inputRef.current?.selectionStart ?? draft.length;
    // the mention runs to the next blank: all of it gives way to the note's name
    const blank = draft.slice(now).search(/\s/);
    const end = blank === -1 ? draft.length : now + blank;
    const after = draft.slice(end);
    const token = `@No.${highlight.number}${after.startsWith(" ") ? "" : " "}`;
    setDraft(draft.slice(0, picker.at) + token + after);
    setPicker(null);
    setCaret(picker.at + token.length);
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
                {splitMentions(entry.text).map((part, j) =>
                  part.note === null ? (
                    part.text
                  ) : (
                    <mark key={j} className="agent-mention">
                      {part.text}
                    </mark>
                  ),
                )}
              </p>
            );
          // The model writes markdown; it is rendered as such, raw HTML never is.
          if (entry.kind === "text")
            return (
              <div key={i} className="agent-text agent-md">
                <Markdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
                  {entry.text}
                </Markdown>
              </div>
            );
          if (entry.kind === "status")
            return (
              <p key={i} className="agent-log-line" role="status">
                {entry.line}
              </p>
            );
          if (entry.kind === "motion")
            return <EquationMotion key={i} spec={entry.spec} />;
          if (entry.kind === "error")
            return (
              <p key={i} className="agent-error">
                {entry.message}
              </p>
            );
          // the end of an answer: it can be kept as a note, unless it already was
          if (!entry.text) return <hr key={i} className="agent-done" />;
          return (
            <div key={i} className="agent-foot">
              {keptNotes[i] !== undefined ? (
                <span className="agent-kept" role="status">
                  Kept · No. {keptNotes[i]}
                </span>
              ) : (
                <button
                  className="btn"
                  onClick={() => void keep(i)}
                  title="Keep this answer as a note beside the PDF"
                >
                  Keep as note
                </button>
              )}
            </div>
          );
        })}
      </div>
      <div className="agent-composer">
        {picker && (
          <div
            className="mention-list"
            id="note-picker"
            // a click on a note must not take the focus from the input
            onMouseDown={(e) => e.preventDefault()}
          >
            {options.length > 0 ? (
              <ul className="mention-options" role="listbox" aria-label="Notes" ref={listRef}>
                {options.map((highlight, i) => (
                  <li
                    key={highlight.id}
                    role="option"
                    id={`note-option-${highlight.id}`}
                    aria-selected={i === selected}
                    className={`mention-option${i === selected ? " active" : ""}`}
                    onClick={() => pick(highlight)}
                  >
                    <span className="note-head">
                      @No.{highlight.number} · P: {highlight.page}
                    </span>
                    <span className="note-quote">{highlight.quote}</span>
                    {highlight.thought && <span className="note-thought">{highlight.thought}</span>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mention-empty">
                {highlights.length === 0
                  ? "No notes yet. Highlight a passage to add one."
                  : `No note matches “${picker.query}”.`}
              </p>
            )}
          </div>
        )}
        <textarea
          ref={inputRef}
          className="agent-input"
          placeholder={
            streaming
              ? "streaming…"
              : highlights.length
                ? "Ask the companion… type @ to refer to a note"
                : "Ask the companion…"
          }
          value={draft}
          rows={3}
          disabled={streaming}
          aria-controls="note-picker"
          aria-expanded={picker !== null}
          aria-autocomplete="list"
          aria-activedescendant={
            picker && options[selected] ? `note-option-${options[selected].id}` : undefined
          }
          onChange={(e) => {
            setDraft(e.target.value);
            setActive(0);
            trackMention(e.currentTarget);
          }}
          onClick={(e) => trackMention(e.currentTarget)}
          // arrows move the caret: the picker follows it (Escape keeps it closed)
          onKeyUp={(e) => {
            if (e.key !== "Escape") trackMention(e.currentTarget);
          }}
          onBlur={() => setPicker(null)}
          onKeyDown={(e) => {
            if (picker) {
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) =>
                  options.length
                    ? (i + (e.key === "ArrowDown" ? 1 : options.length - 1)) % options.length
                    : 0,
                );
                return;
              }
              if ((e.key === "Enter" || e.key === "Tab") && options[selected]) {
                e.preventDefault();
                pick(options[selected]);
                return;
              }
              if (e.key === "Escape") {
                e.preventDefault();
                setPicker(null);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
        />
      </div>
      <div className="agent-bar">
        <button className="btn" onClick={newConversation} disabled={streaming}>
          New conversation
        </button>
      </div>
    </div>
  );
}
