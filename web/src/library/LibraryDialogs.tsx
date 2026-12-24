// The catalog's dialogs: a project's name and colour, a tag, what the library says of
// a paper, the clipboard, and picking papers into a project. Each is the app's sheet.

import { useEffect, useState } from "react";
import {
  createProject,
  importClipboard,
  setBookProjects,
  setBookTags,
  updateBook,
  updateProject,
  type Book,
  type Project,
} from "../lib/api";
import { displayTitle, plural, PROJECT_COLORS } from "./libraryFilters";
import { Dialog, DialogFoot } from "./Primitives";
import PathPicker from "./PathPicker";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function ProjectDialog({
  project,
  onSaved,
  onClose,
}: {
  project?: Project;
  onSaved: (project: Project) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(project?.name ?? "");
  const [color, setColor] = useState<string>(project?.color ?? PROJECT_COLORS[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const saved = project
        ? await updateProject(project.id, { name: name.trim(), color })
        : await createProject(name.trim(), color);
      onSaved(saved);
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={project ? "Rename project" : "New project"}
      onClose={onClose}
      foot={
        <DialogFoot
          error={error}
          busy={busy}
          onCancel={onClose}
          onConfirm={() => void save()}
          confirmDisabled={!name.trim()}
          confirm={project ? "Save" : "Create project"}
        />
      }
    >
      <div className="lib-form">
        <label className="lib-field">
          <span className="lib-field-label">Name</span>
          <input
            className="field"
            data-first
            value={name}
            maxLength={120}
            spellCheck={false}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && name.trim()) void save();
            }}
          />
        </label>
        <div className="lib-field">
          <span className="lib-field-label">Colour</span>
          <div className="lib-swatches lib-swatches-open" role="radiogroup" aria-label="Project colour">
            {PROJECT_COLORS.map((c, i) => (
              <button
                key={c}
                type="button"
                role="radio"
                aria-checked={color === c}
                className="lib-swatch"
                style={{ background: c }}
                aria-label={`Colour ${i + 1} of ${PROJECT_COLORS.length}`}
                onClick={() => setColor(c)}
              />
            ))}
          </div>
        </div>
      </div>
    </Dialog>
  );
}

export function TagDialog({
  book,
  onSaved,
  onClose,
}: {
  book: Book;
  onSaved: (book: Book) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await setBookTags(book.id, [...book.tags, name.trim()]));
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={`Tag “${displayTitle(book.title)}”`}
      onClose={onClose}
      foot={
        <DialogFoot
          error={error}
          busy={busy}
          onCancel={onClose}
          onConfirm={() => void save()}
          confirmDisabled={!name.trim()}
          confirm="Add tag"
        />
      }
    >
      <div className="lib-form">
        <label className="lib-field">
          <span className="lib-field-label">Tag</span>
          <input
            className="field"
            data-first
            value={name}
            maxLength={40}
            spellCheck={false}
            placeholder="methods"
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && name.trim()) void save();
            }}
          />
        </label>
      </div>
    </Dialog>
  );
}

