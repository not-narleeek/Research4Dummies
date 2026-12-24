// The catalog as a dense table: what a paper is, in columns, for scanning and for
// cleaning up what the files say about themselves. Headers sort; a row's ways show
// when the pointer rests on it.

import type { DragEvent } from "react";
import Icon from "../Icon";
import type { Book, Project } from "../lib/api";
import {
  displayTitle,
  place,
  STATUS_LABEL,
  statusOf,
  timeAgo,
  type Sort,
  type SortKey,
} from "./libraryFilters";
import PaperActions, { type Acts } from "./PaperActions";

type Props = {
  books: Book[];
  projects: Project[];
  tags: string[];
  acts: Acts;
  sort: Sort;
  onSort: (key: SortKey) => void;
  selected: Set<string>;
  onToggleSelect: (book: Book) => void;
  onSelectMany: (books: Book[], on: boolean) => void;
  onDragStart: (e: DragEvent<HTMLElement>, book: Book) => void;
};

const COLUMNS: { key: SortKey | null; label: string; className?: string }[] = [
  { key: "title", label: "Title", className: "lt-title" },
  { key: "author", label: "Authors", className: "lt-authors" },
  { key: "year", label: "Year", className: "lt-year" },
  { key: null, label: "Projects" },
  { key: null, label: "Status", className: "lt-status" },
  { key: "notes", label: "Notes", className: "lt-num" },
  { key: "recent", label: "Last read", className: "lt-read" },
];

export default function PaperList({
  books,
  projects,
  tags,
  acts,
  sort,
  onSort,
  selected,
  onToggleSelect,
  onSelectMany,
  onDragStart,
}: Props) {
  const all = books.length > 0 && books.every((book) => selected.has(book.id));

  return (
    <div className="lib-table-wrap">
      <table className="lib-table">
        <thead>
          <tr>
            <th scope="col" className="lt-check">
              <input
                type="checkbox"
                aria-label={all ? "Select none" : "Select all in this view"}
                checked={all}
                onChange={(e) => onSelectMany(books, e.target.checked)}
              />
            </th>
            {COLUMNS.map((col) => {
              const key = col.key;
              return (
                <th
                  key={col.label}
                  scope="col"
                  className={col.className}
                  aria-sort={key !== null && key === sort.key ? (sort.desc ? "descending" : "ascending") : undefined}
                >
                  {key === null ? (
                    col.label
                  ) : (
                    <button type="button" className="lt-sort" onClick={() => onSort(key)}>
                      {col.label}
                      {key === sort.key && <Icon name={sort.desc ? "chevron-down" : "arrow-up"} />}
                    </button>
                  )}
                </th>
              );
            })}
            <th scope="col" className="lt-actions">
              <span className="lib-vh">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {books.map((book) => {
            const status = statusOf(book);
            const where = place(book);
            const reading = status === "reading_now" || status === "reading";
            return (
              <tr
                key={book.id}
                className="lt-row"
                draggable
                onDragStart={(e) => onDragStart(e, book)}
                data-selected={selected.has(book.id) || undefined}
                data-missing={book.missing || undefined}
              >
                <td className="lt-check">
                  <input
                    type="checkbox"
                    aria-label={`Select ${displayTitle(book.title)}`}
                    checked={selected.has(book.id)}
                    onChange={() => onToggleSelect(book)}
                  />
                </td>
                <td className="lt-title">
                  <button
                    type="button"
                    className="lt-open"
                    disabled={book.missing}
                    onClick={() => acts.open(book)}
                    title={displayTitle(book.title)}
                  >
                    {displayTitle(book.title)}
                  </button>
                  {book.pinned && <span className="lt-pin">Pinned</span>}
                </td>
                <td className="lt-authors">
                  <span className="lt-clip" title={book.author}>
                    {book.author || "—"}
                  </span>
                </td>
                <td className="lt-year">{book.year ?? "—"}</td>
                <td className="lt-projects">
                  {book.projects.length === 0 ? (
                    <span className="lt-inbox">Inbox</span>
                  ) : (
                    <span className="lt-clip" title={book.projects.map((p) => p.name).join(", ")}>
                      <span className="lt-dots">
                        {book.projects.slice(0, 3).map((p) => (
                          <i key={p.id} style={{ background: p.color }} />
                        ))}
                      </span>
                      {book.projects.map((p) => p.name).join(", ")}
                    </span>
                  )}
                </td>
                <td className="lt-status">
                  <span className={`lt-state lt-state-${status}`}>{STATUS_LABEL[status]}</span>
                  {reading && where ? <span className="lt-place"> · {where.replace(" of ", "/").split(" · ")[0]}</span> : null}
                </td>
                <td className="lt-num">{book.note_count > 0 ? book.note_count : ""}</td>
                <td className="lt-read">{book.last_read_at ? timeAgo(book.last_read_at) : "—"}</td>
                <td className="lt-actions">
                  <PaperActions book={book} projects={projects} tags={tags} acts={acts} />
                </td>
              </tr>
            );
          })}
          {books.length === 0 && (
            <tr>
              <td className="lt-none" colSpan={9}>
                Nothing here.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
