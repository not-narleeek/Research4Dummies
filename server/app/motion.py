"""An equation in movement: the spec the agent writes for a plot of one expression
whose variables move, and what makes such a spec acceptable.

The spec is data, never code: the expression is a formula in the spec's own symbols
and a short list of functions, and that is checked here before the client parses it
with a math parser (nothing in it runs as JavaScript). The client's renderer is a
component of the app; the model chooses only what it shows.
"""

import re

EXPRESSION_LIMIT = 300
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,19}$")
TOKEN = re.compile(r"\d*\.?\d+(?:[eE][+-]?\d+)?|[A-Za-z_][A-Za-z_0-9]*|[+\-*/^()]")
FUNCTIONS = {
    "sin", "cos", "tan", "atan", "asin", "acos", "sinh", "cosh", "tanh", "log", "log2",
    "log10", "exp", "sqrt", "cbrt", "abs", "ceil", "floor", "round", "trunc",
}
CONSTANTS = {"pi": 3.141592653589793, "e": 2.718281828459045, "tau": 6.283185307179586}

TOOL_DESCRIPTION = """Shows the reader an equation in movement: a plot of one expression whose
variables move. Write the expression in the spec's own symbols (the names of `variables`,
`parameters` and `constants`), with + - * / ^ and parentheses, and only these functions:
sin cos tan atan asin acos sinh cosh tanh log log2 log10 exp sqrt cbrt abs ceil floor round
trunc. No implicit multiplication (2*a, not 2a). Exactly one variable has `animate: true`:
it sweeps between its min and max while the plot traces the expression against it; the
others, and the parameters, are sliders the reader drags to see what each one does.
`constants` are fixed numbers. `latex` is the expression as LaTeX for display. Use it when
asked to visualize, show or put an equation in movement, then explain the expression term
by term: what each symbol is, what its term does, and what the plot shows as it changes."""

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "what the plot shows, a few words"},
        "latex": {"type": "string", "description": "the expression as LaTeX, for display"},
        "expression": {"type": "string", "description": "the expression, in the spec's symbols"},
        "readout": {"type": "string", "description": "name of what the expression gives"},
        "variables": {
            "type": "array",
            "minItems": 1,
            "maxItems": 4,
            "items": {"$ref": "#/$defs/symbol"},
        },
        "parameters": {
            "type": "array",
            "maxItems": 5,
            "items": {"$ref": "#/$defs/symbol"},
        },
        "constants": {"type": "object", "description": "name: number"},
    },
    "required": ["title", "expression", "variables"],
    "$defs": {
        "symbol": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "label": {"type": "string", "description": "the symbol as the reader knows it"},
                "min": {"type": "number"},
                "max": {"type": "number"},
                "value": {"type": "number", "description": "where it starts, between min and max"},
                "animate": {"type": "boolean"},
            },
            "required": ["name", "label", "min", "max", "value"],
        }
    },
}


def check_expression(expression: str, names: set[str]) -> str | None:
    """Why the expression cannot be plotted, or None when it can: its tokens, the names
    it uses, its parentheses, and that nothing is multiplied by juxtaposition."""
    if not expression.strip():
        return "The expression is empty."
    if len(expression) > EXPRESSION_LIMIT:
        return f"The expression is longer than {EXPRESSION_LIMIT} characters."
    rest = expression.replace(" ", "")
    tokens: list[str] = []
    while rest:
        token = TOKEN.match(rest)
        if token is None:
            return f"'{rest[0]}' is not allowed in the expression."
        tokens.append(token.group())
        rest = rest[token.end() :]
    depth = 0
    previous = None
    for token in tokens:
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                return "A ')' has no '(' before it."
        elif (
            token[0].isalpha()
            and token not in FUNCTIONS
            and token not in CONSTANTS
            and token not in names
        ):
            return f"'{token}' is not among the spec's variables, parameters or constants."
        # two things that stand for values side by side multiply: say so, the parser
        # would refuse them (2a, k a, 2(a), a(x)); a function's '(' is a call
        is_value = token[0].isdigit() or token[0] == "." or token == "(" or token in names
        was_value = previous is not None and (
            previous == ")" or previous[0].isdigit() or previous[0] == "." or previous in names
        )
        if is_value and was_value:
            return f"Write a multiplication explicitly: '{previous} {token}' needs a *."
        previous = token
    if depth:
        return "A '(' is never closed."
    if not any(token in names for token in tokens):
        return "The expression uses none of its variables."
    return None


