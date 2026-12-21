"""An equation's LaTeX, corrected by the connected agent.

The text layer gives a first reading of an equation (`pdfs.equation_latex`), which
misreads structure: the parts of a fraction that carry an accent, tall delimiters,
the order of a sign's limits. The agent is shown the equation as the page prints it
and asked for the LaTeX again; its answer replaces the first reading when it is
usable LaTeX, and nothing else is taken from it.
"""

import logging
import re
import time

from .runtime import AgentRuntime, Conversation, image_block
from .tools import ToolRegistry

log = logging.getLogger(__name__)

TIMEOUT = 150  # seconds the agent has to answer: a model that thinks before it writes is slow
CROP_ZOOM = 3  # the agent reads the equation at three times the page's size
MATH_SIGN = re.compile(r"[=<>+\-^_()\[\]|0-9]")

GUIDE = """You transcribe equations. You are given one equation as a page prints it (an image) and a first LaTeX reading of it, made by a program from the page's text layer. That reading gets the characters right and the structure wrong: the numerator or denominator of a fraction may swallow the accent (a hat, a bar) of a letter next to it, an accent may close on the wrong letter, tall delimiters are lost, a piece set high above the line (an exponent on a tall parenthesis, as the 2 in `(…)^{2}`) is put in a line or a place of its own, and a sum's or a product's limits may come before its sign.

Read the equation from the image, not from the first reading, and answer with its LaTeX, and nothing else: no `$$`, no `\\[ \\]`, no code fence, no explanation. Keep the first reading's commands where the image agrees with them (`\\mathrm{lim}`, `\\sum`, `\\hat{}`, `\\bar{}`); drop the equation's number.

Before you answer, compare your LaTeX with the image sign by sign: every symbol, every accent, every superscript and subscript and fraction in the image is in your LaTeX, attached to what it sits on in the image. Write the whole equation to its last exponent: every parenthesis opened is closed, and a square root takes the whole product under its sign in one group (`\\sqrt{(a)^{2} (b)^{2}}`)."""


def message(latex: str, text: str) -> str:
    return f"First reading of the equation, from the text layer:\n{latex}\n\nIts text, as the layer has it:\n{text}"


def clean_latex(reply: str) -> str | None:
    """The LaTeX in the agent's answer: a code fence's content or what stands between
    `$$` or `\\[`; None when the answer is not one balanced expression."""
    text = reply.strip()
    fenced = re.findall(r"```(?:latex|tex)?\s*\n?(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced[0].strip()
    wrapped = re.fullmatch(r"(?:\$\$|\\\[)\s*(.*?)\s*(?:\$\$|\\\])", text, re.DOTALL)
    if wrapped:
        text = wrapped.group(1).strip()
    text = " ".join(text.split())
    if not text or "$" in text or len(text) > 3000:
        return None
    # an answer in words ("I cannot read this image") is not an equation: one that
    # names something in letters (d_{train}) has a sign of mathematics about it
    bare = re.sub(r"\\(?:mathrm|text|operatorname|mathbf)\{[^{}]*\}|\\[a-zA-Z]+", "", text)
    if len(re.findall(r"[A-Za-z]{3,}", bare)) >= 2 and not MATH_SIGN.search(bare):
        return None
    depth = 0
    for match in re.finditer(r"\\[{}]|[{}]", text):
        if match.group().startswith("\\"):
            continue  # `\{` and `\}` are braces as printed, not groups
        depth += -1 if match.group() == "}" else 1
        if depth < 0:
            return None
    return text if depth == 0 else None


async def correct_latex(connector, png: bytes, latex: str, text: str) -> tuple[str | None, str]:
    """The equation's LaTeX as the agent reads it from `png`, given the first reading
    `latex`; `(None, why)` when the agent gave no usable LaTeX."""
    runtime = AgentRuntime(connector, ToolRegistry(), Conversation(), system=GUIDE)
    reply: list[str] = []
    problem = "The agent answered nothing."
    began = time.monotonic()
    async for event in runtime.run(message(latex, text), [image_block(png)]):
        if event["type"] == "text_delta":
            reply.append(event["text"])
        elif event["type"] == "error":
            problem = event.get("message", "The agent failed.")
    fixed = clean_latex("".join(reply)) if reply else None
    if fixed is None and reply:
        problem = "The agent's answer was not one expression of LaTeX."
    if fixed is not None:
        problem = ""
    log.info(
        "latex check: %s in %.0f s", "corrected" if fixed else "kept", time.monotonic() - began
    )
    return fixed, problem
