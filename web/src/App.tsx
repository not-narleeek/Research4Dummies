import { useEffect, useMemo, useRef, useState } from "react";
import PdfViewer, { type Jump } from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import AgentPanel from "./panels/AgentPanel";
import NotesPanel from "./panels/NotesPanel";
import LibraryView from "./library/LibraryView";
import PathPicker from "./library/PathPicker";
import {
  fetchCurrentBook,
  fetchHighlights,
  fetchProviders,
  openBook,
  removeHighlight,
  saveHighlight,
  type Book,
  type Capture,
  type Highlight,
  type ProvidersResponse,
} from "./lib/api";

type Tab = "notes" | "agent" | "settings";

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
  const [draft, setDraft] = useState<Capture | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [jump, setJump] = useState<Jump | null>(null);
  // a note to ask the agent about: its reference, put in the agent's input
  const [ask, setAsk] = useState<{ mention: string; nonce: number } | null>(null);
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
    fetchHighlights(book.id).then(
      (loaded) => {
        if (loadingHighlightsFor.current === book.id) setHighlights(loaded);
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
                  onAsk={active ? askAbout : undefined}
                  onJump={(highlight) =>
                    setJump({ page: highlight.page, highlightId: highlight.id, nonce: Date.now() })
                  }
                />
              </div>
              <div className="sidebar-pane" hidden={tab !== "agent"}>
                <AgentPanel activeProvider={active} highlights={highlights} ask={ask} />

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