PHASE_TOOL_DESCRIPTION = """Shows the reader a phase portrait: a system that changes in time,
x' = dx and y' = dy, in the box x between its min and max and y between its own. Write both
rate expressions in the spec's own symbols (the names of `x`, `y`, `parameters` and
`constants`), with + - * / ^ and parentheses, and only these functions: sin cos tan atan asin
acos sinh cosh tanh log log2 log10 exp sqrt cbrt abs ceil floor round trunc. No implicit
multiplication (2*x, not 2x). The picture shows the direction field, the streamlines, and
where a start point goes: the reader moves it and the parameters with sliders. `latex` is
both equations as LaTeX, for display. Use it for a system of two differential equations, a
stability claim, or asked where a system ends up; then read the portrait to the reader:
where the streams go, which points they rest at, what a parameter does. For one expression
plotted against its variable, use show_equation_motion."""

PHASE_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"const": "phase"},
        "title": {"type": "string", "description": "what the system is, a few words"},
        "latex": {"type": "string", "description": "both rate equations as LaTeX, for display"},
        "x": {"$ref": "#/$defs/symbol"},
        "y": {"$ref": "#/$defs/symbol"},
        "dx": {"type": "string", "description": "dx/dt, in the spec's symbols"},
        "dy": {"type": "string", "description": "dy/dt, in the spec's symbols"},
        "parameters": {"type": "array", "maxItems": 4, "items": {"$ref": "#/$defs/symbol"}},
        "constants": {"type": "object", "description": "name: number"},
    },
    "required": ["x", "y", "dx", "dy"],
    "$defs": SPEC_SCHEMA["$defs"],
}


def check_symbols(symbols: list) -> tuple[list[dict], str | None]:
    """The spec's symbols with every flaw they have: `(symbols, problem)`."""
    names: set[str] = set()
    for symbol in symbols:
        if not isinstance(symbol, dict):
            return symbols, "Every symbol needs a name, a label, min, max and a value."
        name = symbol.get("name", "")
        if not NAME.match(name) or name in FUNCTIONS or name.lower() in CONSTANTS:
            return symbols, f"'{name}' is not a usable symbol name."
        if name in names:
            return symbols, f"'{name}' is defined twice."
        names.add(name)
        low, high, value = symbol.get("min"), symbol.get("max"), symbol.get("value")
        if None in (low, high, value) or not low < high or not low <= value <= high:
            return symbols, f"'{name}' needs min < max, and a value between them."
    return symbols, None


def check_phase(spec: dict) -> str | None:
    """Why the phase portrait cannot be shown, or None when it can."""
    symbols, problem = check_symbols([spec.get("x"), spec.get("y"), *spec.get("parameters", [])])
    if problem:
        return problem
    names = {s["name"] for s in symbols}
    for name, value in (spec.get("constants") or {}).items():
        if not NAME.match(name) or name in names or name in FUNCTIONS:
            return f"'{name}' is not a usable constant name."
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"The constant '{name}' is not a number."
        names.add(name)
    for field in ("dx", "dy"):
        if problem := check_expression(spec.get(field, ""), names):
            return f"In `{field}`: {problem}"
    return None


def check_spec(spec: dict) -> str | None:
    """Why the spec cannot be shown, or None when it can."""
    if not spec.get("variables"):
        return "The spec needs at least one variable."
    symbols, problem = check_symbols([*spec.get("variables", []), *spec.get("parameters", [])])
    if problem:
        return problem
    names = {symbol["name"] for symbol in symbols}
    if sum(1 for v in spec["variables"] if v.get("animate")) > 1:
        return "Only one variable may have animate: true."
    for name, value in (spec.get("constants") or {}).items():
        if not NAME.match(name) or name in names or name in FUNCTIONS:
            return f"'{name}' is not a usable constant name."
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"The constant '{name}' is not a number."
        names.add(name)
    problem = check_expression(spec.get("expression", ""), names)
    if problem:
        return problem
    return None
