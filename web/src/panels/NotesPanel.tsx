import { useEffect, useRef, useState } from "react";
import {
  exportNotes,
  notesDownloadUrl,
  type Answer,
  type Capture,
  type ExportedNotes,
  type Highlight,
} from "../lib/api";
import EquationMotion from "./EquationMotion";

export type CaptureAction = "explain" | "visualize" | "ask";

type Props = {
  bookId: string;
  highlights: Highlight[];
  /** The passage just selected, waiting to be saved or cancelled. */
  draft: Capture | null;
  loadError: string | null;
  onSave: (thought: string) => Promise<void>;
  onCancel: () => void;
  onDelete: (highlight: Highlight) => Promise<void>;
  onJump: (highlight: Highlight) => void;
  /** Ask the agent about a note; undefined while no agent is connected. */
  onAsk: ((highlight: Highlight) => void) | undefined;
  /** The answers kept as cards: each under the note it was about, the rest at the end. */
  answers: Answer[];
  onDeleteAnswer: (answer: Answer) => void;
  onJumpPage: (page: number) => void;
  /** Explain, Visualize or Ask on the capture: it saves the note, then turns to the
   * agent; undefined while no agent is connected. */
  onAction: ((kind: CaptureAction, thought: string) => void) | undefined;
};

/** An answer kept as a card: its question, and the answer (long ones are cut like notes). */
function AnswerCard({ answer, onRemove }: { answer: Answer; onRemove: () => void }) {
  return (
    <div className="answer">
      <div className="answer-head">
        <span className="answer-kind">ANSWER</span>
        <span className="answer-question">{answer.question}</span>
        <button
          className="note-remove"
          onClick={onRemove}
          title="Delete this answer"
          aria-label={`Delete answer ${answer.number}`}
        >
          ✕
        </button>
      </div>
      <NoteText quote={answer.answer} thought="" />
      {answer.motion && <EquationMotion spec={answer.motion} />}
    </div>
  );
}

/** A note's quote and its thought. A long one is cut after a few lines, with the
 * reader's choice to read all of it. */
function NoteText({ quote, thought }: { quote: string; thought: string }) {
  const [full, setFull] = useState(false);
  const [cut, setCut] = useState(false); // true while the note does not fit its lines
  const quoteRef = useRef<HTMLSpanElement>(null);
  const thoughtRef = useRef<HTMLSpanElement>(null);

  const measure = () => {
    if (full) return; // shown whole, so there is nothing to offer
    const long = [quoteRef.current, thoughtRef.current].some(
      (el) => el !== null && el.scrollHeight > el.clientHeight + 1,
    );
    setCut(long);
  };
  // a note may arrive in a hidden tab, where nothing has a width: measure once shown
  useEffect(measure, [quote, thought, full]);

  return (
    <>
      <span ref={quoteRef} className={`note-quote${full ? "" : " clamp"}`}>
        {quote}
      </span>
      {thought && (
        <span ref={thoughtRef} className={`note-thought${full ? "" : " clamp"}`}>
          {thought}
        </span>
      )}
      {(cut || full) && (
        <button className="note-more" onClick={() => setFull(!full)}>
          {full ? "Show less" : "Show the whole note"}
        </button>
      )}
    </>
  );
}

