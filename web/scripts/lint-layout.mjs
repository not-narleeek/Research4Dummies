// Guards against interaction interference: feedback that appears in the flow of the page
// moves whatever is under the reader's cursor when it shows or goes. Transient messages
// (toasts, notices, banners) must therefore float, `position: fixed` or `absolute`.
// Every transient class a component uses has to come with a floating one, or float itself.
// Run by `npm run build` and `npm run lint:layout`. No dependencies.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const src = fileURLToPath(new URL("../src/", import.meta.url));
const css = readFileSync(join(src, "index.css"), "utf8");

// rule bodies without their @media / @keyframes wrappers, which hold no positioning
const flat = css.replace(/@(?:keyframes)[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, "").replace(/@media[^{]*\{/, "");
const floating = new Set(
  [...flat.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter(([, , body]) => /position:\s*(?:fixed|absolute)/.test(body))
    .flatMap(([, selector]) => [...selector.matchAll(/\.([\w-]+)/g)].map((m) => m[1])),
);
const TRANSIENT = /(?:^|\s)([\w-]*(?:toast|notice|banner|message)[\w-]*)(?=\s|$)/g;

const sources = readdirSync(src, { recursive: true })
  .map((f) => join(src, f))
  .filter((f) => f.endsWith(".tsx"));
const offenders = [];
for (const file of sources) {
  for (const literal of readFileSync(file, "utf8").matchAll(/className=(?:"([^"]*)"|\{[^}]*?\}|\{`[^`]*`\})/g)) {
    const classes = literal[0].match(/[\w-]+/g) ?? [];
    for (const name of classes.filter((c) => TRANSIENT.test(` ${c} `))) {
      if (!classes.some((c) => floating.has(c))) offenders.push(`${file.slice(src.length)}: "${name}" is used in flow`);
    }
    TRANSIENT.lastIndex = 0;
  }
}

if (offenders.length) {
  console.error("In-flow transient feedback found (it shifts the layout when it appears):");
  for (const o of offenders) console.error("  " + o);
  process.exit(1);
}
console.log("lint:layout ok");
