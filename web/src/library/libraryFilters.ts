// The library's logic with no screen in it: what state a paper is in, which papers a
// view holds and in what order, and the few words the catalog says over and over.

import type { Book, Project, ProjectRef } from "../lib/api";

/** The dots a project's name stands under; the server holds the same eight. */
export const PROJECT_COLORS = [
  "#e8b04a",
  "#d97757",
  "#8fbf8f",
  "#7fa6c9",
  "#b48ead",
  "#cdb98a",
  "#6fb3b0",
  "#9aa3ad",
] as const;

export type SortKey = "recent" | "added" | "title" | "author" | "year" | "notes";

/** The orderings the bar offers; a column header may ask for the last two as well. */
export const SORTS: { key: SortKey; label: string }[] = [
  { key: "recent", label: "Recently read" },
  { key: "added", label: "Recently added" },
  { key: "title", label: "Title" },
  { key: "author", label: "Author" },
  { key: "year", label: "Year" },
  { key: "notes", label: "Notes" },
];

export type Sort = { key: SortKey; desc: boolean };

/** How each ordering is read the first time it is asked for. */
export const DESC_FIRST: Record<SortKey, boolean> = {
  recent: true,
  added: true,
  title: false,
  author: false,
  year: true,
  notes: true,
};

export const isSortKey = (value: unknown): value is SortKey =>
  typeof value === "string" && value in DESC_FIRST;

/** Clicking the column already sorted by reverses it; another column starts its own way. */
export const nextSort = (sort: Sort, key: SortKey): Sort =>
  sort.key === key ? { key, desc: !sort.desc } : { key, desc: DESC_FIRST[key] };

export const sortLabel = (sort: Sort): string =>
  SORTS.find((s) => s.key === sort.key)?.label ?? "Title";

/** What a paper is to the reader, in the words the catalog tells them apart. */
export type Status = "missing" | "reading_now" | "reading" | "done" | "unread";

export const STATUSES: { key: Status; label: string }[] = [
  { key: "reading_now", label: "Reading now" },
  { key: "reading", label: "In progress" },
  { key: "unread", label: "Not started" },
  { key: "done", label: "Finished" },
];

export const STATUS_LABEL: Record<Status, string> = {
  missing: "Missing file",
  reading_now: "Reading now",
  reading: "In progress",
  done: "Finished",
  unread: "Not started",
};

/** As long as the server counts one reading session: a pause under this is still reading. */
export const SESSION_GAP_MS = 30 * 60 * 1000;

export function statusOf(book: Book, now: number = Date.now()): Status {
  if (book.missing) return "missing";
  if (!book.last_read_at || !book.last_page) return "unread";
  const read = Date.parse(book.last_read_at);
  if (now >= read && now - read < SESSION_GAP_MS) return "reading_now";
  return book.page_count > 0 && book.last_page >= book.page_count ? "done" : "reading";
}

/** 0–1: how far the reader got; null for a paper never opened. */
export function progress(book: Book): number | null {
  if (!book.last_read_at || !book.last_page) return null;
  return book.page_count > 0 ? Math.min(1, book.last_page / book.page_count) : 1;
}

/** Where the reader is: `p. 4 of 37 · 11%`; null for a paper never opened. */
export function place(book: Book): string | null {
  const share = progress(book);
  return share === null ? null : `p. ${book.last_page} of ${book.page_count} · ${Math.round(share * 100)}%`;
}

/** The paper to continue: the one read most recently that is still on disk (the list
 * the server sends is most-recently-read first). */
export const continueTarget = (books: Book[]): Book | undefined =>
  books.find((book) => book.last_read_at && !book.missing);

/** A view of the catalog: a smart view, a project, or a tag. */
export type Section =
  | { kind: "all" | "inbox" | "reading" | "notes" | "attention" }
  | { kind: "project"; id: string }
  | { kind: "tag"; name: string };

export function inSection(book: Book, section: Section): boolean {
  switch (section.kind) {
    case "all":
      return true;
    case "inbox":
      return book.projects.length === 0;
    case "reading": {
      const state = statusOf(book);
      return state === "reading_now" || state === "reading";
    }
    case "notes":
      return book.note_count > 0;
    case "attention":
      return book.missing;
    case "project":
      return book.projects.some((p) => p.id === section.id);
    case "tag":
      return book.tags.includes(section.name);
  }
}

export function sectionTitle(section: Section, projects: Project[]): string {
  switch (section.kind) {
    case "all":
      return "All papers";
    case "inbox":
      return "Inbox";
    case "reading":
      return "Reading now";
    case "notes":
      return "Has notes";
    case "attention":
      return "Needs attention";
    case "project":
      return projects.find((p) => p.id === section.id)?.name ?? "Project";
    case "tag":
      return section.name;
  }
}

/** Counts for the rail's smart views. */
export function sectionCounts(
  books: Book[],
): Record<"all" | "inbox" | "reading" | "notes" | "attention", number> {
  const counts = { all: books.length, inbox: 0, reading: 0, notes: 0, attention: 0 };
  for (const book of books) {
    if (book.projects.length === 0) counts.inbox++;
    if (inSection(book, { kind: "reading" })) counts.reading++;
    if (book.note_count > 0) counts.notes++;
    if (book.missing) counts.attention++;
  }
  return counts;
}

