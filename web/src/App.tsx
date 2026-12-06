import { useEffect, useState } from "react";
import PdfViewer from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import AgentPanel from "./panels/AgentPanel";
import LibraryView from "./library/LibraryView";
import PathPicker from "./library/PathPicker";
import {
  fetchCurrentBook,
  fetchProviders,
  openBook,
  type Book,
  type ProvidersResponse,
} from "./lib/api";

type Tab = "agent" | "settings";

// The app is either in the library or reading one book.
type View = { kind: "library" } | { kind: "reader"; book: Book };

export default function App() {
  const [tab, setTab] = useState<Tab>("agent");
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [view, setView] = useState<View | null>(null); // null until the app knows what to open
  const [hasLastBook, setHasLastBook] = useState(false);
  const [picking, setPicking] = useState(false);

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
        setView(book ? { kind: "reader", book } : { kind: "library" });
      })
      .catch(() => setView({ kind: "library" }));
  }, []);

  const openInto = (book: Book) => {
    setHasLastBook(true);
    setView({ kind: "reader", book });
  };

  // "Back to reading" asks the app again, so it resumes at the latest page.
  const backToReading = async () => {
    const { book } = await fetchCurrentBook();
    if (book) openInto(book);
  };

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
      {view?.kind === "reader" && (
        <div className="app-root">
          <div className="viewer-fill">
            <PdfViewer
              key={view.book.id}
              book={view.book}
              onLibrary={() => setView({ kind: "library" })}
              onOpenFile={() => setPicking(true)}
            />
          </div>
          <aside className="sidebar">
            <div className="sidebar-tabs">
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
              <div className="sidebar-pane" hidden={tab !== "agent"}>
                <AgentPanel activeProvider={active} />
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
