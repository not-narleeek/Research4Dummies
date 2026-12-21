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
import Toast from "../Toast";
import Icon from "../Icon";

type Props = {
  onOpen: (book: Book) => void;
  /** Re-opens the book that was read last; absent when nothing has been read yet. */
  onBackToReading?: () => Promise<void>;
  onPickFile: () => void;
};

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** What an action came to; `key` makes a new message restart the toast's clock. */
type Flash = { text: string; kind: "notice" | "error"; key: number };

const FLASH_MS = { notice: 4000, error: 8000 };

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

/** The progress bar's share of books that were never opened, as a faint trace. */
const UNOPENED_SHARE = 0.04;

/** 0–1: how far the reader got. Null for a book never opened. */
function progress(book: Book): number | null {
  if (!book.last_read_at || !book.last_page) return null;
  return book.page_count > 0 ? Math.min(1, book.last_page / book.page_count) : 1;
}

/** Where the reader is, in the demo's words: `p. 2 of 37 · 5%`, `Not started`, `File not found`. */
function placeLine(book: Book): string {
  if (book.missing) return "File not found";
  const share = progress(book);
  if (share === null) return "Not started";
  return `p. ${book.last_page} of ${book.page_count} · ${Math.round(share * 100)}%`;
}

/** File names often carry underscores where the title has spaces. */
const displayTitle = (title: string) => title.replace(/_/g, " ");

export default function LibraryView({ onOpen, onBackToReading, onPickFile }: Props) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [flash, setFlash] = useState<Flash | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [importing, setImporting] = useState(false);
  const [picker, setPicker] = useState(false);
  const [coverStyle, setCoverStyleState] = useState<CoverStyle>("page1");

  useEffect(() => {
    fetchPreferences()
      .then(({ cover_style }) => setCoverStyleState(cover_style))
      .catch(() => {});
  }, []);

  const notify = (text: string, kind: Flash["kind"] = "notice") =>
    setFlash({ text, kind, key: Date.now() });
  const fail = (e: unknown) => notify(errorText(e), "error");

  const changeCoverStyle = (style: CoverStyle) => {
    setCoverStyleState(style);
    void setCoverStyle(style).catch(fail);
  };

  const load = useCallback(async () => {
    try {
      setBooks(await fetchBooks());
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // The list puts the book read last on top: that is the one being read.
  const readingBook = books?.find((b) => b.last_read_at);
  const readingNow = readingBook?.id;

  const back = async () => {
    try {
      await onBackToReading?.();
    } catch (e) {
      fail(e);
    }
  };

  const remove = async (book: Book) => {
    try {
      await removeBook(book.id);
      notify(`Removed "${displayTitle(book.title)}" from the library. The file itself is untouched.`);
      await load();
    } catch (e) {
      fail(e);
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
      notify(parts.join(" "));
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
          <label className="library-covers">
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
          <button
            className="btn btn-primary"
            onClick={() => void back()}
            disabled={!onBackToReading}
            title={readingBook ? `Resume ${readingBook.title}` : undefined}
          >
            Back to reading
          </button>
        </span>
      </header>
      <main className="library-main">
        {books === null && !loadFailed && <p className="library-empty">Loading…</p>}
        {books === null && loadFailed && (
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
      {flash && (
        <Toast key={flash.key} kind={flash.kind} ms={FLASH_MS[flash.kind]} onGone={() => setFlash(null)}>
          {flash.text}
        </Toast>
      )}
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
  const notes = book.notes_file ?? "No notes file";
  return (
    <li
      className={
        book.missing
          ? "book-card book-card-missing"
          : readingNow === book.id
            ? "book-card book-card-reading"
            : "book-card"
      }
    >
      <button
        className="book-open"
        onClick={onOpen}
        disabled={book.missing}
        title={book.missing ? `${book.path} (this file cannot be found)` : book.path}
      >
        <span className="book-cover">
          {coverFailed ? (
            <span className="book-cover-fallback" aria-hidden="true">
              {displayTitle(book.title)}
            </span>
          ) : (
            <img
              src={coverStyle === "art" ? `${book.cover_url}?style=art` : book.cover_url}
              alt=""
              loading="lazy"
              onError={() => setCoverFailed(true)}
            />
          )}
          {readingNow === book.id && <span className="book-flag">Reading now</span>}
          <span
            className="book-progress"
            aria-hidden="true"
            style={{
              width: `${Math.round((progress(book) ?? UNOPENED_SHARE) * 100)}%`,
            }}
          />
        </span>
        <span className="book-title" title={displayTitle(book.title)}>
          {displayTitle(book.title)}
        </span>
        {book.author && (
          <span className="book-author" title={book.author}>
            {book.author}
          </span>
        )}
        <span className="book-status">
          <span className="book-line">{placeLine(book)}</span>
          <span className="book-line">
            {book.last_read_at ? `Last read: ${timeAgo(book.last_read_at)}` : `Added ${timeAgo(book.added_at)}`}
          </span>
          <span className="book-line book-line-dim" title={notes}>
            {notes}
          </span>
        </span>
      </button>
      <button
        className="book-remove"
        onClick={onRemove}
        title="Remove from library"
        aria-label={`Remove ${displayTitle(book.title)} from the library`}
      >
        <Icon name="close" />
      </button>
    </li>
  );
}
