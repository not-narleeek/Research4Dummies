// The rail: the catalog's smart views, then the projects (a drop target: papers
// dragged onto one are filed under it), then the tags, when there are any.

import { useState, type DragEvent } from "react";
import Icon from "../Icon";
import type { Project } from "../lib/api";
import { carriesDrag, PROJECT_COLORS, readDrag, type Section } from "./libraryFilters";
import { Menu, type MenuItem } from "./Primitives";

export type RailCounts = Record<"all" | "inbox" | "reading" | "notes" | "attention", number>;

type Props = {
  counts: RailCounts;
  section: Section;
  onSection: (section: Section) => void;
  projects: Project[];
  tags: string[];
  onNewProject: () => void;
  onRenameProject: (project: Project) => void;
  onProjectColor: (project: Project, color: string) => void;
  onDeleteProject: (project: Project) => void;
  /** A drop of papers: the project to file them under, or null for the Inbox. */
  onDropPapers: (project: Project | null, ids: string[]) => void;
};

const VIEWS = [
  { kind: "all", label: "All papers" },
  { kind: "inbox", label: "Inbox" },
  { kind: "reading", label: "Reading now" },
  { kind: "notes", label: "Has notes" },
  { kind: "attention", label: "Needs attention" },
] as const;

export default function LibraryRail({
  counts,
  section,
  onSection,
  projects,
  tags,
  onNewProject,
  onRenameProject,
  onProjectColor,
  onDeleteProject,
  onDropPapers,
}: Props) {
  const [over, setOver] = useState<string | null>(null);

  const dragOver = (e: DragEvent, key: string) => {
    if (!carriesDrag(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    setOver(key);
  };
  const dragLeave = (key: string) => setOver((at) => (at === key ? null : at));
  const drop = (e: DragEvent, project: Project | null) => {
    if (!carriesDrag(e)) return;
    e.preventDefault();
    setOver(null);
    const ids = readDrag(e);
    if (ids.length > 0) onDropPapers(project, ids);
  };

  const projectMenu = (project: Project): MenuItem[] => [
    { label: "Rename…", onSelect: () => onRenameProject(project) },
    {
      node: (
        <div className="lib-swatches" role="group" aria-label="Project colour">
          {PROJECT_COLORS.map((color, i) => (
            <button
              key={color}
              type="button"
              role="menuitemradio"
              aria-checked={project.color === color}
              className="lib-swatch"
              style={{ background: color }}
              aria-label={`Colour ${i + 1} of ${PROJECT_COLORS.length}`}
              onClick={() => onProjectColor(project, color)}
            />
          ))}
        </div>
      ),
      key: "colour",
    },
    { label: "Delete project…", danger: true, onSelect: () => onDeleteProject(project) },
  ];

  const here = (kind: (typeof VIEWS)[number]["kind"]) => section.kind === kind;

  return (
    <nav className="lib-rail" aria-label="Library views">
      <h2>Views</h2>
      <ul className="lib-rows">
        {VIEWS.map((view) => {
          const inbox = view.kind === "inbox";
          return (
            <li key={view.kind}>
              <button
                type="button"
                className={view.kind === "attention" && counts.attention > 0 ? "lib-row lib-row-alert" : "lib-row"}
                aria-current={here(view.kind) ? "page" : undefined}
                data-drop={inbox && over === "inbox" ? true : undefined}
                title={inbox ? "Papers in no project. Drop papers here to unfile them." : undefined}
                onClick={() => onSection({ kind: view.kind })}
                onDragOver={inbox ? (e) => dragOver(e, "inbox") : undefined}
                onDragLeave={inbox ? () => dragLeave("inbox") : undefined}
                onDrop={inbox ? (e) => drop(e, null) : undefined}
              >
                <span className="lib-row-name">{view.label}</span>
                <span className="lib-row-n">{counts[view.kind]}</span>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="lib-rail-head">
        <h2>Projects</h2>
        <button type="button" className="lib-icon-btn" onClick={onNewProject} aria-label="New project" title="New project">
          <Icon name="plus" />
        </button>
      </div>
      <ul className="lib-rows">
        {projects.length === 0 && (
          <li className="lib-row-empty">None yet. A paper can sit in several; papers in none sit in the Inbox.</li>
        )}
        {projects.map((project) => (
          <li key={project.id} className="lib-row-wrap">
            <button
              type="button"
              className="lib-row"
              aria-current={section.kind === "project" && section.id === project.id ? "page" : undefined}
              data-drop={over === project.id ? true : undefined}
              title={`${project.name} — drag papers here to file them under it`}
              onClick={() => onSection({ kind: "project", id: project.id })}
              onDragOver={(e) => dragOver(e, project.id)}
              onDragLeave={() => dragLeave(project.id)}
              onDrop={(e) => drop(e, project)}
            >
              <i className="lib-dot" style={{ background: project.color }} aria-hidden="true" />
              <span className="lib-row-name">{project.name}</span>
              <span className="lib-row-n">{project.paper_count}</span>
            </button>
            <Menu
              label={<Icon name="more" />}
              title={`Actions for ${project.name}`}
              buttonClass="lib-icon-btn"
              items={projectMenu(project)}
            />
          </li>
        ))}
      </ul>

      {tags.length > 0 && (
        <>
          <div className="lib-rail-head">
            <h2>Tags</h2>
          </div>
          <ul className="lib-rows">
            {tags.map((tag) => (
              <li key={tag}>
                <button
                  type="button"
                  className="lib-row"
                  aria-current={section.kind === "tag" && section.name === tag ? "page" : undefined}
                  onClick={() => onSection({ kind: "tag", name: tag })}
                >
                  <span className="lib-row-name">{tag}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </nav>
  );
}
