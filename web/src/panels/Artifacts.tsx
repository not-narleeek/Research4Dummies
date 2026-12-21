import { useState, type ReactNode } from "react";
import AgentText from "./AgentText";
import type { MotionSpec } from "../lib/motion";
import {
  type Answer,
  type Connection,
  type ConnectionGroup,
  type ConnectionItem,
  type Highlight,
} from "../lib/api";
import ConnectionList, { connectionGroups } from "./ConnectionList";
import EquationMotion from "./EquationMotion";
import Icon from "../Icon";

/** What the agent made of a note. An answer says which it is (`artifact`); a kept
 * connection is of the note's `connections`. */
export type ArtifactType = "explain" | "visualize" | "connections" | "ask";

/** One run asked for from a note: its note and what was asked. */
export type ArtifactJob = { id: string; number: number; type: ArtifactType };

/** What a run left: the answer as the agent gave it (its question, its plot), and the
 * connections it showed; or why there is nothing to keep. */
export type ArtifactOutcome =
  | { question: string; answer: string; motion?: MotionSpec; connections: [ConnectionGroup, ConnectionItem][] }
  | { error: string };

/** Each run in flight ("loading") or failed (why), by `artifactKey`. */
export type ArtifactState = Record<string, string>;
export const LOADING = "loading";
export const artifactKey = (note: { id: string }, type: ArtifactType) => `${note.id}:${type}`;

const ARTIFACTS: Record<
  ArtifactType,
  { label: string; doing: string; ask: string; empty: string; cta: string }
> = {
  explain: { label: "Explain", doing: "Explaining", ask: "Explain", empty: "No explanation yet", cta: "Explain passage" },
  visualize: {
    label: "Visualize",
    doing: "Visualizing",
    ask: "Generate visualization",
    empty: "No visualization yet",
    cta: "Visualize",
  },
  connections: {
    label: "Connections",
    doing: "Finding connections",
    ask: "Find connections",
    empty: "No connections yet",
    cta: "Find connections",
  },
  ask: {
    label: "Ask",
    doing: "Answering",
    ask: "Ask the agent",
    empty: "No question asked about this note yet.",
    cta: "Ask",
  },
};

/** Which of a note's artifacts an answer is: the one it names, else read from its
 * question (answers kept before artifacts were named). */
const typeOf = (answer: Answer): ArtifactType => {
  if (answer.artifact) return answer.artifact;
  const asked = answer.question.replace(/^(@No\.\d+\s*)+/, "");
  return asked.startsWith("Put this expression in movement")
    ? "visualize"
    : asked.startsWith("Find the connections")
      ? "connections"
      : /^(Explain this|Read this figure)/.test(asked)
        ? "explain"
        : "ask";
};

type Status = "idle" | "loading" | "error" | "done";

/** How the artifacts are laid out: the note card in the sidebar shows one at a time
 * under tabs; the hovercard over the page shows them side by side, under one header. */
export type ArtifactLayout = "tabs" | "split";

type Props = {
  highlight: Highlight;
  answers: Answer[];
  connections: Connection[];
  state: ArtifactState;
  layout?: ArtifactLayout;
  /** Ask the agent for an artifact of this note; undefined while no agent is connected. */
  onRun: ((type: ArtifactType, highlight: Highlight) => void) | undefined;
  /** Open the agent on this note, for a question of the reader's own. */
  onAsk: ((highlight: Highlight) => void) | undefined;
  onDeleteAnswer: (answer: Answer) => void;
  onDeleteConnection: (connection: Connection) => void;
};

/** One answer the agent gave of a note: as it wrote it, with the plot it showed. */
function ArtifactAnswer({
  answer,
  onRemove,
  plotFirst = false, // a visualization's column: the plot, then what the agent said of it
  bare = false, // the centered card: no line of its own, the answer is the pane's content
}: {
  answer: Answer;
  onRemove: () => void;
  plotFirst?: boolean;
  bare?: boolean;
}) {
  const when = new Date(answer.created_at).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
  return (
    <div className="artifact-answer" title={bare ? `${when} · ${answer.question}` : undefined}>
      {!bare && (
        <div className="artifact-head">
          <span className="artifact-when" title={answer.question}>
            {when}
          </span>
          <button
            className="note-remove"
            onClick={onRemove}
            title="Delete this; the note's other answers stay"
            aria-label={`Delete the answer kept at ${when}`}
          >
            <Icon name="close" />
          </button>
        </div>
      )}
      {plotFirst && answer.motion && <EquationMotion spec={answer.motion} />}
      <div className="artifact-text agent-md">
        <AgentText text={answer.answer} />
      </div>
      {!plotFirst && answer.motion && <EquationMotion spec={answer.motion} />}
    </div>
  );
}

/** What one artifact holds: its latest run in flight or failed, or the answers kept
 * (newest first), or that it was never asked for, with the button that asks. */