/** Refinements a view can carry, shown as removable chips once set. */
export type Filters = { status: Status[]; project: string | null; missing: boolean | null };
export const NO_FILTERS: Filters = { status: [], project: null, missing: null };

export const filterCount = (f: Filters): number =>
  f.status.length + (f.project !== null ? 1 : 0) + (f.missing !== null ? 1 : 0);

export function passes(book: Book, f: Filters): boolean {
  if (f.status.length > 0 && !f.status.includes(statusOf(book))) return false;
  if (
    f.project === "inbox" ? book.projects.length > 0
    : f.project !== null && !book.projects.some((p) => p.id === f.project)
  ) {
    return false;
  }
  if (f.missing !== null && book.missing !== f.missing) return false;
  return true;
}

/** Whether a paper's own words hold every word of the query: title, authors, tags,
 * projects. What is written in its notes arrives separately (see `noteHits`). */
export function matchesQuery(book: Book, query: string): boolean {
  const haystack = [
    book.title,
    book.author,
    book.tags.join(" "),
    book.projects.map((p) => p.name).join(" "),
  ]
    .join("\n")
    .toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .every((word) => word === "" || haystack.includes(word));
}

/** File names often carry underscores where the title has spaces. */
export const displayTitle = (title: string) => title.replace(/_/g, " ");

/** A paper titled only by its file: the file said nothing about itself. */
export const titledByFile = (book: Book): boolean => {
  const name = book.path.split(/[\\/]/).pop() ?? "";
  return displayTitle(book.title) === name.replace(/\.pdf$/i, "").replace(/_/g, " ");
};

/** "Author · 1952"; either part may be missing, then so is the separator. */
export const byline = (book: Book): string => [book.author, book.year].filter(Boolean).join(" · ");

/** "just now", "3 min ago", "2 h ago", "5 days ago", or a date beyond that. */
export function timeAgo(iso: string, now: number = Date.now()): string {
  const seconds = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : days < 7 ? `${days} days ago` : iso.slice(0, 10);
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** A list with `item` toggled in or out of it. */
export function toggled<T>(list: T[], item: T): T[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

/** What a drag of papers carries, and how a drop target reads it back. */
export const DRAG_TYPE = "application/x-r4d-papers";

export const writeDrag = (e: { dataTransfer: DataTransfer }, ids: string[]) => {
  e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(ids));
  e.dataTransfer.setData("text/plain", ids.join(","));
  e.dataTransfer.effectAllowed = "copyMove";
};

export const readDrag = (e: { dataTransfer: DataTransfer }): string[] => {
  try {
    const ids: unknown = JSON.parse(e.dataTransfer.getData(DRAG_TYPE));
    return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
};

export const carriesDrag = (e: { dataTransfer?: DataTransfer | null }): boolean =>
  Array.from(e.dataTransfer?.types ?? []).includes(DRAG_TYPE);

const collate = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

export function sortBooks(books: Book[], sort: Sort): Book[] {
  const sign = sort.desc ? -1 : 1;
  return [...books].sort((a, b) => {
    if (a.pinned !== b.pinned) return a.pinned ? -1 : 1; // pinned first, under every ordering
    if (sort.key === "recent" || sort.key === "added") {
      const stamp = (book: Book) =>
        Date.parse((sort.key === "recent" ? book.last_read_at : book.added_at) ?? "");
      const left = stamp(a);
      const right = stamp(b);
      // what was never opened sits under what was, whichever way this runs
      if (Number.isNaN(left) !== Number.isNaN(right)) return Number.isNaN(left) ? 1 : -1;
      if (left !== right) return left < right ? -sign : sign;
    } else if (sort.key === "title") {
      const by = collate.compare(displayTitle(a.title), displayTitle(b.title));
      if (by !== 0) return sign * by;
    } else if (sort.key === "author") {
      const aEmpty = a.author === "";
      const bEmpty = b.author === "";
      if (aEmpty !== bEmpty) return aEmpty ? 1 : -1; // unnamed authors last
      const by = collate.compare(a.author, b.author) || collate.compare(displayTitle(a.title), displayTitle(b.title));
      if (by !== 0) return sign * by;
    } else if (sort.key === "year") {
      const left = a.year ?? Infinity;
      const right = b.year ?? Infinity;
      if (left !== right) return left < right ? -sign : sign;
    } else if (a.note_count !== b.note_count) {
      return (a.note_count - b.note_count) * sign;
    }
    return collate.compare(displayTitle(a.title), displayTitle(b.title));
  });
}

/** The papers grouped for "Group by project": a project to a group in the rail's order,
 * then the Inbox. A paper in several projects shows in each, here only. */
export function groupByProject(
  books: Book[],
  projects: Project[],
): { project: ProjectRef | null; books: Book[] }[] {
  const groups = new Map<string, { project: ProjectRef | null; books: Book[] }>();
  const group = (key: string, project: ProjectRef | null) => {
    let made = groups.get(key);
    if (!made) groups.set(key, (made = { project, books: [] }));
    return made;
  };
  for (const project of projects) group(project.id, project);
  for (const book of books) {
    if (book.projects.length === 0) group("inbox", null).books.push(book);
    for (const project of book.projects) group(project.id, project).books.push(book);
  }
  return [...groups.values()].filter((grouped) => grouped.books.length > 0);
}
