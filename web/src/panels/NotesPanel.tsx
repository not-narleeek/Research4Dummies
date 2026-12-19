import { useEffect, useRef, useState } from "react";
import type { Capture, Highlight } from "../lib/api";

type Props = {
  highlights: Highlight[];
  /** The passage just selected, waiting to be saved or cancelled. */
  draft: Capture | null;
  loadError: string | null;
  onSave: (thought: string) => Promise<void>;
  onCancel: () => void;
  onDelete: (highlight: Highlight) => Promise<void>;
  onJump: (highlight: Highlight) => void;
};

export default function NotesPanel({
  highlights,
  draft,
  loadError,
  onSave,
  onCancel,
  onDelete,
  onJump,
}: Props) {
  const [thought, setThought] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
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

  const remove = async (highlight: Highlight) => {
    try {
      await onDelete(highlight);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="panel-notes">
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
        <p className="panel-hint">Highlight a passage in the document to keep it as a note.</p>
      )}
      {highlights.length > 0 && (
        <ul className="note-list">
          {highlights.map((highlight) => {
            const words = highlight.quote.trim().split(/\s+/).length;
            return (
              <li key={highlight.id} className="note">
                <button
                  className="note-open"
                  onClick={() => onJump(highlight)}
                  title="Go to this passage"
                >
                  <span className="note-head">
                    NO. {highlight.number} · P: {highlight.page} · {words}{" "}
                    {words === 1 ? "WORD" : "WORDS"}
                  </span>
                  <span className="note-quote">{highlight.quote}</span>
                  {highlight.thought && <span className="note-thought">{highlight.thought}</span>}
                </button>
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
