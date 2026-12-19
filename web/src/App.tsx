import { useEffect, useMemo, useRef, useState } from "react";
import PdfViewer, { type Jump } from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import MemoryPanel from "./panels/MemoryPanel";
import AgentPanel from "./panels/AgentPanel";
import NotesPanel from "./panels/NotesPanel";
import LibraryView from "./library/LibraryView";
import PathPicker from "./library/PathPicker";
import {
  fetchAnswers,
  fetchCurrentBook,
  fetchHighlights,
  fetchProviders,
  openBook,
  cancelMapping,
  fetchMemory,
  mapDocument,
  removeAnswer,
  removeHighlight,
  saveAnswer,
  saveHighlight,
  type Answer,
  type Book,
  type MotionSpec,
  type Capture,
  type Highlight,
  type Memory,
  type ProvidersResponse,
} from "./lib/api";

type Tab = "notes" | "agent" | "memory" | "settings";

// The app is either in the library or reading one book.
type View = { kind: "library" } | { kind: "reader"; book: Book };

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function App() {
  const [tab, setTab] = useState<Tab>("notes");
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [view, setView] = useState<View | null>(null); // null until the app knows what to open
  const [hasLastBook, setHasLastBook] = useState(false);
  const [picking, setPicking] = useState(false);
  // The open book's saved highlights, and the passage waiting to be saved or cancelled.
  const [highlights, setHighlights] = useState<Highlight[]>([]);
  const [answers, setAnswers] = useState<Answer[]>([]); // answers kept as cards
  // the open book's memory (AGENTS.md) and the job writing it, if one runs
  const [memory, setMemory] = useState<Memory | null>(null);
  const [draft, setDraft] = useState<Capture | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [jump, setJump] = useState<Jump | null>(null);
  // a note or capture for the agent: a reference put into its input, or a whole message sent at once
  const [ask, setAsk] = useState<{ mention: string; nonce: number; send?: string } | null>(null);
  const loadingHighlightsFor = useRef<string | null>(null);

  const reader = view?.kind === "reader" ? view.book : null;

  const refreshProviders = () => {
    fetchProviders()
      .then(setProviders)
      .catch(() => setProviders({ active: null, providers: [] }));
  };
  useEffect(refreshProviders, []);

  // Resume the book that was read last; a new or never-used library opens the library.
  useEffect(() => {
    fetchCurrentBook()
      .then(({ book }) => {
        setHasLastBook(book !== null);
        if (book) openInto(book);
        else setView({ kind: "library" });
      })
      .catch(() => setView({ kind: "library" }));
  }, []);

  const openInto = (book: Book) => {
    setHasLastBook(true);
    setView({ kind: "reader", book });
    setDraft(null);
    setNoteError(null);
    // Highlights of a book that was just left must not land on the one opened now.
    loadingHighlightsFor.current = book.id;
    setMemory(null);
    fetchMemory(book.id).then(
      (loaded) => {
        if (loadingHighlightsFor.current !== book.id) return;
        setMemory(loaded);
        // a document is mapped the first time it is opened; the reader is not held up for it
        if (!loaded.agents_md && !loaded.job && !book.missing) {
          mapDocument(book.id).then(
            (mapping) => loadingHighlightsFor.current === book.id && setMemory(mapping),
            () => undefined,
          );
        }
      },
      () => undefined,
    );
    Promise.all([fetchHighlights(book.id), fetchAnswers(book.id)]).then(
      ([loaded, kept]) => {
        if (loadingHighlightsFor.current !== book.id) return;
        setHighlights(loaded);
        setAnswers(kept);
      },
      (e: unknown) => {
        if (loadingHighlightsFor.current === book.id) setNoteError(errorText(e));
      },
    );
  };

  // "Back to reading" asks the app again, so it resumes at the latest page.
  const backToReading = async () => {
    const { book } = await fetchCurrentBook();
    if (book) openInto(book);
  };

  const saveCapture = async (thought: string) => {
    if (!draft || !reader) return;
    const saved = await saveHighlight(reader.id, draft, thought);
    setHighlights((all) => [saved, ...all]);
    setDraft(null);
  };

  const askAbout = (highlight: Highlight) => {
    setAsk({ mention: `@No.${highlight.number} `, nonce: Date.now() });
    setTab("agent");
  };

  // "Explain", "Visualize" and "Ask" on a capture: the passage is kept as a note
  // first, then the agent is given its reference. Explain and Visualize send their
  // question at once; Ask leaves the writing of it to the reader.
  const actOnCapture = async (kind: "explain" | "visualize" | "ask", thought: string) => {
    if (!draft || !reader) return;
    const capture = draft;
    const saved = await saveHighlight(reader.id, capture, thought);
    setHighlights((all) => [saved, ...all]);
    setDraft(null);
    const mention = `@No.${saved.number}`;
    const question = {
      explain: capture.figure
        ? `${mention} Read this figure: what it plots, panel by panel, its axes, and what to take from it.`
        : `${mention} Explain this passage: the intuition first, then the detail.`,
      visualize: `${mention} Put this expression in movement with show_equation_motion, then explain it: name each symbol and say what its term does, and say what the plot shows as each quantity moves.`,
      ask: "",
    }[kind];
    setAsk({ mention: `${mention} `, nonce: Date.now(), send: question || undefined });
    setTab("agent");
  };

  const keepAnswer = async (kept: {
    question: string;
    answer: string;
    notes: string[];
    motion?: MotionSpec;
  }) => {
    if (!reader) throw new Error("No document is open.");
    const saved = await saveAnswer(reader.id, kept);
    setAnswers((all) => [...all, saved]);
    return saved;
  };

  const deleteAnswer = async (answer: Answer) => {
    await removeAnswer(answer.id);
    setAnswers((all) => all.filter((a) => a.id !== answer.id));
  };

  // while the document is being mapped, the sidebar follows the job's step
  const jobId = memory?.job?.status === "running" ? reader?.id : null;
  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(() => {
      fetchMemory(jobId).then((now) => setMemory((was) => (was ? now : was)), () => undefined);
    }, 1000);
    return () => clearInterval(timer);
  }, [jobId]);

  const stopMapping = async () => {
    if (!reader) return;
    await cancelMapping(reader.id).catch(() => undefined);
    setMemory(await fetchMemory(reader.id));
  };

  const deleteNote = async (highlight: Highlight) => {
    if (!reader) return;
    await removeHighlight(reader.id, highlight.id);
    setHighlights((all) => all.filter((h) => h.id !== highlight.id));
  };

  const pending = useMemo(() => draft && { page: draft.page, quads: draft.quads }, [draft]);

  const active = providers?.active ?? null;

  return (
    <>
      {view === null && <div className="app-boot">Loading…</div>}
      {view?.kind === "library" && (
        <LibraryView
          onOpen={openInto}
          onBackToReading={hasLastBook ? backToReading : undefined}
          onPickFile={() => setPicking(true)}
        />
      )}
      {reader && (
        <div className="app-root">
          <div className="viewer-fill">
            <PdfViewer
              key={reader.id}
              book={reader}
              highlights={highlights}
              pending={pending}
              jump={jump}
              onCapture={(capture) => {
                setDraft(capture);
                setTab("notes");
              }}
              onLibrary={() => setView({ kind: "library" })}
              onOpenFile={() => setPicking(true)}
            />
          </div>
          <aside className="sidebar">
            <div className="sidebar-tabs">
              <button
                className={`sidebar-tab ${tab === "notes" ? "active" : ""}`}
                onClick={() => setTab("notes")}
              >
                NOTES
              </button>
              <button
                className={`sidebar-tab ${tab === "agent" ? "active" : ""}`}
                onClick={() => setTab("agent")}
              >
                AGENT
              </button>
              <button
                className={`sidebar-tab ${tab === "memory" ? "active" : ""}`}
                onClick={() => setTab("memory")}
              >
                MEMORY
                {memory?.job?.status === "running" && (
                  <span className="tab-mark" role="status" aria-label="being mapped" />
                )}
              </button>
              <button
                className={`sidebar-tab ${tab === "settings" ? "active" : ""}`}
                onClick={() => setTab("settings")}
              >
                SETTINGS
              </button>
            </div>
            <div className="sidebar-body">
              <div className="sidebar-pane" hidden={tab !== "notes"}>
                <NotesPanel
                  bookId={reader.id}
                  highlights={highlights}
                  draft={draft}
                  loadError={noteError}
                  onSave={saveCapture}
                  onCancel={() => setDraft(null)}
                  onDelete={deleteNote}
                  answers={answers}
                  onDeleteAnswer={deleteAnswer}
                  onAction={active ? actOnCapture : undefined}
                  onJumpPage={(page) => setJump({ page, nonce: Date.now() })}
                  onAsk={active ? askAbout : undefined}
                  onJump={(highlight) =>
                    setJump({ page: highlight.page, highlightId: highlight.id, nonce: Date.now() })
                  }
                />
              </div>
              <div className="sidebar-pane" hidden={tab !== "agent"}>
                <AgentPanel
                  key={reader.id}
                  bookId={reader.id}
                  activeProvider={active}
                  highlights={highlights}
                  ask={ask}
                  onSaveAnswer={keepAnswer}
                />

              </div>
              <div className="sidebar-pane" hidden={tab !== "memory"}>
                {memory && (
                  <MemoryPanel
                    bookId={reader.id}
                    memory={memory}
                    activeProvider={active}
                    fileMissing={reader.missing}
                    onMap={async () => {
                      setMemory(await mapDocument(reader.id));
                    }}
                    onCancel={stopMapping}
                  />
                )}
              </div>
              {tab === "settings" && (
                <div className="sidebar-pane">
                  <SettingsPanel onChanged={refreshProviders} />
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
      {picking && (
        <PathPicker
          mode="file"
          title="Open a PDF"
          onSubmit={async (path) => {
            openInto(await openBook(path));
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </>
  );
}
