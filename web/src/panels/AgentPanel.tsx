import { useEffect, useRef, useState } from "react";
import AgentText from "./AgentText";
import "katex/dist/katex.min.css";
import EquationMotion from "./EquationMotion";
import ConnectionList, { connectionGroups } from "./ConnectionList";
import type { MotionSpec } from "../lib/motion";
import {
  agentChat,
  resetConversation,
  type AgentEvent,
  type Answer,
  type Connection,
  type ConnectionGroup,
  type ConnectionItem,
  type ConnectionSpec,
  type Highlight,
  CONNECTION_GROUPS,
} from "../lib/api";
import type { ArtifactJob, ArtifactOutcome } from "./Artifacts";

// One line of the log: the reader's message, the agent's answer, what the agent is
// doing between the two, an error, or the end of an answer (with what it said).
type Entry =
  | { kind: "user"; text: string }
  | { kind: "text"; text: string }
  | { kind: "status"; line: string }
  | { kind: "motion"; spec: MotionSpec }
  | { kind: "connections"; spec: ConnectionSpec; note: number | null }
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
  find_paper: () => "Looking the paper up…",
  search_research: (i) => `Searching for “${i.query}”…`,
  citations_of: () => "Reading who cites it…",
  references_of: () => "Reading what it cites…",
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
  // only this exchange: from its question on. What an earlier one showed (a plot)
  // is not this answer's.
  const own = prev.slice(prev.findLastIndex((entry) => entry.kind === "user") + 1);
  let text = "";
  for (let i = own.length - 1; i >= 0 && own[i].kind === "text"; i--) {
    const piece: Extract<Entry, { kind: "text" }> = own[i] as never;
    text = piece.text + text;
  }
  const motion = own.findLast((entry) => entry.kind === "motion");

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
  unknown,
  loading,
  onRetry,
  highlights,
  ask,
  onSaveAnswer,
  onSaveConnection,
  onArtifact,
}: {
  bookId: string;
  activeProvider: string | null;
  /** The agent in use could not be read from the server, after retrying. */
  unknown: boolean;
  /** The agent in use is still being read from the server. */
  loading: boolean;
  onRetry: () => void;
  /** The open book's saved notes, offered on `@`. */
  highlights: Highlight[];
  /** Set by "Ask", "Explain" or "Visualize" on a capture or a note: `send` is a whole
   * message to send at once, `mention` only a reference for the input (nonce: once per click). */
  ask: { mention: string; nonce: number; send?: string; artifact?: ArtifactJob } | null;
  /** Keep an answer as a card beside the PDF. */
  onSaveAnswer: (
    kept: {
      question: string;
      answer: string;
      notes: string[];
      motion?: MotionSpec;
      artifact?: "explain" | "visualize" | "ask";
    },
  ) => Promise<Answer>;
  /** What an exchange the app asked for (Explain, Visualize, Find connections on a
   * note) left once the agent is done: kept on that note, or why nothing was. */
  onArtifact: (
    job: ArtifactJob,
    outcome: ArtifactOutcome,
  ) => Promise<{ answer: number | null; links: string[] }>; // the card kept, and the links kept with it
  /** Keep one shown connection as a card beside the PDF, on the note it was found for. */
  onSaveConnection: (
    category: ConnectionItem["category"],
    item: ConnectionItem,
    note: number | null,
  ) => Promise<Connection>;
}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  // the log as it is, kept beside the state: an exchange's end is read from it once the
  // agent is done, not from a state update React may not have made yet
  const log = useRef<Entry[]>([]);
  // the log as React has it follows the log itself at most once a frame: while an
  // answer streams, its words arrive many to a frame, and each one were a render of
  // the whole conversation's markdown. What must be on screen at once (the end of an
  // exchange, an error) is flushed by hand.
  const frame = useRef<number | undefined>(undefined);
  const flush = () => {
    window.cancelAnimationFrame(frame.current!);
    frame.current = undefined;
    setEntries(log.current);
  };
  const put = (change: (prev: Entry[]) => Entry[], now = false) => {
    log.current = change(log.current);
    if (now) flush();
    else if (frame.current === undefined) frame.current = requestAnimationFrame(flush);
  };
  useEffect(() => () => window.cancelAnimationFrame(frame.current ?? 0), []);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  // the `@` being typed (`at`: its offset in the draft); null: no picker
  const [picker, setPicker] = useState<{ at: number; query: string } | null>(null);
  const [active, setActive] = useState(0);
  const [caret, setCaret] = useState<number | null>(null);
  // answers kept as notes: the log entry they ended at -> the card's number
  const [keptNotes, setKeptNotes] = useState<Record<number, number>>({});
  // connections kept from the log, by their url
  const [keptLinks, setKeptLinks] = useState<Record<string, boolean>>({});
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
  // One click is one ask, however often this panel is mounted while it stands: the
  // sheet it lives in unmounts it when it closes, and the ask is still there when it
  // opens again, so each ask is sent for its nonce alone.
  const sentFor = useRef<number | null>(null);
  useEffect(() => {
    if (!ask || sentFor.current === ask.nonce) return;
    sentFor.current = ask.nonce;
    setDraft(ask.send ?? ask.mention);
    setPicker(null);
    inputRef.current?.focus();
    if (ask.send) void send(ask.send, ask.artifact ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ask]);

  const send = async (typed?: string, job?: ArtifactJob | null): Promise<boolean> => {
    const message = (typed ?? draft).trim();
    if (!message) return false;
    // the agent answers one thing at a time; a run asked for meanwhile is said to have failed
    if (streaming) {
      if (job) await onArtifact(job, { error: "the agent was still answering an earlier question. Try again once it has." });
      return false;
    }
    const referred = new Set(splitMentions(message).map((part) => part.note));
    setDraft("");
    setPicker(null);
    setStreaming(true);
    put((prev) => [...prev, { kind: "user", text: message }]);
    try {
      await agentChat(
        message,
        highlights.filter((h) => referred.has(h.number)).map((h) => h.id),
        (event) =>
          put((prev) => {
            if (event.type === "done") return [...prev, doneOf(prev)];
            // an equation in movement is shown as the agent writes it; one the server
            // refused is taken away, and the agent writes it again
            // (a phase portrait is shown the same way)
            if ("name" in event && (event.name === "show_equation_motion" || event.name === "show_phase_portrait")) {
              if (event.type === "tool_call") {
                const spec = event.input as MotionSpec;
                return [...prev, { kind: "motion", spec }];
              }
              const ok = ("result" in event && (event.result as { ok?: boolean } | null)?.ok) ?? false;
              const last = prev[prev.length - 1];
              return ok || last?.kind !== "motion" ? prev : prev.slice(0, -1);
            }
            // the passage's connections, shown as the agent writes them; one the server
            // refused (a link no tool found) is taken away, and the agent searches again
            if ("name" in event && event.name === "show_connections") {
              const last = prev[prev.length - 1];
              if (event.type === "tool_call") {
                const asked = prev.findLast((entry) => entry.kind === "user");
                const referred = asked?.kind === "user" ? splitMentions(asked.text) : [];
                const note = referred.find((part) => part.note !== null);
                return [
                  ...prev,
                  { kind: "connections", spec: event.input as ConnectionSpec, note: note?.note ?? null },
                ];
              }
              const shown = event.result as { ok?: boolean; shown?: ConnectionSpec } | null;
              if (last?.kind !== "connections") return prev;
              return shown?.ok && shown.shown ? [...prev.slice(0, -1), { ...last, spec: shown.shown }] : prev.slice(0, -1);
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
      put((prev) => [...prev, errorEntry(e)], true);
    } finally {
      flush();
      setStreaming(false);
      if (job) await keepArtifact(job, message);
    }
    return true;
  };

  /** What a run the app asked for left once the agent is done: the answer of that
   * exchange (its plot, and the connections it showed), or its error. */
  const keepArtifact = async (job: ArtifactJob, message: string) => {
    const own = log.current.slice(log.current.findLastIndex((entry) => entry.kind === "user") + 1);
    const failed = own.find((entry) => entry.kind === "error");
    const done = own.findLast((entry) => entry.kind === "done");
    const motion = own.findLast((entry) => entry.kind === "motion");
    const kept = await onArtifact(
      job,
      failed
        ? { error: failed.message }
        : {
            question: done?.kind === "done" ? done.question : message,
            answer: done?.kind === "done" ? done.text : "",
            motion: motion?.kind === "motion" ? motion.spec : undefined,
            connections: own.flatMap((entry) =>
              entry.kind === "connections"
                ? CONNECTION_GROUPS.flatMap((group) =>
                    (entry.spec.groups?.[group] ?? []).map((item) => [group, item] as [ConnectionGroup, ConnectionItem]),
                  )
                : [],
            ),
          },
    );
    // what was kept on the note is said so in the log, and is not offered to be kept twice
    const { answer } = kept;
    if (answer !== null && log.current.at(-1)?.kind === "done") {
      const index = log.current.length - 1;
      setKeptNotes((all) => ({ ...all, [index]: answer }));
    }
    if (kept.links.length) setKeptLinks((all) => ({ ...all, ...Object.fromEntries(kept.links.map((url) => [url, true])) }));
  };

  const keepConnection = (entry: Entry, category: ConnectionItem["category"], item: ConnectionItem) => {
    if (entry.kind !== "connections" || streaming) return Promise.reject(new Error("Not a connection."));
    return onSaveConnection(category, item, entry.note).then((saved) => {
      setKeptLinks((all) => ({ ...all, [saved.url]: true }));
      return saved;
    });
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
        artifact: entry.notes.length > 0 ? "ask" : undefined, // a question about a note is kept on it, under Ask
      });
      setKeptNotes((all) => ({ ...all, [index]: saved.number }));
    } catch (e) {
      put((prev) => [...prev, errorEntry(e)]);
    }
  };

  // The server keeps the conversation; it has to forget it too, or the next
  // message would be answered with context the log no longer shows.
  const newConversation = async () => {
    try {
      await resetConversation(bookId);
      put(() => []);
      setKeptNotes({});
    } catch (e) {
      put((prev) => [...prev, errorEntry(e)]);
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
    if (unknown) {
      return (
        <div className="panel-hint">
          The agent in use could not be read from the app server, so it cannot be asked for now.
          <button className="btn" onClick={onRetry}>
            Try again
          </button>
        </div>
      );
    }
    if (loading) return <div className="panel-hint">Looking up the agent in use…</div>;
    return <div className="panel-hint">Connect an agent in Settings</div>;
  }

  return (
    <div className="panel-agent">
      <div className="agent-log" ref={logRef}>
        {entries.length === 0 && (
          <p className="agent-empty">
            Nothing asked yet. Write below, or select a passage on the page and choose Explain.
          </p>
        )}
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
                <AgentText text={entry.text} />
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
          if (entry.kind === "connections")
            return (
              <ConnectionList
                key={i}
                definition={entry.spec.definition}
                groups={connectionGroups(Object.values(entry.spec.groups ?? {}).flat())}
                saved={keptLinks}
                onSave={(category, item) => keepConnection(entry, category, item)}
              />
            );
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
                    <span className="note-quote">
                      <span className="marked">{highlight.quote}</span>
                    </span>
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