export default function NotesPanel({
  bookId,
  highlights,
  draft,
  loadError,
  onSave,
  onCancel,
  onDelete,
  onJump,
  onAsk,
  answers,
  onDeleteAnswer,
  onJumpPage,
  onAction,
}: Props) {
  const [thought, setThought] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [exported, setExported] = useState<ExportedNotes | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Each new capture starts with an empty thought and the focus in its field.
  useEffect(() => {
    setThought("");
    setActionError(null);
    inputRef.current?.focus();
  }, [draft]);

  const save = async () => {
    setBusy(true);
    try {
      await onSave(thought.trim());
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const exportAll = async () => {
    setBusy(true);
    try {
      setExported(await exportNotes(bookId));
      setActionError(null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (highlight: Highlight) => {
    try {
      await onDelete(highlight);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="panel-notes">
      {highlights.length > 0 && (
        <div className="panel-toolbar">
          <span className="panel-toolbar-label">
            NOTES · {highlights.length}
          </span>
          <button className="btn" onClick={() => void exportAll()} disabled={busy}>
            Export .md
          </button>
        </div>
      )}
      {exported && (
        <p className="panel-status" role="status">
          Saved beside the PDF: <code>{exported.path}</code> ·{" "}
          <a href={notesDownloadUrl(bookId)}>Download</a>
        </p>
      )}
      {draft && (
        <section className="capture" aria-label="New note">
          <header className="capture-head">
            {draft.figure ? "FIGURE ON PAGE" : "NOTE OF PAGE"} {draft.page}
          </header>
          <blockquote className="capture-quote">{draft.quote}</blockquote>
          <textarea
            ref={inputRef}
            className="capture-thought"
            placeholder="Add a thought (optional), then Enter to save"
            rows={3}
            value={thought}
            disabled={busy}
            onChange={(e) => setThought(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                onCancel();
              } else if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void save();
              }
            }}
          />
          {actionError && (
            <p className="panel-error" role="alert">
              {actionError}
            </p>
          )}
          <div className="capture-actions">
            <span className="capture-keys">Enter saves · Shift+Enter adds a line · Esc cancels</span>
            <button className="btn" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
          </div>
          {onAction && (
            <div className="capture-agent">
              <span className="capture-agent-label">Or keep it and ask the agent:</span>
              <button
                className="btn"
                disabled={busy}
                title="Save this note, then ask the agent to explain it"
                onClick={() => onAction("explain", thought.trim())}
              >
                {draft.figure ? "Read this figure" : "Explain"}
              </button>
              {!draft.figure && (
                <button
                  className="btn"
                  disabled={busy}
                  title="Save this note, then ask the agent what the expression looks like"
                  onClick={() => onAction("visualize", thought.trim())}
                >
                  Visualize
                </button>
              )}
              <button
                className="btn"
                disabled={busy}
                title="Save this note, then write your own question for the agent"
                onClick={() => onAction("ask", thought.trim())}
              >
                Ask
              </button>
            </div>
          )}
        </section>
      )}
      {answers.filter((a) => a.note === null).length > 0 && (
        <>
          <div className="panel-toolbar">
            <span className="panel-toolbar-label">ANSWERS · {answers.filter((a) => a.note === null).length}</span>
          </div>
          <ul className="note-list">
            {answers
              .filter((a) => a.note === null)
              .map((answer) => (
                <li key={answer.id} className="note">
                  <button
                    className="note-open note-open-page"
                    onClick={() => onJumpPage(answer.page)}
                    title="Go to the page this answer is about"
                  >
                    <span className="note-head">
                      NO. {answer.number} · P: {answer.page}
                    </span>
                  </button>
                  <AnswerCard answer={answer} onRemove={() => void onDeleteAnswer(answer)} />
                </li>
              ))}
          </ul>
        </>
      )}

      {loadError && (
        <p className="panel-error panel-pad" role="alert">
          {loadError}
        </p>
      )}
      {!draft && highlights.length === 0 && !loadError && (
        <div className="panel-empty">
          <p className="panel-hint">
            Click a passage or a figure in the document to keep it as a note.
          </p>
          <p className="panel-hint-keys">
            What the pointer rests on is outlined: a paragraph, a figure, a table. Click to
            keep it. A note card opens here with the quote, and the agent can be asked to
            explain it.
            <br />
            <kbd>Enter</kbd> saves · <kbd>Shift</kbd>+<kbd>Enter</kbd> adds a line ·{" "}
            <kbd>Esc</kbd> cancels
          </p>
        </div>
      )}
      {highlights.length > 0 && (
        <ul className="note-list">
          {highlights.map((highlight) => {
            const words = highlight.quote.trim().split(/\s+/).length;
            return (
              <li key={highlight.id} className="note">
                <div
                  className="note-open"
                  role="button"
                  tabIndex={0}
                  onClick={() => onJump(highlight)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onJump(highlight);
                    }
                  }}
                  title="Go to this passage"
                >
                  <span className="note-head">
                    NO. {highlight.number} · P: {highlight.page} ·{" "}
                    {highlight.figure
                      ? "FIGURE"
                      : `${words} ${words === 1 ? "WORD" : "WORDS"}`}
                  </span>
                  <NoteText quote={highlight.quote} thought={highlight.thought} />
                </div>
                {onAsk && (
                  <button
                    className="note-ask"
                    onClick={() => onAsk(highlight)}
                    title="Ask the agent about this note"
                  >
                    Ask the agent
                  </button>
                )}

                <button
                  className="note-remove"
                  onClick={() => void remove(highlight)}
                  title="Delete this note"
                  aria-label={`Delete note ${highlight.number}`}
                >
                  ✕
                </button>
                {answers
                  .filter((answer) => answer.note === highlight.number)
                  .map((answer) => (
                    <AnswerCard
                      key={answer.id}
                      answer={answer}
                      onRemove={() => void onDeleteAnswer(answer)}
                    />
                  ))}
              </li>
            );
          })}
        </ul>
      )}
      {!draft && actionError && (
        <p className="panel-error panel-pad" role="alert">
          {actionError}
        </p>
      )}
    </div>
  );
}