function ArtifactBody({
  type,
  highlight,
  answers,
  linked,
  status,
  error,
  canRun,
  plotFirst,
  bare = false,
  onRun,
  onDeleteAnswer,
  onDeleteConnection,
}: {
  type: ArtifactType;
  highlight: Highlight;
  answers: Answer[];
  linked: Connection[];
  status: Status;
  error: string; // why the last run failed, when one did
  plotFirst?: boolean;
  bare?: boolean; // an artifact never asked for shows only what asks for it
  canRun: boolean;
  onRun: Props["onRun"];
  onDeleteAnswer: Props["onDeleteAnswer"];
  onDeleteConnection: Props["onDeleteConnection"];
}) {
  const run = () => (onRun ? onRun(type, highlight) : undefined);
  if (status === "loading") return <p className="artifact-status">{ARTIFACTS[type].doing}…</p>;
  if (status === "error") {
    return (
      <>
        <p className="artifact-status artifact-error" role="alert">
          The last attempt failed: {error}
        </p>
        {canRun && <button className="artifact-run" onClick={run}>Try again</button>}
      </>
    );
  }
  if (status === "idle") {
    if (bare) {
      // the centered card: a short invitation on a glow, not an empty pane
      return (
        <div className="artifact-empty">
          <p className="artifact-empty-text">{ARTIFACTS[type].empty}</p>
          {canRun && (
            <button className="artifact-run artifact-cta" onClick={run}>
              {ARTIFACTS[type].cta}
            </button>
          )}
        </div>
      );
    }
    return (
      <>
        <p className="artifact-status">
          {type === "ask" ? "No question asked about this note yet." : "Not generated yet."}
        </p>
        {canRun && <button className="artifact-run" onClick={run}>{ARTIFACTS[type].ask}</button>}
      </>
    );
  }
  return (
    <>
      {type === "connections" && linked.length > 0 && (
        <ConnectionList groups={connectionGroups(linked)} onRemove={onDeleteConnection} />
      )}
      {answers
        .slice()
        .reverse()
        .map((answer) => (
          <ArtifactAnswer
            key={answer.id}
            answer={answer}
            onRemove={() => onDeleteAnswer(answer)}
            plotFirst={plotFirst}
            bare={bare}
          />
        ))}
    </>
  );
}

/** How many sources the footnotes dock's bar names before its list waits folded for a click. */
const FOOTNOTE_CHIPS = 3;

/** A link an answer kept cites, as its markdown gives it. */
const CITED = /\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)/g;

/** What a note's artifacts rest on, for the footnotes under them: the connections kept
 * as cards, then the sources its answers cite, each once. */
function footnotesOf(answers: Answer[], linked: Connection[]) {
  const seen = new Set<string>();
  const out: { url: string; text: string; by: string }[] = [];
  const add = (url: string, text: string, by: string) => {
    if (seen.has(url)) return;
    seen.add(url);
    out.push({ url, text: text || url, by });
  };
  for (const c of linked) add(c.url, c.title, [c.authors, c.year].filter(Boolean).join(", "));
  for (const a of answers) for (const [, text, url] of a.answer.matchAll(CITED)) add(url, text, "Cited in an answer");
  return out;
}

/** What the agent has made of a note. Under tabs (the note card), one artifact at a
 * time; side by side (the hovercard), every artifact in its own column, a column never
 * asked for showing what asks for it, and under the columns the reader's questions and
 * the note's footnotes. */
