import { useEffect, useMemo, useRef, useState } from "react";
import PdfViewer, { type Jump } from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import AgentPanel from "./panels/AgentPanel";
import NotesPanel from "./panels/NotesPanel";
import LibraryView from "./library/LibraryView";
import PathPicker from "./library/PathPicker";
import {
  fetchAnswers,
  fetchCurrentBook,
  fetchHighlights,
  fetchProviders,
  fetchPreferences,
  setPreferences,
  fetchCompanion,
  openBook,
  mapDocument,
  removeAnswer,
  removeHighlight,
  saveAnswer,
  saveHighlight,
  type Answer,
  type Book,
  type MotionSpec,
  type Capture,
  type Companion,
  type Highlight,
  type ProvidersResponse,
} from "./lib/api";

type Tab = "notes" | "agent" | "settings";

// ms the reader rests on a page before the companion may offer its help
const COMPANION_DWELL = 4000;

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
  const [draft, setDraft] = useState<Capture | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [jump, setJump] = useState<Jump | null>(null);
  // the page shown, for the book it belongs to; the companion's offer on it, if any
  const [where, setWhere] = useState<{ book: string; page: number } | null>(null);
  const [companion, setCompanion] = useState<Companion | null>(null);
  const [companionOn, setCompanionOn] = useState(true);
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

  useEffect(() => {
    fetchPreferences().then((p) => setCompanionOn(p.companion), () => undefined);
  }, []);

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
    // A document gets its memory (AGENTS.md) the first time it is opened. That is the
    // app's business, not the reader's: it runs in the background and shows nothing.
    if (!book.memory && !book.missing) mapDocument(book.id).catch(() => undefined);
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

  const deleteNote = async (highlight: Highlight) => {
    if (!reader) return;
    await removeHighlight(reader.id, highlight.id);
    setHighlights((all) => all.filter((h) => h.id !== highlight.id));
  };

  const pending = useMemo(() => draft && { page: draft.page, quads: draft.quads }, [draft]);

  const active = providers?.active ?? null;
  const shownPage = reader && where?.book === reader.id ? where.page : null;

  // The companion offers its help once the reader rests on a page, not on one flipped
  // through; the server decides whether the page is worth an offer, and how often.
  useEffect(() => {
    setCompanion(null);
    if (!reader || shownPage === null || !companionOn) return;
    const bookId = reader.id;
    const t = setTimeout(() => {
      fetchCompanion(bookId, shownPage)
        .then((offer) => setCompanion(offer))
        .catch(() => undefined);
    }, COMPANION_DWELL);
    return () => clearTimeout(t);
  }, [reader?.id, shownPage, companionOn]);

  const acceptCompanion = () => {
    if (!companion) return;
    setCompanion(null);
    setAsk({ mention: "", nonce: Date.now(), send: companion.message });
    setTab("agent");
  };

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
              onPage={(page) =>
                setWhere((was) =>
                  was?.book === reader.id && was.page === page ? was : { book: reader.id, page },
                )
              }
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
                className={`sidebar-tab ${tab === "settings" ? "active" : ""}`}
                onClick={() => setTab("settings")}
              >
                SETTINGS
              </button>
            </div>
            {companion && (
              <div className="companion">
                <p className="companion-text">
                  {companion.kind === "thread" ? (
                    <>
                      You left this open on p. {companion.page}: <q>{companion.text}</q>
                    </>
                  ) : (
                    <>This is a page the document gets hard: {companion.text}</>
                  )}
                </p>
                <div className="companion-actions">
                  <button className="btn" onClick={acceptCompanion}>
                    {companion.kind === "thread" ? "Take it up again" : "Explain"}
                  </button>
                  <button
                    className="companion-close"
                    aria-label="Dismiss"
                    onClick={() => setCompanion(null)}
                  >
                    ×
                  </button>
                </div>
              </div>
            )}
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
              {tab === "settings" && (
                <div className="sidebar-pane">
                  <SettingsPanel
                    onChanged={refreshProviders}
                    companion={companionOn}
                    onCompanion={(on) => {
                      setCompanionOn(on);
                      void setPreferences({ companion: on });
                    }}
                  />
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
