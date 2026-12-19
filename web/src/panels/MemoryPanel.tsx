import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import { fetchAgentsMd, type Memory } from "../lib/api";

type Props = {
  bookId: string;
  memory: Memory;
  activeProvider: string | null;
  fileMissing: boolean;
  onMap: () => Promise<void>;
  onCancel: () => Promise<void>;
};

const ENDING: Record<string, string> = {
  done: "Mapped",
  failed: "Not mapped",
  cancelled: "Stopped",
};

/** The document's memory: whether it is being written, and what it says. */
export default function MemoryPanel({ bookId, memory, activeProvider, fileMissing, onMap, onCancel }: Props) {
  const job = memory.job;
  const running = job?.status === "running";
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // the file as it reads now: on open, and each time a job over it ends
  useEffect(() => {
    if (!memory.agents_md) {
      setText(null);
      return;
    }
    let current = true;
    fetchAgentsMd(bookId).then(
      (file) => current && (setText(file.text), setError(null)),
      (e: unknown) => current && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      current = false;
    };
  }, [bookId, memory.agents_md, job?.finished_at]);

  const map = async () => {
    setBusy(true);
    try {
      await onMap();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel-memory">
      <section className="memory-status" aria-live="polite">
        {running ? (
          <>
            <span className="memory-step">Mapping · {job.step}</span>
            <button className="btn" onClick={() => void onCancel()} disabled={busy}>
              Stop
            </button>
          </>
        ) : (
          <>
            <span className="memory-step">
              {job ? ENDING[job.status] ?? job.status : memory.agents_md ? "Mapped" : "Not mapped yet"}
            </span>
            <button
              className="btn"
              onClick={() => void map()}
              disabled={busy || fileMissing}
              title={memory.agents_md ? "Write the document's map again; the rest of the file stays" : "Write the document's memory"}
            >
              {memory.agents_md ? "Map again" : "Map the document"}
            </button>
          </>
        )}
        {job && !running && job.detail && <span className="memory-detail">{job.detail}</span>}
        {error && (
          <p className="panel-error" role="alert">
            {error}
          </p>
        )}
      </section>

      {text === null ? (
        !running && !error && (
          <div className="panel-empty">
            <p className="panel-hint">
              {memory.agents_md
                ? "Reading the document's memory…"
                : activeProvider
                  ? "The memory of this document is not written yet. Mapping it takes a minute, in the background: the structure, the notation, where it gets hard, so that next time you open it the agent knows its way around."
                  : "The memory of this document is not written yet. Connect an agent in Settings, then map it: the structure, the notation, where it gets hard."}
            </p>
          </div>
        )
      ) : (
        <>
          <p className="panel-hint-keys">
            Kept beside the PDF as <code>AGENTS.md</code>; edit it in any editor, the agent reads it
            as it stands.
          </p>
          <div className="agent-text agent-md memory-md">
            <Markdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
              {text}
            </Markdown>
          </div>
        </>
      )}
    </div>
  );
}
