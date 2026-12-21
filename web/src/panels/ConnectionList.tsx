import { useEffect, useState } from "react";
import {
  CONNECTION_GROUPS,
  type Connection,
  type ConnectionGroup,
  type ConnectionItem,
} from "../lib/api";
import Icon from "../Icon";

const LABEL: Record<ConnectionGroup, string> = {
  echoes: "Echoes",
  interpretations: "Interpretations",
  before: "Before",
  after: "After",
};

export const connectionGroups = (items: ConnectionItem[]): Record<ConnectionGroup, ConnectionItem[]> => {
  const groups = { echoes: [], interpretations: [], before: [], after: [] } as Record<
    ConnectionGroup,
    ConnectionItem[]
  >;
  // a group the model named that is not one of the four is dropped: the server refuses it too
  for (const item of items) groups[item.category as ConnectionGroup]?.push(item);
  return groups;
};

/**
 * A passage's connections: category tabs with their counts, and the items of the
 * category shown. With `onSave`, each item can be kept as a card; with `onRemove`,
 * each kept one can be dropped. The first group with items is the one shown first.
 */
export default function ConnectionList({
  groups,
  definition,
  saved = {},
  onSave,
  onRemove,
}: {
  groups: Record<ConnectionGroup, ConnectionItem[]>;
  definition?: string;
  saved?: Record<string, boolean>; // by url: already kept from here
  onSave?: (category: ConnectionGroup, item: ConnectionItem) => Promise<unknown>;
  onRemove?: (item: Connection) => void;
}) {
  const first = CONNECTION_GROUPS.find((name) => groups[name].length > 0) ?? "echoes";
  const [shown, setShown] = useState<ConnectionGroup>(first);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // a new set of connections opens on its first group that has items
  useEffect(() => setShown(first), [first]);

  if (!CONNECTION_GROUPS.some((name) => groups[name].length > 0)) return null;
  return (
    <div className="conn">
      {definition && <p className="conn-definition">{definition}</p>}
      <div className="conn-tabs" role="tablist">
        {CONNECTION_GROUPS.filter((name) => groups[name].length > 0).map((name) => (
          <button
            key={name}
            role="tab"
            aria-selected={shown === name}
            className={`conn-tab${shown === name ? " active" : ""}`}
            onClick={() => setShown(name)}
          >
            {LABEL[name]} <span className="conn-count">{groups[name].length}</span>
          </button>
        ))}
      </div>
      <ul className="conn-items">
        {groups[shown].map((item, i) => (
          <li key={`${item.url}-${i}`} className="conn-item">
            {item.authors && <span className="conn-authors">{item.authors.toUpperCase()}</span>}
            <a className="conn-title" href={item.url} target="_blank" rel="noreferrer noopener">
              {item.title}
            </a>
            {item.year !== null && <span className="conn-year"> · {item.year}</span>}
            {item.differs && <span className="conn-differs">DIFFERS</span>}
            {item.quote && <blockquote className="conn-quote">{item.quote}</blockquote>}
            <p className="conn-why">{item.why}</p>
            {onSave &&
              ("id" in item ? (
                // a kept one, shown again in the log
                <span className="conn-saved">Kept · No. {(item as Connection).number}</span>
              ) : saved[item.url] ? (
                <span className="conn-saved">Kept</span>
              ) : (
                <button
                  className="btn conn-save"
                  disabled={busy !== null}
                  onClick={() => {
                    setBusy(item.url);
                    setError(null);
                    onSave(shown, item)
                      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
                      .finally(() => setBusy(null));
                  }}
                >
                  {busy === item.url ? "Saving…" : "Save"}
                </button>
              ))}
            {onRemove && "id" in item && (
              <button
                className="conn-remove"
                title="Delete this connection"
                aria-label={`Delete connection ${(item as Connection).number}`}
                onClick={() => onRemove(item as Connection)}
              >
                <Icon name="close" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {error && (
        <p className="panel-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