export default function Artifacts({
  highlight,
  answers,
  connections,
  state,
  layout = "tabs",
  onRun,
  onAsk,
  onDeleteAnswer,
  onDeleteConnection,
  extra,
}: Props & { extra?: ReactNode }) {
  // which artifacts this note can have: an equation moves, a passage has connections
  const types: ArtifactType[] = [
    "explain",
    ...(highlight.math ? (["visualize"] as ArtifactType[]) : []),
    ...(highlight.math || highlight.figure ? [] : (["connections"] as ArtifactType[])),
    "ask",
  ];
  const of = (type: ArtifactType) => answers.filter((a) => a.note === highlight.number && typeOf(a) === type);
  const linked = connections.filter((c) => c.note === highlight.number);
  const status = (type: ArtifactType): Status => {
    const run = state[artifactKey(highlight, type)];
    if (run === LOADING) return "loading";
    if (run) return "error";
    return of(type).length > 0 || (type === "connections" && linked.length > 0) ? "done" : "idle";
  };
  const body = (type: ArtifactType, canRun: boolean, plotFirst = false, bare = false) => (
    <ArtifactBody
      type={type}
      highlight={highlight}
      answers={of(type)}
      linked={linked}
      status={status(type)}
      error={state[artifactKey(highlight, type)]}
      canRun={canRun}
      plotFirst={plotFirst}
      bare={bare}
      onRun={onRun}
      onDeleteAnswer={onDeleteAnswer}
      onDeleteConnection={onDeleteConnection}
    />
  );
  const title = (type: ArtifactType) =>
    status(type) === "idle"
      ? `Not generated yet: ${ARTIFACTS[type].label}`
      : status(type) === "error"
        ? "The last attempt failed"
        : undefined;
  // whether the note's footnotes are unfolded; null until the reader folds or unfolds them
  const [footOpen, setFootOpen] = useState<boolean | null>(null);

  if (layout === "split") {
    const columns = types.filter((t) => t !== "ask");
    const asks = of("ask");
    const footnotes = footnotesOf(
      answers.filter((a) => a.note === highlight.number),
      linked,
    );
    // the reader's questions go under the first column's artifact, in the same scroll
    const questions =
      asks.length > 0 ? (
        <details className="artifact-asks">
          <summary>
            Questions asked · {asks.length}
          </summary>
          {asks
            .slice()
            .reverse()
            .map((answer) => (
              <ArtifactAnswer key={answer.id} answer={answer} onRemove={() => onDeleteAnswer(answer)} />
            ))}
        </details>
      ) : null;
    return (
      <div className="artifacts artifacts-split">
        <div className="artifact-cols" data-count={columns.length}>
          {columns.map((type, at) => (
            <section className={`artifact-col artifact-col-${type}`} key={type} aria-label={ARTIFACTS[type].label}>
              <div className="artifact-col-head">
                <span className="artifact-col-title" data-status={status(type)} title={title(type)}>
                  {ARTIFACTS[type].label}
                </span>
                {status(type) === "done" && onRun && (
                  <button
                    className="artifact-again-btn"
                    onClick={() => onRun(type, highlight)}
                    title="Ask again: another answer is kept beside this one"
                    aria-label={`${ARTIFACTS[type].label} again`}
                  >
                    <Icon name="redo" />
                  </button>
                )}
              </div>
              <div className="artifact-col-body">
                {body(type, onRun !== undefined, type === "visualize", true)}
                {at === 0 && questions}
              </div>
            </section>
          ))}
        </div>
        {(onAsk || extra || footnotes.length > 0) && (
          <footer className="artifact-rail">
            {footnotes.length > 0 && (
              // a dock: its bar names the sources and shows a few of them; the list opens on a click
              <details
                className="artifact-footnotes"
                open={footOpen ?? false}
                onToggle={(e) => setFootOpen(e.currentTarget.open)}
              >
                <summary className="artifact-foot-label">
                  <span className="artifact-foot-chevron" aria-hidden="true">
                    <Icon name="chevron-down" />
                  </span>
                  <span className="artifact-foot-name">Footnotes · {footnotes.length}</span>
                  <span className="artifact-foot-chips">
                    {footnotes.slice(0, FOOTNOTE_CHIPS).map((f) => (
                      <span className="artifact-foot-chip" key={f.url}>
                        {f.text}
                      </span>
                    ))}
                    {footnotes.length > FOOTNOTE_CHIPS && (
                      <span className="artifact-foot-chip artifact-foot-more">+{footnotes.length - FOOTNOTE_CHIPS}</span>
                    )}
                  </span>
                </summary>
                <ul className="artifact-foot-list">
                  {footnotes.map((f) => (
                    <li key={f.url} className="artifact-foot">
                      <a href={f.url} target="_blank" rel="noreferrer noopener">
                        {f.text}
                      </a>
                      {f.by && <span className="artifact-foot-by"> · {f.by}</span>}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <div className="artifact-bar">
              {onAsk && (
                <button className="artifact-run artifact-ask" onClick={() => onAsk(highlight)}>
                  Ask about this note
                </button>
              )}
              <div className="artifact-bar-end">{extra}</div>
            </div>
          </footer>
        )}
      </div>
    );
  }

  // opened on what there is to read; a tab the reader picked stays picked
  const [picked, setPicked] = useState<ArtifactType | null>(null);
  const tab = picked ?? types.find((t) => status(t) === "done") ?? types[0];
  const canRun = tab === "ask" ? onAsk !== undefined : onRun !== undefined;

  return (
    <div className="artifacts">
      <div className="artifact-tabs" role="tablist" aria-label={`What the agent made of note ${highlight.number}`}>
        {types.map((type) => (
          <button
            key={type}
            role="tab"
            aria-selected={tab === type}
            className={`artifact-tab${tab === type ? " on" : ""}`}
            data-status={status(type)}
            onClick={() => setPicked(type)}
            title={title(type)}
          >
            {ARTIFACTS[type].label}
          </button>
        ))}
      </div>
      <div className="artifact-pane" role="tabpanel">
        {status(tab) === "done" && canRun && (
          // asking again adds an answer; those kept stay
          <div className="artifact-again">
            <button
              className="artifact-run"
              onClick={() => (tab === "ask" ? onAsk?.(highlight) : onRun?.(tab, highlight))}
              title="Ask again: another answer is kept beside this one"
            >
              {tab === "ask" ? "Ask again" : `${ARTIFACTS[tab].label} again`}
            </button>
          </div>
        )}
        {body(tab, canRun)}
      </div>
    </div>
  );
}
