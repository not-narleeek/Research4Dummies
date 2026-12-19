import { useCallback, useEffect, useState } from "react";
import {
  fetchBooks,
  fetchPreferences,
  importFolder,
  removeBook,
  setCoverStyle,
  type Book,
  type CoverStyle,
} from "../lib/api";
import PathPicker from "./PathPicker";

type Props = {
  onOpen: (book: Book) => void;
  /** Re-opens the book that was read last; absent when nothing has been read yet. */
  onBackToReading?: () => Promise<void>;
  onPickFile: () => void;
};

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** "just now", "3 min ago", "2 h ago", "5 days ago", or a date beyond that. */
function timeAgo(iso: string, now: number = Date.now()): string {
  const seconds = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : days < 7 ? `${days} days ago` : iso.slice(0, 10);
}

const notes = (book: Book) => (book.notes_file ? `Notes: ${book.notes_file}` : "No notes file");

/**
 * One line under the title, in the demo's shape:
 * `p. 2 of 37 · 5% · Reading now · Last read: just now · Notes: <title>.notes.md`
 * `Not started · Added 13 min ago · No notes file`
 */
function statusLine(book: Book, readingNow: string | undefined): string {
  if (book.missing) {
    const when = book.last_read_at
      ? `Last read: ${timeAgo(book.last_read_at)}`
      : `Added ${timeAgo(book.added_at)}`;
    return `File not found · ${when}`;
  }
  if (!book.last_read_at || !book.last_page) {
    return `Not started · Added ${timeAgo(book.added_at)} · ${notes(book)}`;
  }
  const percent = Math.round((book.last_page / book.page_count) * 100);
  const now = readingNow === book.id ? "Reading now · " : "";
  return `p. ${book.last_page} of ${book.page_count} · ${percent}% · ${now}Last read: ${timeAgo(book.last_read_at)} · ${notes(book)}`;
}

export default function LibraryView({ onOpen, onBackToReading, onPickFile }: Props) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [picker, setPicker] = useState(false);
  const [coverStyle, setCoverStyleState] = useState<CoverStyle>("page1");

  useEffect(() => {
    fetchPreferences()
      .then(({ cover_style }) => setCoverStyleState(cover_style))
      .catch(() => {});
  }, []);

  const changeCoverStyle = (style: CoverStyle) => {
    setCoverStyleState(style);
    void setCoverStyle(style).catch((e: unknown) => setError(errorText(e)));
  };

  const load = useCallback(async () => {
    try {
      setBooks(await fetchBooks());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // The list puts the book read last on top: that is the one being read.
  const readingNow = books?.find((b) => b.last_read_at)?.id;

  const back = async () => {
    try {
      await onBackToReading?.();
    } catch (e) {
      setError(errorText(e));
    }
  };

  const remove = async (book: Book) => {
    try {
      await removeBook(book.id);
      setNotice(`Removed "${book.title}" from the library. The file itself is untouched.`);
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  };

  const submitFolder = async (path: string) => {
    setImporting(true);
    try {
      const { added, unreadable } = await importFolder(path);
      const count = added.length;
      const parts = [
        count
          ? `Added ${count} book${count === 1 ? "" : "s"}.`
          : "Nothing new: every PDF in that folder is already in the library.",
      ];
      if (unreadable.length) {
        const is = unreadable.length === 1 ? "is" : "are";
        parts.push(`Skipped ${unreadable.length} that ${is} not readable PDFs: ${unreadable.join(", ")}.`);
      }
      setNotice(parts.join(" "));
      await load();
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="library">
      <header className="library-bar">
        <h1 className="library-heading">
          Library
          {books && (
            <span className="library-count">
              {" "}
              · {books.length} {books.length === 1 ? "book" : "books"}
            </span>
          )}
        </h1>
        <span className="library-tools">
          <label className="library-covers mono">
            Covers:{" "}
            <select
              className="library-cover-select"
              value={coverStyle}
              onChange={(e) => changeCoverStyle(e.target.value as CoverStyle)}
              aria-label="Cover style"
            >
              <option value="page1">page 1</option>
              <option value="art">art</option>
            </select>
          </label>
          <button className="btn" onClick={() => setPicker(true)} disabled={importing}>
            {importing ? "Importing…" : "Import folder…"}
          </button>
          <button className="btn" onClick={onPickFile}>
            Open…
          </button>
          <button className="btn" onClick={() => void back()} disabled={!onBackToReading}>
            Back to reading
          </button>
        </span>
      </header>
      {notice && (
        <p className="library-message library-notice" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="library-message library-error" role="alert">
          {error}
        </p>
      )}
      <main className="library-main">
        {books === null && !error && <p className="library-empty">Loading…</p>}
        {books === null && error && (
          <p className="library-empty">
            The library could not be loaded. The app server has to be running on
            localhost:8110.
          </p>
        )}
        {books && books.length === 0 && (
          <div className="library-empty">
            <p className="library-empty-title">Your library is empty.</p>
            <p>
              Import a folder of PDFs, or open a single file. Nothing is copied: the
              library remembers where each file is and how far you have read.
            </p>
          </div>
        )}
        {books && books.length > 0 && (
          <ul className="book-grid">
            {books.map((book) => (
              <BookCard
                // a new card per cover style, so a cover that failed to load in one is retried in the other
                key={`${book.id}:${coverStyle}`}
                book={book}
                coverStyle={coverStyle}
                readingNow={readingNow}
                onOpen={() => onOpen(book)}
                onRemove={() => void remove(book)}
              />
            ))}
          </ul>
        )}
      </main>
      {picker && (
        <PathPicker
          mode="folder"
          title="Import a folder of PDFs"
          submitLabel="Import this folder"
          onSubmit={submitFolder}
          onClose={() => setPicker(false)}
        />
      )}
    </div>
  );
}

function BookCard({
  book,
  coverStyle,
  readingNow,
  onOpen,
  onRemove,
}: {
  book: Book;
  coverStyle: CoverStyle;
  readingNow: string | undefined;
  onOpen: () => void;
  onRemove: () => void;
}) {
  const [coverFailed, setCoverFailed] = useState(false);
  return (
    <li className={book.missing ? "book-card book-card-missing" : "book-card"}>
      <button
        className="book-open"
        onClick={onOpen}
        disabled={book.missing}
        title={book.missing ? `${book.path} (this file cannot be found)` : book.path}
      >
        <span className="book-cover">
          {coverFailed ? (
            <span className="book-cover-fallback" aria-hidden="true">
              {book.title}
            </span>
          ) : (
            <img
              src={coverStyle === "art" ? `${book.cover_url}?style=art` : book.cover_url}
              alt=""
              loading="lazy"
              onError={() => setCoverFailed(true)}
            />
          )}
        </span>
        <span className="book-title">{book.title}</span>
        {book.author && <span className="book-author">{book.author}</span>}
        <span className="book-status">{statusLine(book, readingNow)}</span>
      </button>
      <button
        className="book-remove"
        onClick={onRemove}
        title="Remove from library"
        aria-label={`Remove ${book.title} from the library`}
      >
        ✕
      </button>
    </li>
  );
}
