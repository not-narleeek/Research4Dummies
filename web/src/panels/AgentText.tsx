import type { ReactElement } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import { memo } from "react";
import softMath from "../lib/mathMarkdown";

/* What the agent writes is rendered as markdown with KaTeX, raw HTML never is. An
   image is the one thing in it that would make the app reach out to the network: a
   document's text, repeated by the agent, could name any address and the page would
   fetch it with whatever the agent wrote into it (the reader's notes, their settings).
   So an image is shown as the words the agent gave it, and nothing is loaded. A link
   is left a link: the reader chooses to follow it. */
const noImages = { img: ({ alt }: { alt?: string }): ReactElement => <span className="agent-image">{alt}</span> };

/** The agent's text as it reads: markdown, with its mathematics typeset. Memoized,
 * so that an answer already on screen is not parsed again while a later one streams. */
const AgentText = memo(function AgentText({ text }: { text: string }) {
  return (
    <Markdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[softMath, rehypeKatex]} components={noImages}>
      {text}
    </Markdown>
  );
});

export default AgentText;
