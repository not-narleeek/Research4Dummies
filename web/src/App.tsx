import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { READONLY } from "./lib/readonly";
import PdfViewer, { type Jump } from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import AgentPanel from "./panels/AgentPanel";
import NotesPanel from "./panels/NotesPanel";
import PageInsight from "./panels/PageInsight";
import LibraryView from "./library/LibraryView";
import PathPicker from "./library/PathPicker";
import Icon from "./Icon";
import {
  artifactKey,
  LOADING,
  type ArtifactJob,
  type ArtifactOutcome,
  type ArtifactState,
  type ArtifactType,
} from "./panels/Artifacts";
import {
  DEFAULT_PREFERENCES,
  fetchAnswers,
  fetchCurrentBook,
  fetchConnections,
  fetchHighlights,
  fetchProviders,
  fetchPreferences,
  setPreferences,
  fetchCompanion,
  checkEquationLatex,
  openBook,
  mapDocument,
  removeAnswer,
  removeConnection,
  removeHighlight,
  saveAnswer,
  saveConnection,
  saveHighlight,
  setNoteThought,
  type Answer,
  type Book,
  type MotionSpec,
  type Capture,
  type Companion,
  type Preferences,
  type Connection,
  type Highlight,
  type ProvidersResponse,
} from "./lib/api";

/** ms to wait before each further attempt to learn which agent is in use; the server may
 * still be coming up. The last failure is told to the reader instead of retried forever. */
const PROVIDER_RETRY_MS = [500, 1000, 2000, 4000];

const wait = (ms: number) => {
  const { promise, resolve } = Promise.withResolvers<void>();
  setTimeout(resolve, ms);
  return promise;
};

/** What is laid over the page beside the notes: the agent's conversation, or the settings. */
type Sheet = "agent" | "settings" | null;

/** A "#rrggbb" colour as the channels a design token takes (`250 204 21`); a factor
 * under 1 gives its darker shade, the flash of a note just kept in it. */
const channels = (hex: string | undefined, factor = 1) =>
  hex && [1, 3, 5].map((at) => Math.round(parseInt(hex.slice(at, at + 2), 16) * factor)).join(" ");
const DARKER = 0.86;

// ms the reader rests on a page before the companion may offer its help
const COMPANION_DWELL = 4000;

/** A note put to the agent: its reference set in the input, or a whole message sent at
 * once; `artifact` when the app asked for one of the note's artifacts, which is kept
 * on the note when the agent is done. */
type Ask = { mention: string; nonce: number; send?: string; artifact?: ArtifactJob };

