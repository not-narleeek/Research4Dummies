// The library's catalog: a bar (what the library is, what to look for, how to order
// it, what to add, and where the reader left off), a rail of views over one list of
// papers, and the papers as cards or as a table. Nothing here is repeated per card
// that is not a signal; the rest waits for the pointer.

import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import {
  deleteProject,
  downloadBibliography,
  fetchBooks,
  fetchPreferences,
  fetchProjects,
  importFolder,
  addPaper,
  openBookNotes,
  relinkBook,
  removeBook,
  revealBook,
  searchNotes,
  setBookProjects,
  setBookTags,
  updateBook,
  updateProject,
  type Book,
  type CoverStyle,
  type Project,
} from "../lib/api";
import Toast from "../Toast";
import Icon from "../Icon";
import PathPicker from "./PathPicker";
import LibraryRail from "./LibraryRail";
import PaperCard from "./PaperCard";
import PaperList from "./PaperList";
import type { Acts } from "./PaperActions";
import { Dialog, DialogFoot, MENU_GAP, Menu, type MenuItem } from "./Primitives";
import { ClipboardDialog, EditDialog, PickPapersDialog, ProjectDialog, TagDialog } from "./LibraryDialogs";
import {
  continueTarget,
  DESC_FIRST,
  displayTitle,
  filterCount,
  groupByProject,
  inSection,
  isSortKey,
  matchesQuery,
  nextSort,
  NO_FILTERS,
  passes,
  plural,
  sectionCounts,
  sectionTitle,
  SORTS,
  sortBooks,
  sortLabel,
  STATUSES,
  STATUS_LABEL,
  toggled,
  writeDrag,
  type Filters,
  type Section,
  type Sort,
} from "./libraryFilters";

type Props = {
  onOpen: (book: Book) => void;
  /** Re-opens the book that was read last; absent when nothing has been read yet. */
  onBackToReading?: () => Promise<void>;
};

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** What an action came to; `key` makes a new message restart the toast's clock. */
type Flash = { text: string; kind: "notice" | "error"; key: number };
const FLASH_MS = { notice: 4000, error: 8000 };

/** How the catalog is laid out for this browser: not a reader preference, so it stays local. */
type Ui = { view: "grid" | "list"; sort: Sort; rail: boolean; group: boolean };
const UI_KEY = "r4d.library.ui";

function readUi(): Ui {
  const plain: Ui = { view: "grid", sort: { key: "recent", desc: DESC_FIRST.recent }, rail: true, group: false };
  try {
    const saved = JSON.parse(localStorage.getItem(UI_KEY) ?? "{}") as {
      view?: unknown;
      sort?: { key?: unknown; desc?: unknown };
      rail?: unknown;
      group?: unknown;
    };
    const key = isSortKey(saved.sort?.key) ? saved.sort.key : plain.sort.key;
    return {
      view: saved.view === "list" ? "list" : plain.view,
      sort: {
        key,
        desc: typeof saved.sort?.desc === "boolean" ? saved.sort.desc : DESC_FIRST[key],
      },
      rail: saved.rail !== false,
      group: saved.group === true,
    };
  } catch {
    return plain;
  }
}

type Modal =
  | { kind: "import-folder"; into?: string }
  | { kind: "import-files"; into?: string }
  | { kind: "clipboard" }
  | { kind: "project"; project?: Project; then: string[] }
  | { kind: "tag"; book: Book }
  | { kind: "edit"; book: Book }
  | { kind: "relink"; book: Book }
  | { kind: "remove"; book: Book }
  | { kind: "remove-project"; project: Project }
  | { kind: "pick-papers"; project: Project };

