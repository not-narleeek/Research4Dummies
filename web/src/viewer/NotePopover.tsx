import { useEffect, useState, type Ref } from "react";
import Latex from "../panels/Latex";
import Icon from "../Icon";
import Artifacts, { type ArtifactState, type ArtifactType } from "../panels/Artifacts";
import {
  highlightCropUrl,
  FIGURE_QUOTE,
  workedNote,
  type Answer,
  type Connection,
  type Highlight,
} from "../lib/api";

const COPIED_MS = 1500; // how long "Copied" stands in for the Copy button

type Props = {
  /** The card's element: the viewer tells a press on it from one outside, which closes it. */
  ref?: Ref<HTMLDivElement>;
  highlight: Highlight;
  bookId: string;
  answers: Answer[];
  connections: Connection[];
  state: ArtifactState;
  /** Show the note's card in the notes drawer. */
  onOpen: () => void;
  onClose: () => void;
  /** Put the reader's comment on the note, in place of the one it had; the note as it now is. */
  onComment: (highlight: Highlight, thought: string) => Promise<Highlight>;
  onRun: ((type: ArtifactType, highlight: Highlight) => void) | undefined;
  onAsk: ((highlight: Highlight) => void) | undefined;
  onDeleteAnswer: (answer: Answer) => void;
  onDeleteConnection: (connection: Connection) => void;
};

/** What there is of a note: what it is, and under it what the agent has made of
 * it, every artifact side by side (an equation: its explanation and its
 * visualization; a passage: its explanation and its connections; then its
 * footnotes), with the buttons that ask for what is missing. A card centered in
 * the viewport, where it stays until it is dismissed; each pane scrolls on its
 * own, so the card never moves. */
export default function NotePopover({
  ref,
  highlight,
  bookId,
  answers,
  connections,
  state,
  onOpen,
  onClose,
  onComment,
  onRun,
  onAsk,
  onDeleteAnswer,
  onDeleteConnection,
}: Props) {
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(false); // the source capsule, opened to read a long quote
  const [commenting, setCommenting] = useState(false);
  const [comment, setComment] = useState(highlight.thought ?? "");
  const [commentTrouble, setCommentTrouble] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), COPIED_MS);
    return () => window.clearTimeout(t);
  }, [copied]);

  // a figure, or an equation whose text layer gave no LaTeX, has no text to show: its crop is the preview
  const asImage = highlight.figure || (highlight.math && highlight.latex === null);
  const what = highlight.latex ?? highlight.quote;
  const checked = highlight.math && highlight.latex !== null;
  // a long passage waits folded in the source capsule; a click reads it whole
  const longQuote = highlight.quote.length > 160 && !asImage;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(what);
      setCopied(true);
    } catch {
      /* the browser refused the clipboard: the words are still on the card */
    }
  };

  const saveComment = async () => {
    setSaving(true);
    setCommentTrouble(null);
    try {
      await onComment(highlight, comment.trim());
      setCommenting(false);
    } catch (e) {
      setCommentTrouble(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className={`note-pop${workedNote(highlight, answers, connections) ? " is-worked" : ""}`}
      ref={ref}
      aria-label={`Note ${highlight.number}`}
    >
      <header className="note-pop-top">
        <div className="note-pop-bar">
          <span className="note-pop-dot" aria-hidden="true" />
          <span className="note-pop-kind">NOTE</span>
          <span className="note-pop-id">
            No. {highlight.number} · p. {highlight.page}
          </span>
          {checked && (
            <span
              className={`note-pill note-pop-pill ${highlight.latex_by === "agent" ? "note-pill-ok" : "note-pill-warn"}`}
              title={
                highlight.latex_by === "agent"
                  ? "The agent checked the transcription against the page"
                  : "The text layer's reading; the agent has not checked it"
              }
            >
              {highlight.latex_by === "agent" ? "Checked" : "Not checked"}
            </span>
          )}
          <span className="note-pop-bar-end">
            <button className="note-pop-icon" onClick={onOpen} aria-label="Locate in Notes" title="Locate in Notes">
              <Icon name="arrow-up-right" />
            </button>
            <button
              className="note-pop-icon"
              onClick={() => void copy()}
              aria-label={copied ? "Copied" : "Copy"}
              title={copied ? "Copied" : "Copy"}
            >
              <Icon name={copied ? "check" : "copy"} />
            </button>
            <button className="note-pop-icon note-pop-close" onClick={onClose} aria-label="Close" title="Close (Esc)">
              <Icon name="close" />
            </button>
          </span>
        </div>
        <div
          className={`note-pop-source${longQuote ? " is-long" : ""}${expanded ? " is-open" : ""}`}
          onClick={() => setExpanded((open) => !open)}
          // a long source opens from the keyboard too
          onKeyDown={(e) => {
            if (longQuote && (e.key === "Enter" || e.key === " ")) {
              e.preventDefault();
              setExpanded((open) => !open);
            }
          }}
          role={longQuote ? "button" : undefined}
          tabIndex={longQuote ? 0 : undefined}
          aria-expanded={longQuote ? expanded : undefined}
          title={longQuote ? (expanded ? "Fold" : "Read the whole passage") : undefined}
        >
          {asImage ? (
            <img
              className="note-pop-crop"
              src={highlightCropUrl(bookId, highlight.id)}
              alt={`The ${highlight.figure ? "figure" : "equation"} on page ${highlight.page}, as printed`}
            />
          ) : highlight.math && highlight.latex !== null ? (
            <Latex tex={highlight.latex} />
          ) : highlight.quote !== FIGURE_QUOTE ? (
            <blockquote className="note-pop-quote">
              <span className="marked">{highlight.quote}</span>
            </blockquote>
          ) : null}
        </div>
        {highlight.thought ? (
          <p className="note-pop-thought">{highlight.thought}</p>
        ) : !commenting ? (
          <button className="note-pop-add" onClick={() => setCommenting(true)}>
            + Add comment
          </button>
        ) : null}
      </header>
      <Artifacts
        layout="split"
        highlight={highlight}
        answers={answers}
        connections={connections}
        state={state}
        onRun={onRun}
        onAsk={onAsk}
        onDeleteAnswer={onDeleteAnswer}
        onDeleteConnection={onDeleteConnection}
        extra={
          <>
            {!commenting && (
              <button className="artifact-run artifact-quiet" onClick={() => setCommenting(true)}>
                {highlight.thought ? "Edit comment" : "Add comment"}
              </button>
            )}
            {commenting && (
              <form
                className="note-pop-comment"
                onSubmit={(e) => {
                  e.preventDefault();
                  void saveComment();
                }}
              >
                <input
                  className="note-pop-comment-input"
                  aria-label="Your comment on this note"
                  placeholder="Your comment on this note"
                  value={comment}
                  disabled={saving}
                  autoFocus
                  onChange={(e) => setComment(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") {
                      e.stopPropagation();
                      setCommenting(false);
                    }
                  }}
                />
                <button className="artifact-run" disabled={saving}>
                  {saving ? "Saving…" : "Save"}
                </button>
                <button className="artifact-run" type="button" onClick={() => setCommenting(false)} disabled={saving}>
                  Cancel
                </button>
                {commentTrouble && (
                  <span className="artifact-error" role="alert">
                    {commentTrouble}
                  </span>
                )}
              </form>
            )}
          </>
        }
      />
    </div>
  );
}
