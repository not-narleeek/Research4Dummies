/** The app's icons: one 16-unit grid, one stroke (1.5), squared caps and joins, the
 * line art of a printed figure. Drawn here rather than taken from a starter kit, so no
 * kit's defaults decide how the app looks; a glyph of the text font is never an icon.
 * Each is decorative: the control it sits in carries the name. */
const ICONS = {
  close: (
    <>
      <path d="M4.5 4.5l7 7" />
      <path d="M11.5 4.5l-7 7" />
    </>
  ),
  "arrow-up-right": <path d="M5 11l6-6M5.5 5H11v5.5" />,
  copy: (
    <>
      <rect x="4" y="6.5" width="6.5" height="6.5" />
      <path d="M6.5 4V3H13v6.5h-1" />
    </>
  ),
  check: <path d="M3.5 8.5l3 3 6-7" />,
  redo: <path d="M12.5 8a4.5 4.5 0 1 1-1.32-3.18M11.18 4.82l-3.1-.9M11.18 4.82l-.9-3.1" />,
  "chevron-down": <path d="M4 6l4 4 4-4" />,
  "arrow-up": <path d="M8 13V3M4 7l4-4 4 4" />,
  "caret-right": <path d="M6 4l4 4-4 4" />,
  "arrow-left": <path d="M13 8H3M7 4L3 8l4 4" />,
  "arrow-right": <path d="M3 8h10M9 4l4 4-4 4" />,
  plus: <path d="M8 3.5v9M3.5 8h9" />,
  settings: (
    <>
      <path d="M2.5 5H9M13 5h.5" />
      <rect x="9" y="3" width="4" height="4" />
      <path d="M2.5 11H3M7 11h6.5" />
      <rect x="3" y="9" width="4" height="4" />
    </>
  ),
  sidebar: (
    <>
      <rect x="2.5" y="3" width="11" height="10" />
      <path d="M6.5 3v10" />
    </>
  ),
  more: (
    <>
      <circle cx="3.5" cy="8" r="0.75" />
      <circle cx="8" cy="8" r="0.75" />
      <circle cx="12.5" cy="8" r="0.75" />
    </>
  ),
} as const;

export type IconName = keyof typeof ICONS;

export default function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 16 16"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="square"
      strokeLinejoin="miter"
      aria-hidden="true"
      focusable="false"
    >
      {ICONS[name]}
    </svg>
  );
}
