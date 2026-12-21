import { useMemo } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";

/** An equation's LaTeX, typeset. LaTeX that does not parse is shown as written, in
 * the note's colour for what went wrong, rather than as nothing. */
export default function Latex({ tex }: { tex: string }) {
  const html = useMemo(() => {
    try {
      return { ok: true, value: katex.renderToString(tex, { displayMode: true, throwOnError: true }) };
    } catch {
      return { ok: false, value: tex };
    }
  }, [tex]);
  return html.ok ? (
    <div className="note-math" dangerouslySetInnerHTML={{ __html: html.value }} />
  ) : (
    <div className="note-math">
      <code className="note-math-code">{html.value}</code>
    </div>
  );
}
