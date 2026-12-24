// One paper on the shelf: its cover on a mat, and under it what is worth knowing.
// The mat is quiet until the pointer rests on the card; then the border comes up a
// step and the card's ways show.

import { useState, type DragEvent } from "react";
import type { Book, CoverStyle, Project } from "../lib/api";
import {
  byline,
  displayTitle,
  place,
  progress,
  statusOf,
  timeAgo,
  titledByFile,
} from "./libraryFilters";
import PaperActions, { type Acts } from "./PaperActions";

type Props = {
  book: Book;
  coverStyle: CoverStyle;
  projects: Project[];
  tags: string[];
  acts: Acts;
  selected: boolean;
  /** Some paper is selected: every card shows its box, so one can be joined. */
  selecting: boolean;
  onToggleSelect: (book: Book) => void;
  onDragStart: (e: DragEvent<HTMLElement>, book: Book) => void;
};

function Cover({ book, coverStyle, title }: { book: Book; coverStyle: CoverStyle; title: string }) {
  const [failed, setFailed] = useState(false);
  if (failed || book.missing) {
    // a missing paper shows its file's name where its cover would be
    return (
      <span className="card-placeholder" aria-hidden="true">
        <span>{book.missing ? (book.path.split(/[\\/]/).pop() ?? "—") : title}</span>
      </span>
    );
  }
  return (
    <img
      className="card-page"
      src={coverStyle === "art" ? `${book.cover_url}?style=art` : book.cover_url}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

export default function PaperCard({
  book,
  coverStyle,
  projects,
  tags,
  acts,
  selected,
  selecting,
  onToggleSelect,
  onDragStart,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const title = displayTitle(book.title);
  const untitled = titledByFile(book);
  const share = progress(book);
  const where = place(book);

  const saveTitle = () => {
    const next = draft.trim();
    setEditing(false);
    if (!next || next === title) return;
    void acts.rename(book, next).catch(() => undefined); // the app reports what went wrong
  };

  // the meta row carries signals only: never "Not started", never "Added 2 days ago"
  const meta = [];
  if (book.missing) {
    const read = book.last_read_at
      ? `Last read ${timeAgo(book.last_read_at)}${book.last_page ? ` · p. ${book.last_page} of ${book.page_count}` : ""}`
      : "Never opened";
    meta.push(<span key="read">{read}</span>);
  } else {
    if (statusOf(book) === "reading_now") {
      meta.push(
        <span key="reading" className="card-reading">
          Reading now
        </span>,
      );
    }
    if (where) meta.push(<span key="place">{where}</span>);
  }
  if (book.note_count > 0) {
    meta.push(<span key="notes">{book.note_count === 1 ? "1 note" : `${book.note_count} notes`}</span>);
  }
  if (book.pinned) meta.push(<span key="pinned">Pinned</span>);

  return (
    <li
      className="card"
      data-missing={book.missing || undefined}
      data-selected={selected || undefined}
      data-untitled={untitled || undefined}
      draggable
      onDragStart={(e) => onDragStart(e, book)}
    >
      <div className="card-mat">
        <button
          type="button"
          className="card-open"
          disabled={book.missing}
          onClick={(e) => (e.ctrlKey || e.metaKey ? onToggleSelect(book) : acts.open(book))}
          aria-label={book.missing ? `${title}, missing file` : `Open ${title}`}
          title={book.missing ? book.path : title}
        >
          {/* a new cover per style, so one that failed to load is retried in the other */}
          <Cover key={coverStyle} book={book} coverStyle={coverStyle} title={title} />
        </button>
        <span className="card-select" data-show={selecting || undefined}>
          <input
            type="checkbox"
            aria-label={`Select ${title}`}
            checked={selected}
            onChange={() => onToggleSelect(book)}
          />
        </span>
        {book.missing && <span className="card-badge">Missing file</span>}
        {share !== null && !book.missing && (
          <>
            <span className="card-track" aria-hidden="true" />
            <span
              className="card-progress"
              aria-hidden="true"
              style={{ width: `${Math.max(4, Math.round(share * 100))}%` }}
            />
          </>
        )}
        {book.projects.length > 0 && (
          <span className="card-dots" title={book.projects.map((p) => p.name).join(", ")}>
            {book.projects.slice(0, 3).map((p) => (
              <i key={p.id} style={{ background: p.color }} />
            ))}
            {book.projects.length > 3 && <span className="card-more">+{book.projects.length - 3}</span>}
          </span>
        )}
      </div>
      {editing ? (
        <input
          className="card-title-input"
          value={draft}
          autoFocus
          aria-label="Title"
          onChange={(e) => setDraft(e.target.value)}
          onBlur={saveTitle}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              saveTitle();
            } else if (e.key === "Escape") {
              setEditing(false);
            }
          }}
        />
      ) : (
        <h3 className="card-title" title={title} onDoubleClick={() => { setDraft(title); setEditing(true); }}>
          {title}
        </h3>
      )}
      {(book.author || book.year) && <p className="card-byline">{byline(book)}</p>}
      {book.missing && <p className="card-issue">Missing source file</p>}
      {book.missing && (
        <p className="card-path" title={book.path}>
          {book.path}
        </p>
      )}
      {meta.length > 0 && <p className="card-meta">{meta}</p>}
      <PaperActions book={book} projects={projects} tags={tags} acts={acts} />
    </li>
  );
}