export function EditDialog({
  book,
  onSaved,
  onClose,
}: {
  book: Book;
  onSaved: (book: Book) => void;
  onClose: () => void;
}) {
  const [title, setTitle] = useState(displayTitle(book.title));
  const [author, setAuthor] = useState(book.author);
  const [year, setYear] = useState(book.year ? String(book.year) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    const said = year.trim();
    const saidYear = said === "" ? null : Number(said);
    if (saidYear !== null && (!Number.isInteger(saidYear) || saidYear < 1000 || saidYear > 2100)) {
      setError("The year is a whole number between 1000 and 2100.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onSaved(await updateBook(book.id, { title: title.trim(), author: author.trim(), year: saidYear }));
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title="Edit this paper"
      onClose={onClose}
      foot={
        <DialogFoot
          error={error}
          busy={busy}
          onCancel={onClose}
          onConfirm={() => void save()}
          confirmDisabled={!title.trim()}
          confirm="Save"
        />
      }
    >
      <div className="lib-form">
        <label className="lib-field">
          <span className="lib-field-label">Title</span>
          <input className="field" data-first value={title} maxLength={400} spellCheck={false} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="lib-field">
          <span className="lib-field-label">Authors</span>
          <input className="field" value={author} maxLength={600} spellCheck={false} onChange={(e) => setAuthor(e.target.value)} />
        </label>
        <label className="lib-field lib-field-narrow">
          <span className="lib-field-label">Year</span>
          <input
            className="field"
            type="number"
            inputMode="numeric"
            min={1000}
            max={2100}
            placeholder="—"
            value={year}
            onChange={(e) => setYear(e.target.value)}
          />
        </label>
      </div>
    </Dialog>
  );
}

const DOWNLOADS_KEY = "r4d.library.downloads";
// a line that cannot be added from this computer's disks alone: it needs downloading
const LINK_LINE = /(?:^https?:\/\/)|(?:^\d{4}\.\d{4,5}(?:v\d+)?$)|(?:^www\.)|(?:arxiv\.org)/i;

export function ClipboardDialog({
  onAdded,
  onClose,
}: {
  /** What came in, and how many lines could not. */
  onAdded: (added: number, problems: number) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [dir, setDir] = useState(() => {
    try {
      return localStorage.getItem(DOWNLOADS_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<{ entry: string; reason: string }[]>([]);

  // the clipboard's own text as a starting point, when the browser lets the page read it
  useEffect(() => {
    navigator.clipboard
      ?.readText()
      .then((clip) => setText((now) => now || clip))
      .catch(() => undefined);
  }, []);

  const needsDir = text.split("\n").some((line) => LINK_LINE.test(line.trim()));
  const close = () => {
    if (!picking) onClose(); // a folder picker is open over this dialog: it leaves first
  };

  const add = async () => {
    setError(null);
    if (!text.trim()) {
      setError("Nothing to add: the field is empty.");
      return;
    }
    if (needsDir && !dir.trim()) {
      setError("Pick a folder for the downloads first.");
      return;
    }
    setBusy(true);
    try {
      const where = dir.trim() || undefined;
      const result = await importClipboard(text, where);
      if (where) {
        try {
          localStorage.setItem(DOWNLOADS_KEY, where);
        } catch {
          // private mode: the folder is asked for again next time
        }
      }
      if (result.errors.length > 0) {
        // what came in leaves the list; the lines that did not stay, each with its reason under
        const lines = text.split("\n");
        setText(
          lines
            .filter((_, i) => result.errors.some((p) => p.line === i + 1))
            .join("\n"),
        );
        setProblems(result.errors.map((p) => ({ entry: lines[p.line - 1].trim(), reason: p.reason })));
        if (result.added.length > 0) onAdded(result.added.length, result.errors.length);
      } else {
        onAdded(result.added.length, 0);
        onClose();
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      wide
      title="New from clipboard"
      onClose={close}
      foot={
        <DialogFoot
          error={error}
          busy={busy}
          onCancel={close}
          onConfirm={() => void add()}
          confirmDisabled={!text.trim()}
          confirm="Add papers"
        />
      }
    >
      <div className="lib-form">
        <p className="lib-dialog-note">
          One entry to a line: a PDF's path on this computer, a folder of them, an arXiv id
          (<code>1512.00123</code>), or a link to a PDF. Links are downloaded into the folder below.
        </p>
        <label className="lib-field">
          <span className="lib-field-label">From the clipboard</span>
          <textarea
            className="field lib-textarea"
            data-first
            value={text}
            rows={6}
            spellCheck={false}
            placeholder={"/home/you/papers/turing.pdf\n1512.00123"}
            onChange={(e) => {
              setText(e.target.value);
              setProblems([]);
            }}
          />
        </label>
        <label className="lib-field">
          <span className="lib-field-label">Save downloads to {needsDir ? "(needed)" : "(optional)"}</span>
          <span className="lib-field-row">
            <input
              className="field"
              value={dir}
              spellCheck={false}
              placeholder="/home/you/papers"
              onChange={(e) => setDir(e.target.value)}
            />
            <button type="button" className="btn" onClick={() => setPicking(true)}>
              Choose…
            </button>
          </span>
        </label>
        {problems.length > 0 && (
          <pre className="lib-dialog-errors" role="alert">
            {problems.map((p) => `${p.entry} — ${p.reason}`).join("\n")}
          </pre>
        )}
      </div>
      {picking && (
        <PathPicker
          mode="folder"
          title="Folder for downloads"
          submitLabel="Use this folder"
          onSubmit={async (path) => setDir(path)}
          onClose={() => setPicking(false)}
        />
      )}
    </Dialog>
  );
}

export function PickPapersDialog({
  project,
  books,
  onDone,
  onClose,
}: {
  project: Project;
  /** The library's papers not yet in this project. */
  books: Book[];
  onDone: (added: number) => void;
  onClose: () => void;
}) {
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (id: string) =>
    setPicked((all) => {
      const next = new Set(all);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const add = async () => {
    setBusy(true);
    setError(null);
    try {
      for (const book of books) {
        if (!picked.has(book.id)) continue;
        await setBookProjects(book.id, [...book.projects.map((p) => p.id), project.id]);
      }
      onDone(picked.size);
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      wide
      title={`Add papers to ${project.name}`}
      onClose={onClose}
      foot={
        <DialogFoot
          error={error}
          busy={busy}
          onCancel={onClose}
          onConfirm={() => void add()}
          confirmDisabled={picked.size === 0}
          confirm={picked.size === 0 ? "Add papers" : `Add ${plural(picked.size, "paper")}`}
        />
      }
    >
      {books.length === 0 ? (
        <p className="lib-dialog-note">Every paper in the library is in this project already.</p>
      ) : (
        <div className="lib-pick-list">
          {books.map((book) => (
            <label key={book.id} className="lib-pick-row">
              <input type="checkbox" checked={picked.has(book.id)} onChange={() => toggle(book.id)} />
              <span className="lib-pick-name">{displayTitle(book.title)}</span>
              <span className="lib-pick-sub">{book.author}</span>
            </label>
          ))}
        </div>
      )}
    </Dialog>
  );
}
