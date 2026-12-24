import { useCallback, useEffect, useRef, useState } from "react";
import { listFolder, type FolderListing } from "../lib/api";
import Icon from "../Icon";

type Props = {
  /** "folder": navigate, then confirm the folder shown. "file": click a PDF to pick it.
   * "files": tick any number of PDFs, then confirm. */
  mode: "folder" | "file" | "files";
  title: string;
  /** Folder mode only: the confirm button's label. */
  submitLabel?: string;
  /** A line under the title: what the pick is for. */
  note?: string;
  /** Resolves once the pick is handled (the dialog then closes); rejects to stay open.
   * Files mode takes `onSubmitMany` instead. */
  onSubmit?: (path: string) => Promise<void>;
  /** Files mode: the ticked PDFs, once; resolves to close, rejects to stay open. */
  onSubmitMany?: (paths: string[]) => Promise<void>;
  onClose: () => void;
};

export default function PathPicker({ mode, title, submitLabel, note, onSubmit, onSubmitMany, onClose }: Props) {
  const [listing, setListing] = useState<FolderListing | null>(null);
  const [pathDraft, setPathDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  // Listings can arrive out of order when the reader clicks quickly: only the latest counts.
  const latest = useRef(0);

  const show = useCallback(
    async (path?: string) => {
      const request = ++latest.current;
      try {
        const next = await listFolder(path);
        if (request !== latest.current) return;
        setListing(next);
        setPathDraft(next.path);
        setError(null);
      } catch (e) {
        if (request === latest.current) setError(e instanceof Error ? e.message : String(e));
      }
    },
    [],
  );

  useEffect(() => {
    void show();
    inputRef.current?.focus();
  }, [show]);

  // Esc cancels, as everywhere else in the app.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const submit = async (path: string) => {
    if (!onSubmit) return;
    setBusy(true);
    try {
      await onSubmit(path);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const submitMany = async () => {
    if (!onSubmitMany || picked.length === 0) return;
    setBusy(true);
    try {
      await onSubmitMany(picked);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const togglePick = (path: string) =>
    setPicked((all) => (all.includes(path) ? all.filter((p) => p !== path) : [...all, path]));

  const folders = listing?.entries.filter((entry) => entry.kind === "dir") ?? [];
  const pdfs = listing?.entries.filter((entry) => entry.kind === "pdf") ?? [];
  const parent = listing?.parent ?? null;

  return (
    <div className="dialog-backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="picker-title">
        <h2 id="picker-title" className="dialog-title">
          {title}
        </h2>
        {note && <p className="lib-dialog-note">{note}</p>}
        <form
          className="picker-path"
          onSubmit={(e) => {
            e.preventDefault();
            void show(pathDraft);
          }}
        >
          <label htmlFor="picker-path">Path</label>
          <input
            id="picker-path"
            ref={inputRef}
            className="field"
            value={pathDraft}
            onChange={(e) => setPathDraft(e.target.value)}
            spellCheck={false}
            autoComplete="off"
          />
        </form>
        <div className="picker-list">
          {parent !== null && (
            <button
              type="button"
              className="picker-entry"
              onClick={() => void show(parent)}
              disabled={busy}
              title={parent}
            >
              <Icon name="arrow-up" /> Up one level
            </button>
          )}
          {folders.map((entry) => (
            <button
              type="button"
              key={entry.path}
              className="picker-entry"
              onClick={() => void show(entry.path)}
              disabled={busy}
              title={entry.path}
            >
              <span className="picker-mark" aria-hidden="true">
                <Icon name="caret-right" />
              </span>{" "}
              {entry.name}
            </button>
          ))}
          {(mode === "file" || mode === "files") &&
            pdfs.map((entry) => (
              <button
                type="button"
                key={entry.path}
                className="picker-entry picker-entry-file"
                onClick={() => (mode === "files" ? togglePick(entry.path) : void submit(entry.path))}
                disabled={busy}
                title={entry.path}
              >
                {mode === "files" && (
                  <span className="picker-mark" aria-hidden="true">
                    {picked.includes(entry.path) ? <Icon name="check" /> : null}
                  </span>
                )}
                {entry.name}
              </button>
            ))}
          {listing && folders.length + pdfs.length === 0 && (
            <p className="picker-hint">This folder is empty.</p>
          )}
        </div>
        <div className="dialog-actions">
          {/* the left slot always fills the row, so an error moves no button */}
          {error ? (
            <span className="picker-hint picker-dialog-error" role="alert">
              {error}
            </span>
          ) : mode === "files" ? (
            <span className="picker-hint">{picked.length} selected</span>
          ) : mode === "folder" && listing ? (
            <span className="picker-hint">
              {pdfs.length} PDF{pdfs.length === 1 ? "" : "s"} directly in this folder
            </span>
          ) : (
            <span className="picker-hint" />
          )}
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          {mode === "files" && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void submitMany()}
              disabled={busy || picked.length === 0}
            >
              {busy ? "Working…" : submitLabel ?? "Add selected"}
            </button>
          )}
          {mode === "folder" && (
            <button
              type="button"
              className="btn btn-primary"
              // the field's path is what gets imported: if it was typed over, go there first
              onClick={() =>
                listing && pathDraft.trim() === listing.path
                  ? void submit(listing.path)
                  : void show(pathDraft)
              }
              disabled={busy || !listing}
            >
              {busy ? "Working…" : submitLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
