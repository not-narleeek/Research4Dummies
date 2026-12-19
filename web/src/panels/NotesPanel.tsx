import { useEffect, useRef, useState } from "react";
import {
  exportNotes,
  notesDownloadUrl,
  type Capture,
  type ExportedNotes,
  type Highlight,
} from "../lib/api";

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
};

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
          <header className="capture-head">NOTE OF PAGE {draft.page}</header>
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
        </section>
      )}

      {loadError && (
        <p className="panel-error panel-pad" role="alert">
          {loadError}
        </p>
      )}
      {!draft && highlights.length === 0 && !loadError && (
        <div className="panel-empty">
          <p className="panel-hint">Highlight a passage in the document to keep it as a note.</p>
          <p className="panel-hint-keys">
            Select text with the mouse. A note card opens here with the quote.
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
                    NO. {highlight.number} · P: {highlight.page} · {words}{" "}
                    {words === 1 ? "WORD" : "WORDS"}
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
