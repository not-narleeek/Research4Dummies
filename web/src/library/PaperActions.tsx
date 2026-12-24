// What the catalog can do to a paper, wherever it is asked from: a card or a row.
// Shown when the paper is pointed at; a missing paper's ways stay shown.

import Icon from "../Icon";
import type { Book, Project } from "../lib/api";
import { toggled } from "./libraryFilters";
import { MENU_GAP, Menu, type MenuItem } from "./Primitives";

export type Acts = {
  open: (book: Book) => void;
  /** Toggle one project's membership for these papers. */
  toggleProject: (ids: string[], projectId: string) => void;
  newProject: (book?: Book) => void;
  setTags: (book: Book, tags: string[]) => void;
  newTag: (book: Book) => void;
  openNotes: (book: Book) => void;
  togglePin: (book: Book) => void;
  edit: (book: Book) => void;
  reveal: (book: Book) => void;
  relink: (book: Book) => void;
  remove: (book: Book) => void;
  rename: (book: Book, title: string) => Promise<void>;
};

type Props = { book: Book; projects: Project[]; tags: string[]; acts: Acts };

export default function PaperActions({ book, projects, tags, acts }: Props) {
  if (book.missing) {
    const more: MenuItem[] = [
      ...(book.notes_file
        ? [{ label: "Open notes file", onSelect: () => acts.openNotes(book) } satisfies MenuItem]
        : []),
      MENU_GAP,
      { label: "Remove from library…", danger: true, onSelect: () => acts.remove(book) },
    ];
    return (
      <div className="paper-actions">
        <button type="button" className="pa" onClick={() => acts.relink(book)}>
          Relink file…
        </button>
        {book.notes_file && (
          <button type="button" className="pa" onClick={() => acts.openNotes(book)}>
            Open notes
          </button>
        )}
        <Menu label={<Icon name="more" />} title="More" buttonClass="pa pa-icon" align="end" items={more} />
      </div>
    );
  }

  const memberOf = new Set(book.projects.map((p) => p.id));
  const projectItems: MenuItem[] = [
    ...projects.map((p) => ({
      label: p.name,
      checked: memberOf.has(p.id),
      keepOpen: true,
      onSelect: () => acts.toggleProject([book.id], p.id),
    })),
    ...(projects.length > 0 ? [MENU_GAP] : []),
    { label: "New project…", onSelect: () => acts.newProject(book) },
  ];
  const tagItems: MenuItem[] = [
    ...tags.map((tag) => ({
      label: tag,
      checked: book.tags.includes(tag),
      keepOpen: true,
      onSelect: () => acts.setTags(book, toggled(book.tags, tag)),
    })),
    ...(tags.length > 0 ? [MENU_GAP] : []),
    { label: "New tag…", onSelect: () => acts.newTag(book) },
  ];
  const more: MenuItem[] = [
    ...(book.notes_file
      ? [{ label: "Open notes file", onSelect: () => acts.openNotes(book) } satisfies MenuItem]
      : []),
    { label: book.pinned ? "Unpin" : "Pin to top", onSelect: () => acts.togglePin(book) },
    { label: "Edit title, authors, year…", onSelect: () => acts.edit(book) },
    { label: "Reveal file", onSelect: () => acts.reveal(book) },
    MENU_GAP,
    { label: "Remove from library…", danger: true, onSelect: () => acts.remove(book) },
  ];

  return (
    <div className="paper-actions">
      <button type="button" className="pa pa-read" onClick={() => acts.open(book)}>
        {book.last_read_at ? "Continue" : "Read"}
      </button>
      <Menu label="Project" buttonClass="pa" items={projectItems} />
      <Menu label="Tag" buttonClass="pa" items={tagItems} />
      <Menu label={<Icon name="more" />} title="More" buttonClass="pa pa-icon" align="end" items={more} />
    </div>
  );
}
