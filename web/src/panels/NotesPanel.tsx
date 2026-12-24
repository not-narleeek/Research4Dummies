import { useEffect, useRef, useState } from "react";
import {
  downloadAnnotatedPdf,
  exportNotes,
  FIGURE_QUOTE,
  highlightCropUrl,
  notesDownloadUrl,
  type Answer,
  type Capture,
  type Connection,
  type ExportedNotes,
  type Highlight,
} from "../lib/api";
import AgentText from "./AgentText";
import EquationMotion from "./EquationMotion";
import Latex from "./Latex";
import Artifacts, { type ArtifactState, type ArtifactType } from "./Artifacts";
import Toast from "../Toast";
import Icon from "../Icon";

export type CaptureAction = "explain" | "visualize" | "ask";

type Props = {
  bookId: string;
  highlights: Highlight[];
  /** The passage just selected, waiting to be saved or cancelled. */
  draft: Capture | null;
  loadError: string | null;
  onSave: (thought: string) => Promise<void>;
  /** The agent is checking the captured equation's LaTeX against the page. */
  checkingLatex: boolean;
  onCancel: () => void;
  onDelete: (highlight: Highlight) => Promise<void>;
  onJump: (highlight: Highlight) => void;
  /** Ask the agent about a note; undefined while no agent is connected. */
  onAsk: ((highlight: Highlight) => void) | undefined;
  /** The answers kept as cards: each under the note it was about, the rest at the end. */
  answers: Answer[];
  onDeleteAnswer: (answer: Answer) => void;
  onJumpPage: (page: number) => void;
  /** The connections kept as cards, under the note each was found for. */
  connections: Connection[];
  onDeleteConnection: (connection: Connection) => void;
  /** What the agent made of the notes (their kept answers, among `answers`, and `connections`). */
  artifactState: ArtifactState;
  /** Ask the agent to explain a note, to put its equation in movement or to find its connections; undefined while no agent is connected. */
  onRun: ((type: ArtifactType, highlight: Highlight) => void) | undefined;
  /** Explain, Visualize or Ask on the capture: it saves the note, then turns to the
   * agent; undefined while no agent is connected. */
  onAction: ((kind: CaptureAction, thought: string) => void) | undefined;
  /** `onAction` is missing because the agent in use could not be read, not because none is connected. */
  agentUnknown: boolean;
  onRetryAgent: () => void;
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
          <Icon name="close" />
        </button>
      </div>
      <div className="agent-md">
        <AgentText text={answer.answer} />
      </div>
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
        <span className="marked">{quote}</span>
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
  checkingLatex,
  onSave,
  onCancel,
  onDelete,
  onJump,
  onAsk,
  answers,
  onDeleteAnswer,
  onJumpPage,
  onAction,
  agentUnknown,
  onRetryAgent,
  connections,
  onDeleteConnection,
  artifactState,
  onRun,
}: Props) {
  const [thought, setThought] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [exported, setExported] = useState<(ExportedNotes & { key: number }) | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<"" | "text" | "math" | "figure">("");

  // Each new capture starts with an empty thought and the focus in its field. What
  // makes it another capture is the passage it keeps (its page, boxes and words): a
  // capture is the same one while its LaTeX is checked and corrected, and the thought
  // being typed on it stays typed.
  const captured = draft ? `${draft.page}|${JSON.stringify(draft.quads)}|${draft.quote}` : null;
  useEffect(() => {
    setThought("");
    setActionError(null);
    inputRef.current?.focus();
  }, [captured]);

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
      setExported({ ...(await exportNotes(bookId)), key: Date.now() });
      setActionError(null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const exportPdf = async () => {
    setBusy(true);
    try {
      await downloadAnnotatedPdf(bookId);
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

  // the notes shown: those whose words or thought match the search, and of the kind chosen
  const words = query.trim().toLowerCase();
  const shown = highlights.filter((h) => {
    if (kind && !(kind === "text" ? !h.math && !h.figure : h[kind])) return false;
    if (!words) return true;
    return `${h.quote} ${h.thought ?? ""}`.toLowerCase().includes(words);
  });

  return (
    <div className="panel-notes">
      {highlights.length > 0 && (
        <div className="notes-head">
          <input
            className="notes-search"
            type="search"
            placeholder="Search notes"
            aria-label="Search notes"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <select
            className="notes-filter"
            aria-label="Show notes of kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as typeof kind)}
          >
            <option value="">All</option>
            <option value="text">Text</option>
            <option value="math">Equation</option>
            <option value="figure">Figure</option>
          </select>
          <button
            className="btn"
            onClick={() => void exportAll()}
            disabled={busy}
            title="Write every note into the notes file beside the PDF"
          >
            Export .md
          </button>
          <button
            className="btn"
            onClick={() => void exportPdf()}
            disabled={busy}
            title="Download this PDF with every note marked on its page"
          >
            Export PDF
          </button>
        </div>
      )}
      {draft && (
        <section className="capture" aria-label="New note">
          <header className="capture-head">
            {draft.figure
              ? "FIGURE ON PAGE"
              : draft.math
                ? "EQUATION ON PAGE"
                : "NOTE OF PAGE"}{" "}
            {draft.page}
            {draft.math && draft.latex && (
              <span
                className={`capture-state${
                  checkingLatex ? "" : draft.latex_by === "agent" ? " capture-state-ok" : " capture-state-warn"
                }`}
              >
                {checkingLatex
                  ? " · CHECKING THE TRANSCRIPTION…"
                  : draft.latex_by === "agent"
                    ? " · CHECKED BY THE AGENT"
                    : " · NOT CHECKED"}
              </span>
            )}
          </header>
          {draft.math && draft.latexTrouble && (
            <p className="note-trouble">{draft.latexTrouble} The text layer's reading is kept.</p>
          )}
          {draft.math && draft.latex ? (
            <Latex tex={draft.latex} />
          ) : (
            <blockquote className="capture-quote">
              <span className="marked">{draft.quote}</span>
            </blockquote>
          )}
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
          <div className="capture-actions">
            {/* the error takes the hint's line, so the buttons under it stay where they are */}
            {actionError ? (
              <span className="capture-keys capture-error" role="alert">
                {actionError}
              </span>
            ) : (
              <span className="capture-keys">Enter saves · Shift+Enter adds a line · Esc cancels</span>
            )}
            <button className="btn" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
          </div>
          {!onAction && agentUnknown && (
            <div className="capture-agent">
              <span className="capture-agent-label">
                The agent in use could not be read, so this cannot be explained or asked about yet.
              </span>
              <button className="btn" onClick={onRetryAgent}>
                Try again
              </button>
            </div>
          )}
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
              {draft.math && (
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
          <p className="panel-hint">Your notes of this paper live here.</p>
          <ul className="panel-steps">
            <li>
              <strong>Keep a passage.</strong> Drag over text, or rest on an equation, a figure
              or a paragraph and choose <em>Add to note</em>.
            </li>
            <li>
              <strong>Work it with the agent.</strong> The same menu offers <em>Explain</em>,{" "}
              <em>Visualize</em> for equations and <em>Find connections</em> for text; every
              note card keeps those buttons.
            </li>
            <li>
              <strong>See what came of it.</strong> Rest on a passage you asked about: what the
              agent said, and the connections you kept, come back over it.
            </li>
          </ul>
          <p className="panel-hint-keys">
            <kbd>Enter</kbd> saves · <kbd>Shift</kbd>+<kbd>Enter</kbd> adds a line ·{" "}
            <kbd>Esc</kbd> cancels
          </p>
        </div>
      )}
      {shown.length === 0 && highlights.length > 0 && (
        <p className="panel-hint panel-pad">No note matches.</p>
      )}
      {shown.length > 0 && (
        <ul className="note-list">
          {shown.map((highlight) => {
            const words = highlight.quote.trim().split(/\s+/).length;
            const kept = {
              answers: answers.filter((answer) => answer.note === highlight.number).length,
              connections: connections.filter((item) => item.note === highlight.number).length,
            };
            // a figure, or an equation whose text layer gave no LaTeX, has no text to
            // show: its crop is the note
            const asImage = highlight.figure || (highlight.math && highlight.latex === null);
            const quote =
              highlight.math || highlight.quote === FIGURE_QUOTE ? "" : highlight.quote;
            return (
              <li
                key={highlight.id}
                // one the agent added to carries its second colour here, as on the page
                className={`note${kept.answers > 0 || kept.connections > 0 ? " is-worked" : ""}`}
              >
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
                  <span className="note-meta">
                    <span className="note-pill">
                      {highlight.figure
                        ? "Figure"
                        : highlight.math
                          ? "Equation"
                          : `${words} ${words === 1 ? "word" : "words"}`}
                    </span>
                    <button
                      className="note-badge"
                      onClick={(e) => {
                        e.stopPropagation();
                        onJump(highlight);
                      }}
                      title="Go to this passage"
                    >
                      P. {highlight.page}
                    </button>
                    {highlight.math && highlight.latex !== null && (
                      <span
                        className={`note-pill ${highlight.latex_by === "agent" ? "note-pill-ok" : "note-pill-warn"}`}
                        title={
                          highlight.latex_by === "agent"
                            ? "The agent checked the transcription against the page"
                            : "The text layer's reading; the agent has not checked it"
                        }
                      >
                        {highlight.latex_by === "agent" ? "Checked" : "Not checked"}
                      </span>
                    )}
                    <span className="note-head" style={{ marginLeft: "auto" }}>
                      No. {highlight.number}
                    </span>
                  </span>
                  {asImage && (
                    /* as the page prints it: a figure, or an equation the text layer could not read */
                    <img
                      className="note-crop"
                      src={highlightCropUrl(bookId, highlight.id)}
                      alt={`The ${highlight.figure ? "figure" : "equation"} on page ${highlight.page}, as printed`}
                      loading="lazy"
                    />
                  )}
                  {highlight.math && highlight.latex !== null && <Latex tex={highlight.latex} />}
                  <NoteText quote={quote} thought={highlight.thought} />
                  {(kept.answers > 0 || kept.connections > 0) && (
                    <span className="note-tags">
                      {kept.answers > 0 && (
                        <span className="note-tag">
                          {kept.answers === 1 ? "Answer kept" : `${kept.answers} answers kept`}
                        </span>
                      )}
                      {kept.connections > 0 && (
                        <span className="note-tag">
                          {kept.connections === 1 ? "1 connection" : `${kept.connections} connections`}
                        </span>
                      )}
                    </span>
                  )}
                </div>
                <button
                  className="note-remove"
                  onClick={() => void remove(highlight)}
                  title="Delete this note"
                  aria-label={`Delete note ${highlight.number}`}
                >
                  <Icon name="close" />
                </button>
                <Artifacts
                  highlight={highlight}
                  answers={answers}
                  connections={connections}
                  state={artifactState}
                  onRun={onRun}
                  onAsk={onAsk}
                  onDeleteAnswer={onDeleteAnswer}
                  onDeleteConnection={onDeleteConnection}
                />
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
      {exported && (
        <Toast key={exported.key} placement="sidebar" ms={8000} onGone={() => setExported(null)}>
          Saved beside the PDF: <code>{exported.path}</code> ·{" "}
          <a href={notesDownloadUrl(bookId)}>Download</a>
        </Toast>
      )}
    </div>
  );
}