// The app is either in the library or reading one book.
type View = { kind: "library" } | { kind: "reader"; book: Book };

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function App() {
  const [sheet, setSheet] = useState<Sheet>(null);
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [view, setView] = useState<View | null>(null); // null until the app knows what to open
  const [hasLastBook, setHasLastBook] = useState(false);
  // the reader's "Open…": the library bar does its own adding
  const [picking, setPicking] = useState(false);
  // The open book's saved highlights, and the passage waiting to be saved or cancelled.
  const [highlights, setHighlights] = useState<Highlight[]>([]);
  const [checkingLatex, setCheckingLatex] = useState(false); // an equation's LaTeX is being checked
  const latexCheck = useRef<{ draft: Capture; done: Promise<void> } | null>(null);
  const [answers, setAnswers] = useState<Answer[]>([]); // answers kept as cards
  const [connections, setConnections] = useState<Connection[]>([]); // connections kept as cards
  const [draft, setDraft] = useState<Capture | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [jump, setJump] = useState<Jump | null>(null);
  // the page shown, for the book it belongs to; the companion's offer on it, if any
  const [where, setWhere] = useState<{ book: string; page: number } | null>(null);
  const [companion, setCompanion] = useState<Companion | null>(null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const companionOn = prefs?.companion ?? false;
  // the notes drawer, opened from the bar or by a capture (then it closes with the
  // capture); the reader's pointer over it is where the companion's offer must wait
  const [notesOpen, setNotesOpen] = useState(false);
  const notesByCapture = useRef(false); // the drawer was opened by a capture alone
  const drawerRef = useRef<HTMLElement>(null);
  // a note or capture for the agent: a reference put into its input, or a whole message sent at once
  const [ask, setAsk] = useState<Ask | null>(null);
  // the runs asked for from the notes: each in flight ("loading"), or why it failed
  const [artifactState, setArtifactState] = useState<ArtifactState>({});
  const loadingHighlightsFor = useRef<string | null>(null);
  // the book last opened this run: what "Back to reading" opens when no session was recorded
  const lastOpened = useRef<Book | null>(null);

  const reader = view?.kind === "reader" ? view.book : null;

  // The agent in use decides what the reader offers (Explain, Ask, connections). A request
  // that fails is retried; if they all do, what was last known stays and the reader is told,
  // rather than every agent affordance vanishing as if none were connected.
  const [providersUnknown, setProvidersUnknown] = useState(false);
  const refreshProviders = useCallback(async () => {
    for (let attempt = 0; ; attempt++) {
      try {
        setProviders(await fetchProviders());
        setProvidersUnknown(false);
        return;
      } catch {
        if (attempt >= PROVIDER_RETRY_MS.length) {
          setProvidersUnknown(true);
          return;
        }
        await wait(PROVIDER_RETRY_MS[attempt]);
      }
    }
  }, []);
  useEffect(() => {
    void refreshProviders();
  }, [refreshProviders]);

  useEffect(() => {
    fetchPreferences().then(setPrefs, () => setPrefs(DEFAULT_PREFERENCES));
  }, []);

  // The reader's two marker colours reach the page as design tokens: the stroke over a
  // kept passage (and behind its words wherever the app shows them again), and the one
  // over a note the agent added to. The design's own values stand until the reader
  // changes them.
  useEffect(() => {
    const style = document.documentElement.style;
    for (const [variable, colour, own] of [
      ["--marker-rgb", channels(prefs?.note_color), channels(DEFAULT_PREFERENCES.note_color)],
      ["--marker-deep-rgb", channels(prefs?.note_color, DARKER), channels(DEFAULT_PREFERENCES.note_color, DARKER)],
      ["--worked-rgb", channels(prefs?.worked_color), channels(DEFAULT_PREFERENCES.worked_color)],
      ["--worked-deep-rgb", channels(prefs?.worked_color, DARKER), channels(DEFAULT_PREFERENCES.worked_color, DARKER)],
    ] as const) {
      // the design's own values stand until the reader changes them
      if (colour === own || colour === undefined) style.removeProperty(variable);
      else style.setProperty(variable, colour);
    }
  }, [prefs?.note_color, prefs?.worked_color]);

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
    lastOpened.current = book;
    setHasLastBook(true);
    setView({ kind: "reader", book });
    setDraft(null);
    setNoteError(null);
    // Highlights of a book that was just left must not land on the one opened now.
    loadingHighlightsFor.current = book.id;
    setArtifactState({});
    // A document gets its memory (AGENTS.md) the first time it is opened. That is the
    // app's business, not the reader's: it runs in the background and shows nothing.
    if (!book.memory && !book.missing && !READONLY) mapDocument(book.id).catch(() => undefined);
    setConnections([]);
    Promise.all([fetchHighlights(book.id), fetchAnswers(book.id), fetchConnections(book.id)]).then(
      ([loaded, kept, linked]) => {
        if (loadingHighlightsFor.current !== book.id) return;
        setHighlights(loaded);
        setAnswers(kept);
        setConnections(linked);
      },
      (e: unknown) => {
        if (loadingHighlightsFor.current === book.id) setNoteError(errorText(e));
      },
    );
  };

  // "Back to reading" asks the app again, so it resumes at the latest page; with no
  // session recorded anywhere, it returns to the book this run opened last.
  const backToReading = async () => {
    const { book } = await fetchCurrentBook();
    if (book) openInto(book);
    else if (lastOpened.current) openInto(lastOpened.current);
  };

  // An equation's LaTeX is the text layer's reading until the agent has checked it
  // against the page. The check starts when the equation is captured and the capture
  // card shows its result; a save waits for it a little, and otherwise keeps the
  // first reading.
  const CHECK_WAIT_MS = 20000; // how long a save waits for a check still running
  const checkLatex = (capture: Capture) => {
    if (!reader) return;
    setCheckingLatex(true);
    const settle = (change: Partial<Capture>) =>
      setDraft((d) => (d === capture ? { ...d, ...change } : d));
    const done = checkEquationLatex(reader.id, capture)
      .then(({ latex, checked, detail }) =>
        settle(checked ? { latex, latex_by: "agent" } : { latexTrouble: detail }),
      )
      .catch((e) =>
        settle({ latexTrouble: `The transcription was not checked: ${e instanceof Error ? e.message : String(e)}` }),
      )
      .finally(() => {
        if (latexCheck.current?.done === done) {
          latexCheck.current = null;
          setCheckingLatex(false);
        }
      });
    latexCheck.current = { draft: capture, done };
  };
  const keepCapture = async (capture: Capture, thought: string) => {
    const check = latexCheck.current;
    if (check?.draft === capture) {
      const { promise, resolve } = Promise.withResolvers<void>();
      setTimeout(resolve, CHECK_WAIT_MS);
      await Promise.race([check.done, promise]);
    }
    // who made the LaTeX is said of an equation's note only; a text layer's reading is the default
    return saveHighlight(
      reader!.id,
      { ...capture, latex_by: capture.latex ? (capture.latex_by ?? "layer") : undefined },
      thought,
    );
  };

  const saveCapture = async (thought: string) => {
    if (!draft || !reader) return;
    noteSaved(await keepCapture(draft, thought));
    setDraft(null);
    closeNotes();
  };
  // the drawer a capture opened goes with the capture
  const closeNotes = () => {
    if (notesByCapture.current) setNotesOpen(false);
    notesByCapture.current = false;
  };
  const toggleNotes = () => {
    notesByCapture.current = false;
    setNotesOpen((open) => !open);
  };

  // an element kept again is its note already kept: that note takes the saved one's place
  const noteSaved = (saved: Highlight) =>
    setHighlights((all) => [saved, ...all.filter((h) => h.id !== saved.id)]);

  const askAbout = (highlight: Highlight) => {
    setAsk({ mention: `@No.${highlight.number} `, nonce: Date.now() });
    setSheet("agent");
  };

  // The agent is sent a note's reference with a question read at once. Explain asks
  // for the intuition of a passage, of an equation or of a figure; Visualize puts an
  // equation in movement, and nothing more (its explanation is Explain's); Connections
  // has it search the literature for what echoes the passage, how it is read, what
  // shaped it and what it shaped.
  const questionFor = (type: ArtifactType, note: { number: number; figure?: boolean; math?: boolean }) => {
    const mention = `@No.${note.number}`;
    switch (type) {
      case "explain":
        return note.figure
          ? `${mention} Read this figure: what it plots, panel by panel, its axes, and what to take from it.`
          : note.math
            ? `${mention} Explain this equation: first its LaTeX as the page prints it (the image attached corrects the note's transcription where they differ), then each symbol, then the intuition and what the equation says.`
            : `${mention} Explain this passage: the intuition first, then the detail.`;
      case "visualize":
        return `${mention} Put this expression in movement with show_equation_motion. Show the plot only: do not explain the symbols or the plot.`;
      case "connections":
        return (
          `${mention} Find the connections of this passage: who echoes or quotes it, how it is` +
          " read (flag readings that differ), what came before it, and what it went on to shape."
        );
      case "ask":
        return `${mention} `;
    }
  };

  /** Ask the agent for one of a note's artifacts from any surface (the page, a note
   * card); the run is watched under that artifact until it is kept on the note. */
  const runArtifact = (type: ArtifactType, note: Highlight) => {
    setArtifactState((all) => ({ ...all, [artifactKey(note, type)]: LOADING }));
    setAsk({
      mention: `@No.${note.number} `,
      nonce: Date.now(),
      send: questionFor(type, note),
      artifact: { id: note.id, number: note.number, type },
    });
    setSheet("agent");
  };

  /** What a run left once the agent is done: its answer is kept as a card on the note
   * under its artifact (asking again adds one; those kept stay), and each connection
   * it showed as a card too. A failure is said on the note, with the offer to try again. */
  const settleArtifact = async (job: ArtifactJob, outcome: ArtifactOutcome) => {
    const key = artifactKey(job, job.type);
    const nothing = { answer: null, links: [] as string[] };
    if (!reader) return nothing;
    if ("error" in outcome) {
      setArtifactState((all) => ({ ...all, [key]: outcome.error }));
      return nothing;
    }
    const links: string[] = [];
    const kept = { answer: null as number | null };
    try {
      if (outcome.answer.trim()) {
        const { question, answer, motion } = outcome;
        const saved = await saveAnswer(reader.id, { question, answer, notes: [job.id], motion, artifact: job.type });
        setAnswers((all) => [...all, saved]);
        kept.answer = saved.number;
      }
      const shown = new Set<string>();
      for (const [category, item] of outcome.connections) {
        if (shown.has(item.url)) continue;
        shown.add(item.url);
        if (connections.some((c) => c.note === job.number && c.url === item.url)) continue;
        const saved = await saveConnection(reader.id, { note: job.id, category, item });
        setConnections((all) => [...all, saved]);
        links.push(saved.url);
      }
      setArtifactState((all) => {
        const { [key]: done, ...rest } = all;
        return rest;
      });
    } catch (e) {
      setArtifactState((all) => ({
        ...all,
        [key]: `it was made, but could not be kept beside the PDF: ${errorText(e)} It is still in the agent's conversation.`,
      }));
    }
    return { answer: kept.answer, links };
  };

  // "Explain", "Visualize" and "Ask" on a capture: the passage is kept as a note
  // first, then the agent is given its reference.
  const actOnCapture = async (kind: "explain" | "visualize" | "ask", thought: string) => {
    if (!draft || !reader) return;
    const capture = draft;
    const saved = await keepCapture(capture, thought);
    noteSaved(saved);
    setDraft(null);
    closeNotes();
    if (kind === "ask") askAbout(saved);
    else runArtifact(kind, saved);
  };

  // A passage kept from the page itself, then given to the agent at once: it becomes
  // a note without a thought, and the agent tab opens on its answer
  const actOnPassage = async (kind: "explain" | "visualize" | "connect", capture: Capture) => {
    try {
      const saved = await keepCapture(capture, "");
      noteSaved(saved);
      runArtifact(kind === "connect" ? "connections" : kind, saved);
    } catch (e) {
      setNoteError(errorText(e));
    }
  };

  const keepAnswer = async (kept: {
    question: string;
    answer: string;
    notes: string[];
    motion?: MotionSpec;
    artifact?: ArtifactType; // what the app asked for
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

  const keepConnection = async (
    category: Connection["category"],
    item: Omit<Connection, "id" | "number" | "page" | "note" | "created_at" | "card">,
    note: number | null,
  ) => {
    if (!reader) throw new Error("No document is open.");
    const saved = await saveConnection(reader.id, {
      note: note === null ? null : (highlights.find((h) => h.number === note)?.id ?? null),
      category,
      item,
    });
    setConnections((all) => [...all, saved]);
    return saved;
  };

  const deleteConnection = async (connection: Connection) => {
    if (!reader) return;
    await removeConnection(reader.id, connection.id);
    setConnections((all) => all.filter((c) => c.id !== connection.id));
  };

  // the reader's comment on a kept note, on the card and in its file beside the PDF
  const commentNote = async (highlight: Highlight, thought: string) => {
    if (!reader) throw new Error("No document is open.");
    const saved = await setNoteThought(reader.id, highlight.id, thought);
    noteSaved(saved);
    return saved;
  };

  // N (or Cmd/Ctrl+K) opens and closes the notes, unless the reader is typing
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (view?.kind !== "reader") return; // the library's search owns / and Cmd/Ctrl+K
      const el = e.target as HTMLElement | null;
      if (el?.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key === "n" && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        toggleNotes();
      } else if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        toggleNotes();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view?.kind]);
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
    let t: number;
    // Not while the reader is working in the notes or a sheet, where the offer would
    // land over what they are using: then it waits another dwell.
    const schedule = () => {
      t = window.setTimeout(() => {
        if (drawerRef.current?.matches(":hover")) return schedule();
        fetchCompanion(bookId, shownPage)
          .then((offer) => setCompanion(offer))
          .catch(() => undefined);
      }, COMPANION_DWELL);
    };
    schedule();
    return () => window.clearTimeout(t);
  }, [reader?.id, shownPage, companionOn, notesOpen, sheet]);

  const dismissCompanion = () => setCompanion(null);
  const acceptCompanion = () => {
    if (!companion) return;
    setCompanion(null);
    setAsk({ mention: "", nonce: Date.now(), send: companion.message });
    setSheet("agent");
  };

  return (
    <>
      {view === null && <div className="app-boot">Loading…</div>}
      {view?.kind === "library" && (
        <LibraryView
          onOpen={openInto}
          onBackToReading={hasLastBook ? backToReading : undefined}
        />
      )}
      {reader && prefs && (
        <div className="app-root">
          {/* the notes are a drawer over the page's right, opened on demand: the page
              has the whole width otherwise. It stays mounted, so a capture's state and an
              export's notice survive its being closed. */}
          <aside className="notes-drawer" ref={drawerRef} aria-label="Notes" hidden={!notesOpen}>
            <div className="sidebar-pane">
              <NotesPanel
                  bookId={reader.id}
                  artifactState={artifactState}
                  onRun={active ? runArtifact : undefined}
                  highlights={highlights}
                  draft={draft}
                  loadError={noteError}
                  checkingLatex={checkingLatex}
                  onSave={saveCapture}
                  onCancel={() => {
                    setDraft(null);
                    closeNotes();
                  }}
                  onDelete={deleteNote}
                  answers={answers}
                  onDeleteAnswer={deleteAnswer}
                  onAction={active ? actOnCapture : undefined}
                  agentUnknown={providersUnknown}
                  onRetryAgent={() => void refreshProviders()}
                  onJumpPage={(page) => setJump({ page, nonce: Date.now() })}
                  onAsk={active ? askAbout : undefined}
                  connections={connections}
                  onDeleteConnection={deleteConnection}
                  onJump={(highlight) => {
                    notesByCapture.current = false;
                    setNotesOpen(false);
                    setJump({ page: highlight.page, highlightId: highlight.id, nonce: Date.now() });
                  }}
                />
            </div>
          </aside>
          {companion && (
            <PageInsight
              key={`${companion.page}:${companion.message}`}
              insight={companion}
              onExplain={acceptCompanion}
              onDismiss={dismissCompanion}
            >
              {companion.kind === "thread" ? (
                <>
                  You left this open on p. {companion.page}: <q>{companion.text}</q>
                </>
              ) : (
                <>This is a page the document gets hard: {companion.text}</>
              )}
            </PageInsight>
          )}
          <div className="viewer-fill">
            <PdfViewer
              key={reader.id}
              book={reader}
              initialMode={prefs.page_mode}
              highlights={highlights}
              pending={pending}
              jump={jump}
              agent={active !== null}
              answers={answers}
              connections={connections}
              artifactState={artifactState}
              onRun={active ? runArtifact : undefined}
              onAsk={active ? askAbout : undefined}
              onDeleteAnswer={deleteAnswer}
              onMenuAction={actOnPassage}
              onDeleteConnection={deleteConnection}
              onOpenNote={(highlight) => {
                setSheet(null);
                notesByCapture.current = false;
                setNotesOpen(true);
                setJump({ page: highlight.page, highlightId: highlight.id, nonce: Date.now() });
              }}
              onComment={commentNote}
              notesCount={highlights.length}
              notesOpen={notesOpen}
              onNotes={toggleNotes}
              onCapture={(capture) => {
                setDraft(capture);
                setSheet(null); // the capture card is in the notes
                if (!notesOpen) notesByCapture.current = true;
                setNotesOpen(true);
                if (active && capture.math && capture.latex) checkLatex(capture);
              }}
              onLibrary={() => setView({ kind: "library" })}
              sheet={sheet}
              onSheet={setSheet}
              onOpenFile={() => setPicking(true)}
              onPage={(page) =>
                setWhere((was) =>
                  was?.book === reader.id && was.page === page ? was : { book: reader.id, page },
                )
              }
            />
            {/* the agent's conversation stays mounted while its sheet is closed: it is
                the component's state, and an answer may still be streaming */}
            <section className="side-sheet side-sheet-agent" aria-label="Agent" hidden={sheet !== "agent"}>
              <header className="side-sheet-head">
                <span>Agent</span>
                <button className="btn side-sheet-close" onClick={() => setSheet(null)} aria-label="Close">
                  <Icon name="close" />
                </button>
              </header>
                <div className="sidebar-pane">
                <AgentPanel
                  key={reader.id}
                  bookId={reader.id}
                  activeProvider={active}
                  unknown={providersUnknown}
                  loading={providers === null}
                  onRetry={() => void refreshProviders()}
                  highlights={highlights}
                  ask={ask}
                  onSaveAnswer={keepAnswer}
                  onSaveConnection={keepConnection}
                  onArtifact={settleArtifact}
                />
              </div>
            </section>
            {sheet === "settings" && (
              <section className="side-sheet side-sheet-settings" aria-label="Settings">
                <header className="side-sheet-head">
                  <span>Settings</span>
                  <button className="btn side-sheet-close" onClick={() => setSheet(null)} aria-label="Close">
                    <Icon name="close" />
                  </button>
                </header>
                <div className="sidebar-pane">
                  <SettingsPanel
                    onChanged={refreshProviders}
                    prefs={prefs}
                    onPrefs={async (change) => {
                      await setPreferences(change);
                      setPrefs((p) => (p ? { ...p, ...change } : p));
                    }}
                    onReloadPrefs={async () => setPrefs(await fetchPreferences())}
                  />
                </div>
              </section>
            )}
          </div>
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