export default function LibraryView({ onOpen, onBackToReading }: Props) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [loadFailed, setLoadFailed] = useState(false);
  const [coverStyle, setCoverStyleState] = useState<CoverStyle>("page1");
  const [section, setSection] = useState<Section>({ kind: "all" });
  const [query, setQuery] = useState("");
  const [noteHits, setNoteHits] = useState<Set<string> | null>(null);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [ui, setUi] = useState<Ui>(readUi);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [flash, setFlash] = useState<Flash | null>(null);
  const [modal, setModal] = useState<Modal | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const notify = (text: string, kind: Flash["kind"] = "notice") => setFlash({ text, kind, key: Date.now() });
  const fail = (e: unknown) => notify(errorText(e), "error");

  const load = useCallback(async () => {
    try {
      const [list, rails] = await Promise.all([fetchBooks(), fetchProjects()]);
      setBooks(list);
      setProjects(rails);
      setLoadFailed(false);
      setSelected((old) => new Set([...old].filter((id) => list.some((book) => book.id === id))));
    } catch {
      setLoadFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    fetchPreferences()
      .then(({ cover_style }) => setCoverStyleState(cover_style))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(UI_KEY, JSON.stringify(ui));
    } catch {
      // private mode: the layout is asked for again next time
    }
  }, [ui]);

  // what the saved notes hold, for the search: it arrives late, so the papers' own
  // words match first and the note hits join them when they do
  useEffect(() => {
    const words = query.trim();
    if (!words) {
      setNoteHits(null);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      searchNotes(words)
        .then(({ ids }) => {
          if (!stale) setNoteHits(new Set(ids));
        })
        .catch(() => {
          if (!stale) setNoteHits(null);
        });
    }, 180);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [query]);

  // a view that has gone (its project deleted, its tag forgotten) falls back to All papers
  useEffect(() => {
    if (section.kind === "project" && !projects.some((p) => p.id === section.id)) setSection({ kind: "all" });
  }, [projects, section]);

  // / or Cmd+K reaches the search; Esc lets go of the search, then of the selection
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (modal) return; // a dialog is open: its own Escape has its way
      const typing = !!(e.target as HTMLElement | null)?.closest("input, textarea, select, [contenteditable]");
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
      } else if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
      } else if (e.key === "Escape") {
        if (document.activeElement === searchRef.current && query) setQuery("");
        else if (selected.size > 0) setSelected(new Set());
        else if (document.activeElement === searchRef.current) searchRef.current?.blur();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [modal, query, selected.size]);

  const list = books ?? [];
  const counts = useMemo(() => sectionCounts(list), [books]); // eslint-disable-line react-hooks/exhaustive-deps
  const tags = useMemo(
    () => [...new Set(list.flatMap((book) => book.tags))].sort(new Intl.Collator(undefined, { sensitivity: "base" }).compare),
    [books], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const inView = useMemo(() => list.filter((book) => inSection(book, section)), [books, section]);
  const searching = query.trim() !== "";
  const filtering = filterCount(filters) > 0;
  const visible = useMemo(
    () =>
      sortBooks(
        list.filter(
          (book) =>
            inSection(book, section) &&
            passes(book, filters) &&
            (!searching || matchesQuery(book, query.trim()) || noteHits?.has(book.id) === true),
        ),
        ui.sort,
      ),
    [books, section, filters, query, noteHits, ui.sort, searching], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const project = section.kind === "project" ? (projects.find((p) => p.id === section.id) ?? null) : null;
  // grouping repeats a paper under each of its projects: it belongs to the views that
  // span projects, not to one project's or one tag's own
  const groupable = projects.length > 0 && !project && section.kind !== "tag";
  const grouping = ui.group && groupable;
  const resume = useMemo(() => continueTarget(list), [books]); // eslint-disable-line react-hooks/exhaustive-deps
  const selection = useMemo(() => visible.filter((book) => selected.has(book.id)), [visible, selected]);

  const patchBook = (book: Book) => setBooks((all) => all?.map((b) => (b.id === book.id ? book : b)) ?? all);
  const toggleSelect = (book: Book) =>
    setSelected((old) => {
      const next = new Set(old);
      if (next.has(book.id)) next.delete(book.id);
      else next.add(book.id);
      return next;
    });
  const refreshProjects = () => fetchProjects().then(setProjects).catch(() => undefined);
  const run = async (what: Promise<unknown>, ok?: string) => {
    try {
      await what;
      if (ok) notify(ok);
    } catch (e) {
      fail(e);
    }
  };

  /** Put these papers under a project, or take them out of one; several papers at once. */
  const changeProjects = async (ids: string[], projectId: string | null) => {
    for (const id of ids) {
      const book = list.find((b) => b.id === id);
      if (!book) continue;
      const members = book.projects.map((p) => p.id);
      const next =
        projectId === null ? [] : members.includes(projectId) ? members.filter((x) => x !== projectId) : [...members, projectId];
      patchBook(await setBookProjects(id, next));
    }
    await refreshProjects();
  };
  const unfile = async (ids: string[]) => {
    for (const id of ids) patchBook(await setBookProjects(id, []));
    await refreshProjects();
  };
  /** Tag every selected paper, or take the tag from every one that has it. */
  const tagSelection = async (tag: string, on: boolean) => {
    for (const book of selection) {
      const next = on ? [...book.tags, tag] : book.tags.filter((t) => t !== tag);
      patchBook(await setBookTags(book.id, next));
    }
  };

  const acts: Acts = {
    open: onOpen,
    toggleProject: (ids, projectId) => void run(changeProjects(ids, projectId)),
    newProject: (book) => setModal({ kind: "project", then: book ? [book.id] : [] }),
    setTags: (book, next) => void run(setBookTags(book.id, next).then(patchBook)),
    newTag: (book) => setModal({ kind: "tag", book }),
    openNotes: (book) => void run(openBookNotes(book.id)),
    togglePin: (book) => void run(updateBook(book.id, { pinned: !book.pinned }).then(patchBook)),
    edit: (book) => setModal({ kind: "edit", book }),
    reveal: (book) => void run(revealBook(book.id)),
    relink: (book) => setModal({ kind: "relink", book }),
    remove: (book) => setModal({ kind: "remove", book }),
    rename: async (book, title) => patchBook(await updateBook(book.id, { title })),
  };

  const importAFolder = async (path: string, into?: string) => {
    const { added, unreadable } = await importFolder(path);
    const parts = [
      added.length > 0
        ? `Added ${plural(added.length, "paper")}.`
        : "Nothing new: every PDF in that folder is already in the library.",
    ];
    if (unreadable.length > 0) {
      const is = unreadable.length === 1 ? "is" : "are";
      parts.push(`Skipped ${plural(unreadable.length, "file")} that ${is} not readable PDFs: ${unreadable.join(", ")}.`);
    }
    notify(parts.join(" "));
    await load();
    if (into && added.length > 0) await changeProjects(added.map((book) => book.id), into);
  };

  const addFiles = async (paths: string[], into?: string) => {
    const added: Book[] = [];
    const skipped: string[] = [];
    for (const path of paths) {
      const name = path.split("/").pop();
      try {
        const book = await addPaper(path);
        if (book) added.push(book);
        else skipped.push(`${name}: already in the library`);
      } catch (e) {
        skipped.push(`${name}: ${errorText(e).replace(/\.$/, "")}`);
      }
    }
    const parts = [
      added.length > 0 ? `Added ${plural(added.length, "paper")}.` : "Nothing added",
      skipped.length > 0 ? `${added.length > 0 ? "Not added" : ""} — ${skipped.join("; ")}.` : "",
    ].filter(Boolean);
    notify(parts.join(" "), added.length > 0 ? "notice" : "error");
    if (added.length > 0) {
      await load();
      if (into) await changeProjects(added.map((book) => book.id), into);
    }
  };

  const onDragStart = (e: DragEvent<HTMLElement>, book: Book) => {
    // a card in the selection drags the whole selection with it
    writeDrag(e, selected.has(book.id) ? [...selected] : [book.id]);
  };
  const onDropPapers = (target: Project | null, ids: string[]) => {
    if (target) {
      void run(changeProjects(ids, target.id), `Filed ${plural(ids.length, "paper")} under ${target.name}.`);
    } else {
      void run(unfile(ids), `Moved ${plural(ids.length, "paper")} to the Inbox.`);
    }
  };

  const projectSaved = async (saved: Project, then: string[]) => {
    await refreshProjects();
    if (then.length > 0) await changeProjects(then, saved.id);
  };
  const removeProject = async (gone: Project) => {
    await deleteProject(gone.id);
    await refreshProjects();
    notify(`Deleted the project “${gone.name}”. Its papers stay in the library.`);
  };
  const colorProject = (colored: Project, color: string) =>
    void run(updateProject(colored.id, { color }).then(() => refreshProjects()));

  const go = (next: Section) => {
    setSection(next);
    setQuery("");
    setFilters(NO_FILTERS);
    setSelected(new Set());
  };

  const sortItems: MenuItem[] = SORTS.map((s) => ({
    label: s.label,
    checked: ui.sort.key === s.key,
    onSelect: () => setUi({ ...ui, sort: { key: s.key, desc: DESC_FIRST[s.key] } }),
  }));

  const addItems = (into?: string): MenuItem[] => [
    { label: "Import files…", onSelect: () => setModal({ kind: "import-files", into }) },
    { label: "Import folder…", onSelect: () => setModal({ kind: "import-folder", into }) },
    { label: "New from clipboard…", onSelect: () => setModal({ kind: "clipboard" }) },
    ...(into
      ? [
          {
            label: "Pick from the library…",
            onSelect: () => {
              const target = projects.find((p) => p.id === into);
              if (target) setModal({ kind: "pick-papers", project: target });
            },
          } satisfies MenuItem,
        ]
      : []),
  ];

  const filterItems: MenuItem[] = [
    { heading: "Status" },
    ...STATUSES.map((s) => ({
      label: s.label,
      checked: filters.status.includes(s.key),
      keepOpen: true,
      onSelect: () => setFilters({ ...filters, status: toggled(filters.status, s.key) }),
    })),
    { heading: "Project" },
    {
      label: "Inbox (no project)",
      checked: filters.project === "inbox",
      keepOpen: true,
      onSelect: () => setFilters({ ...filters, project: filters.project === "inbox" ? null : "inbox" }),
    },
    ...projects.map((p) => ({
      label: p.name,
      checked: filters.project === p.id,
      keepOpen: true,
      onSelect: () => setFilters({ ...filters, project: filters.project === p.id ? null : p.id }),
    })),
    { heading: "Issues" },
    {
      label: "Missing file",
      checked: filters.missing === true,
      keepOpen: true,
      onSelect: () => setFilters({ ...filters, missing: filters.missing === true ? null : true }),
    },
    {
      label: "File present",
      checked: filters.missing === false,
      keepOpen: true,
      onSelect: () => setFilters({ ...filters, missing: filters.missing === false ? null : false }),
    },
  ];

  const chips: { label: string; clear: () => void }[] = [
    ...(searching ? [{ label: `“${query.trim()}”`, clear: () => setQuery("") }] : []),
    ...filters.status.map((s) => ({
      label: STATUS_LABEL[s],
      clear: () => setFilters({ ...filters, status: filters.status.filter((x) => x !== s) }),
    })),
    ...(filters.project !== null
      ? [
          {
            label:
              filters.project === "inbox"
                ? "Inbox"
                : (projects.find((p) => p.id === filters.project)?.name ?? "Project"),
            clear: () => setFilters({ ...filters, project: null }),
          },
        ]
      : []),
    ...(filters.missing !== null
      ? [
          {
            label: filters.missing ? "Missing file" : "File present",
            clear: () => setFilters({ ...filters, missing: null }),
          },
        ]
      : []),
  ];

  const card = (book: Book) => (
    <PaperCard
      key={book.id}
      book={book}
      coverStyle={coverStyle}
      projects={projects}
      tags={tags}
      acts={acts}
      selected={selected.has(book.id)}
      selecting={selection.length > 0}
      onToggleSelect={toggleSelect}
      onDragStart={onDragStart}
    />
  );

  const emptyText = project
    ? "No papers in this project yet."
    : section.kind === "inbox"
      ? "Every paper is filed under a project."
      : section.kind === "reading"
        ? "Nothing is being read right now."
        : section.kind === "notes"
          ? "No notes yet. Keep a passage while reading and it shows up here."
          : section.kind === "attention"
            ? "Nothing needs attention."
            : section.kind === "tag"
              ? "No papers carry this tag."
              : "";

  const content: ReactNode =
    books === null && !loadFailed ? (
      <p className="lib-empty">Loading…</p>
    ) : books === null && loadFailed ? (
      <div className="lib-empty">
        <p className="lib-empty-title">The library could not be loaded.</p>
        <p>The app server has to be running on localhost:8110. Start it, then try again.</p>
        <button type="button" className="btn" onClick={() => void load()}>
          Try again
        </button>
      </div>
    ) : list.length === 0 ? (
      <div className="lib-empty">
        <p className="lib-empty-title">Your library is empty.</p>
        <p>
          Add papers from this computer, or an arXiv link from the clipboard. Nothing is copied: the
          library remembers where each file is and how far you have read.
        </p>
        <Menu label="Add papers" buttonClass="btn btn-primary" items={addItems()} />
      </div>
    ) : visible.length === 0 ? (
      <div className="lib-empty">
        <p className="lib-empty-title">{searching || filtering ? "Nothing matches." : "Nothing here yet."}</p>
        {searching || filtering ? (
          <>
            <p>Let the search or a filter go, and the view comes back.</p>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setQuery("");
                setFilters(NO_FILTERS);
              }}
            >
              Clear search and filters
            </button>
          </>
        ) : (
          <p>{emptyText}</p>
        )}
      </div>
    ) : ui.view === "list" ? (
      <PaperList
        books={visible}
        projects={projects}
        tags={tags}
        acts={acts}
        sort={ui.sort}
        onSort={(key) => setUi({ ...ui, sort: nextSort(ui.sort, key) })}
        selected={selected}
        onToggleSelect={toggleSelect}
        onSelectMany={(picked, on) =>
          setSelected((old) => {
            const next = new Set(old);
            for (const book of picked) {
              if (on) next.add(book.id);
              else next.delete(book.id);
            }
            return next;
          })
        }
        onDragStart={onDragStart}
      />
    ) : grouping ? (
      groupByProject(visible, projects).map((group) => (
        <section key={group.project?.id ?? "inbox"} className="lib-group">
          <h3 className="lib-group-title">
            {group.project ? (
              <>
                <i className="lib-dot" style={{ background: group.project.color }} aria-hidden="true" />
                {group.project.name}
              </>
            ) : (
              "Inbox"
            )}
            <span className="lib-sub">{group.books.length}</span>
          </h3>
          <ul className="card-grid">{group.books.map(card)}</ul>
        </section>
      ))
    ) : (
      <ul className="card-grid">{visible.map(card)}</ul>
    );

  const firstSelected = selection[0];

  return (
    <div className="library">
      <header className="lib-bar">
        <button
          type="button"
          className="lib-icon-btn"
          onClick={() => setUi({ ...ui, rail: !ui.rail })}
          aria-label={ui.rail ? "Hide sidebar" : "Show sidebar"}
          aria-expanded={ui.rail}
          title="Sidebar"
        >
          <Icon name="sidebar" />
        </button>
        <h1 className="lib-heading">
          Library
          {books !== null && <span className="lib-count"> · {plural(books.length, "paper")}</span>}
          {counts.attention > 0 && (
            <button
              type="button"
              className="lib-missing"
              onClick={() => go({ kind: "attention" })}
              title="Papers whose file has moved or is gone"
            >
              {" · "}
              {counts.attention} missing
            </button>
          )}
        </h1>
        <div className="lib-search">
          <input
            ref={searchRef}
            className="lib-search-input"
            type="search"
            value={query}
            spellCheck={false}
            autoComplete="off"
            placeholder="Search title, author, tag, project, notes"
            aria-label="Search the library"
            onChange={(e) => setQuery(e.target.value)}
          />
          {!query && (
            <kbd className="lib-kbd" aria-hidden="true">
              /
            </kbd>
          )}
        </div>
        <div className="lib-tools">
          <Menu
            label={
              <>
                Sort <span className="lib-tool-value">{sortLabel(ui.sort)}</span> <Icon name="chevron-down" />
              </>
            }
            buttonClass="lib-tool"
            align="end"
            items={sortItems}
          />
          <div className="lib-seg" role="group" aria-label="View">
            <button type="button" aria-pressed={ui.view === "grid"} onClick={() => setUi({ ...ui, view: "grid" })}>
              Grid
            </button>
            <button type="button" aria-pressed={ui.view === "list"} onClick={() => setUi({ ...ui, view: "list" })}>
              List
            </button>
          </div>
          <Menu
            label={
              <>
                Add papers <Icon name="chevron-down" />
              </>
            }
            buttonClass="btn"
            align="end"
            items={addItems()}
          />
          {resume ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onOpen(resume)}
              title={`Resume ${displayTitle(resume.title)}`}
            >
              Continue reading <Icon name="arrow-right" />
            </button>
          ) : (
            <button type="button" className="btn" onClick={() => void onBackToReading?.()} disabled={!onBackToReading}>
              Back to reading
            </button>
          )}
        </div>
      </header>

      <div className="lib-body">
        {ui.rail && (
          <LibraryRail
            counts={counts}
            section={section}
            onSection={go}
            projects={projects}
            tags={tags}
            onNewProject={() => setModal({ kind: "project", then: [] })}
            onRenameProject={(renamed) => setModal({ kind: "project", project: renamed, then: [] })}
            onProjectColor={colorProject}
            onDeleteProject={(gone) => setModal({ kind: "remove-project", project: gone })}
            onDropPapers={onDropPapers}
          />
        )}
        <main className="lib-main">
          {books !== null && (
            <div className="lib-head">
              <div className="lib-head-id">
                {project ? (
                  <>
                    <h2 className="lib-title">
                      <i className="lib-dot lib-dot-lg" style={{ background: project.color }} aria-hidden="true" />
                      {project.name}
                    </h2>
                    <p className="lib-sub">
                      {plural(project.paper_count, "paper")} · {plural(project.note_count, "note")}
                      {visible.length !== inView.length ? ` · ${visible.length} shown` : ""}
                    </p>
                  </>
                ) : (
                  <>
                    <h2 className="lib-title">{sectionTitle(section, projects)}</h2>
                    <p className="lib-sub">
                      {visible.length === inView.length
                        ? plural(inView.length, "paper")
                        : `${plural(visible.length, "paper")} of ${inView.length}`}
                    </p>
                  </>
                )}
              </div>
              <div className="lib-head-tools">
                {project && (
                  <>
                    <Menu
                      label={
                        <>
                          Export bibliography <Icon name="chevron-down" />
                        </>
                      }
                      buttonClass="btn"
                      align="end"
                      items={[
                        {
                          label: "BibTeX (.bib)",
                          onSelect: () => void run(downloadBibliography(project.id, "bib")),
                        },
                        {
                          label: "Markdown (.md)",
                          onSelect: () => void run(downloadBibliography(project.id, "md")),
                        },
                      ]}
                    />
                    <Menu
                      label={
                        <>
                          Add papers <Icon name="chevron-down" />
                        </>
                      }
                      buttonClass="btn"
                      align="end"
                      items={addItems(project.id)}
                    />
                    <Menu
                      label={<Icon name="more" />}
                      title="Project actions"
                      buttonClass="lib-icon-btn"
                      align="end"
                      items={[
                        { label: "Rename…", onSelect: () => setModal({ kind: "project", project, then: [] }) },
                        {
                          label: "Delete project…",
                          danger: true,
                          onSelect: () => setModal({ kind: "remove-project", project }),
                        },
                      ]}
                    />
                  </>
                )}
                <Menu
                  label={
                    <>
                      Filter{filtering ? ` · ${filterCount(filters)}` : ""} <Icon name="chevron-down" />
                    </>
                  }
                  buttonClass="lib-tool"
                  align="end"
                  items={filterItems}
                />
                {groupable && ui.view === "grid" && (
                  <label className="lib-check">
                    <input
                      type="checkbox"
                      checked={ui.group}
                      onChange={(e) => setUi({ ...ui, group: e.target.checked })}
                    />
                    Group by project
                  </label>
                )}
              </div>
            </div>
          )}
          {chips.length > 0 && (
            <div className="lib-chips" aria-label="Active filters">
              {chips.map((chip) => (
                <button key={`chip:${chip.label}`} type="button" className="lib-chip" onClick={chip.clear}>
                  {chip.label}
                  <span className="lib-chip-x" aria-hidden="true">
                    <Icon name="close" />
                  </span>
                </button>
              ))}
            </div>
          )}
          {selection.length > 0 && (
            <div className="lib-select-bar" role="region" aria-label="Selected papers">
              <span>{plural(selection.length, "paper")} selected</span>
              <Menu
                label="Add to project…"
                buttonClass="pa pa-strong"
                items={[
                  ...projects.map((p) => ({
                    label: p.name,
                    onSelect: () =>
                      void run(
                        changeProjects(selection.map((book) => book.id), p.id),
                        `Filed ${plural(selection.length, "paper")} under ${p.name}.`,
                      ),
                  })),
                  ...(projects.length > 0 ? [MENU_GAP] : []),
                  { label: "New project…", onSelect: () => setModal({ kind: "project", then: selection.map((book) => book.id) }) },
                ]}
              />
              <Menu
                label="Tag…"
                buttonClass="pa"
                items={[
                  ...tags.map((tag) => {
                    const on = selection.every((book) => book.tags.includes(tag));
                    return {
                      label: tag,
                      checked: on,
                      keepOpen: true,
                      onSelect: () => void run(tagSelection(tag, !on)),
                    };
                  }),
                  ...(tags.length > 0 && firstSelected ? [MENU_GAP] : []),
                  {
                    label: "New tag…",
                    onSelect: () => firstSelected && setModal({ kind: "tag", book: firstSelected }),
                  },
                ]}
              />
              <button type="button" className="pa" onClick={() => setSelected(new Set())}>
                Clear
              </button>
            </div>
          )}
          {content}
        </main>
      </div>

      {flash && (
        <Toast key={flash.key} kind={flash.kind} ms={FLASH_MS[flash.kind]} onGone={() => setFlash(null)}>
          {flash.text}
        </Toast>
      )}

      {modal?.kind === "import-folder" && (
        <PathPicker
          mode="folder"
          title="Import a folder of PDFs"
          submitLabel="Import this folder"
          onSubmit={(path) => importAFolder(path, modal.into)}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.kind === "import-files" && (
        <PathPicker
          mode="files"
          title="Add PDFs to the library"
          submitLabel="Add selected"
          onSubmitMany={(paths) => addFiles(paths, modal.into)}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.kind === "relink" && (
        <PathPicker
          mode="file"
          title={`Relink “${displayTitle(modal.book.title)}”`}
          note="Pick where the file is now. Your notes and where you stopped reading stay."
          onSubmit={async (path) => {
            patchBook(await relinkBook(modal.book.id, path));
            notify("Relinked. Your notes and reading position are kept.");
          }}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.kind === "project" && (
        <ProjectDialog
          project={modal.project}
          onSaved={(saved) => void projectSaved(saved, modal.then)}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.kind === "tag" && <TagDialog book={modal.book} onSaved={patchBook} onClose={() => setModal(null)} />}
      {modal?.kind === "edit" && <EditDialog book={modal.book} onSaved={patchBook} onClose={() => setModal(null)} />}
      {modal?.kind === "remove" && (
        <Dialog
          title={`Remove “${displayTitle(modal.book.title)}” from the library?`}
          onClose={() => setModal(null)}
          foot={
            <DialogFoot
              onCancel={() => setModal(null)}
              onConfirm={async () => {
                await removeBook(modal.book.id);
                await load();
                notify(`Removed “${displayTitle(modal.book.title)}”. The file itself is untouched.`);
              }}
              confirm="Remove"
              confirmClass="btn btn-danger"
            />
          }
        >
          <p className="lib-dialog-note">The file itself is untouched, and its notes stay beside it on disk.</p>
        </Dialog>
      )}
      {modal?.kind === "remove-project" && (
        <Dialog
          title={`Delete “${modal.project.name}”?`}
          onClose={() => setModal(null)}
          foot={
            <DialogFoot
              onCancel={() => setModal(null)}
              onConfirm={() => void removeProject(modal.project)}
              confirm="Delete project"
              confirmClass="btn btn-danger"
            />
          }
        >
          <p className="lib-dialog-note">
            {plural(modal.project.paper_count, "paper")} stay in the library, under whatever else files them.
          </p>
        </Dialog>
      )}
      {modal?.kind === "clipboard" && (
        <ClipboardDialog
          onAdded={(added, problems) => {
            void load();
            notify(
              problems > 0
                ? `Added ${plural(added, "paper")}; the lines that could not be are still in the dialog.`
                : `Added ${plural(added, "paper")}.`,
            );
          }}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.kind === "pick-papers" && (
        <PickPapersDialog
          project={modal.project}
          books={list.filter((book) => !book.projects.some((p) => p.id === modal.project.id))}
          onDone={(n) => {
            void refreshProjects();
            void load();
            notify(`Added ${plural(n, "paper")} to ${modal.project.name}.`);
          }}
          onClose={() => setModal(null)}
        />
      )}
    </div>
  );
}
