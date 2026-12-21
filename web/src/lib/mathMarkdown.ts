import katex from "katex";

type Node = {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: Node[];
};

const parses = (tex: string) => {
  try {
    katex.renderToString(tex, { throwOnError: true });
    return true;
  } catch {
    return false;
  }
};

/** The equation an inline math element holds. */
const texOf = (node: Node) => (node.children ?? []).map((child) => child.value ?? "").join("");

const mathNode = (tex: string): Node => ({
  type: "element",
  tagName: "code",
  properties: { className: ["language-math", "math-inline"] },
  children: [{ type: "text", value: tex }],
});

/**
 * An equation KaTeX cannot read is shown as what the agent wrote, not as a red parse
 * error across the answer. The math reader cuts a paragraph that mixes `$…$` and
 * `$$…$$` into pieces flanked by dollar signs, and takes words for math; such a piece
 * is given back as words and the equations inside it as equations.
 */
export default function softMath() {
  const walk = (node: Node) => {
    node.children?.forEach(walk);
    const classes = node.properties?.className as string[] | undefined;
    if (!classes?.includes("language-math") || !classes.includes("math-inline")) return;
    const tex = texOf(node);
    if (parses(tex)) return;
    // words between equations: `$`-flanked pieces alternate text and math
    const pieces = tex.startsWith("$") && tex.endsWith("$") ? tex.slice(1, -1).split("$") : [tex];
    // no longer one equation: the math renderer must leave it alone
    node.properties = {};
    node.children = pieces.map((piece, at) =>
      at % 2 === 1 && parses(piece) ? mathNode(piece) : { type: "text", value: piece },
    );
  };
  return (tree: Node) => walk(tree);
}
